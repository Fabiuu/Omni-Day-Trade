"""Deterministic baseline-priority quota ledger.

Proposed shared-instance 40 RPM / 200 daily ceiling (not per-agent). Baseline has
priority: observer may only use explicit slack after baseline reserve.
No provider credentials, no network calls. Pure offline policy.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

# Ceilings capped at config limits
MAX_RPM = 40
MAX_DAILY = 200

# Baseline reserve configuration (constants, not runtime config)
BASELINE_DAILY_FLOOR = 180  # of 200
BASELINE_RPM_SLOTS = 2      # reserved from 40 RPM
OBSERVER_MAX_DAILY = 20     # PROPOSAL only, not configured at runtime
MAX_FRAMES_PER_CYCLE = 2
MAX_CALLS_PER_FRAME = 7
MAX_CALLS_PER_CYCLE = 14

# Day rollover: UTC midnight epoch seconds
SECONDS_PER_DAY = 86400


class Role(Enum):
    BASELINE = "baseline"
    OBSERVER = "observer"


class ReservationError(RuntimeError):
    """Fail-closed: caller must not attempt the provider request."""


@dataclass(frozen=True)
class ReservationResult:
    allowed: bool
    role: Role
    remaining_rpm: int
    remaining_daily: int
    reservation_id: str
    timestamp: float
    reason: str
    rpm_used_in_window: int
    daily_used: int


@dataclass(frozen=True)
class AdmissionCheck:
    """Result of observer admission check before launching any observer work."""
    allowed: bool
    reason: str
    baseline_cycle_complete: bool
    next_baseline_deadline_slack_s: float
    observer_full_budget_required: int
    slack_after_baseline_reserve: int


def _utc_day_start(epoch_s: float) -> int:
    """Return UTC midnight epoch for the given epoch (floor to day)."""
    return int(epoch_s // SECONDS_PER_DAY) * SECONDS_PER_DAY


def _validate_positive_int(value: object, name: str, max_value: int) -> int:
    if type(value) is not int:
        raise ReservationError(f"{name} must be positive int, not {type(value).__name__}")
    try:
        if not math.isfinite(value) or value != int(value) or value <= 0 or value > max_value:
            raise ReservationError(f"{name} must be 1..{max_value}")
    except (OverflowError, ValueError) as exc:
        raise ReservationError(f"{name} invalid") from exc
    return int(value)


def _validate_clock(epoch: object) -> float:
    """Validate clock returns finite non-bool epoch, fail closed on regression."""
    if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
        raise ReservationError("clock must return finite epoch, not bool")
    try:
        if not math.isfinite(epoch) or epoch < 0 or epoch > 2**53:
            raise ReservationError("invalid clock epoch")
    except (OverflowError, ValueError) as exc:
        raise ReservationError("invalid clock epoch") from exc
    return float(epoch)


def _validate_reservation_id(reservation_id: str) -> None:
    if not isinstance(reservation_id, str) or not reservation_id.strip() or len(reservation_id) > 128:
        raise ReservationError("reservation_id must be 1..128 characters")


class ResearchBudget:
    """Thread-safe in-memory quota ledger with baseline priority.

    Shared only across callers using this same instance. Not per-agent.
    Single-process memory only; a lock serializes callers of this instance.
    Not persistent, restart-safe, account-global, or a runtime admission adapter.
    Reservations consume quota even on failed calls (no refunds).
    """

    def __init__(
        self,
        *,
        rpm_ceiling: int = MAX_RPM,
        daily_ceiling: int = MAX_DAILY,
        clock: Callable[[], float] = time.time,
    ):
        # Validate and cap config
        self._rpm_ceiling = _validate_positive_int(rpm_ceiling, "rpm_ceiling", MAX_RPM)
        self._daily_ceiling = _validate_positive_int(daily_ceiling, "daily_ceiling", MAX_DAILY)

        if not callable(clock):
            raise ReservationError("clock must be callable")
        self.clock = clock

        # In-memory state (thread-safe via lock)
        self._lock = threading.Lock()
        self._rpm_window: list[float] = []  # timestamps of reservations in last 60s
        self._daily_used: int = 0
        initial = _validate_clock(self.clock())
        self._observer_daily_used = 0
        self._current_day_start: int = _utc_day_start(initial)
        self._high_water: float = initial  # monotonic clock guard

        # Baseline reserve tracking (not configurable at runtime)
        self._baseline_daily_floor = BASELINE_DAILY_FLOOR
        self._baseline_rpm_slots = BASELINE_RPM_SLOTS

    @property
    def rpm_ceiling(self) -> int:
        return self._rpm_ceiling

    @property
    def daily_ceiling(self) -> int:
        return self._daily_ceiling

    def _rollover_day_if_needed(self, now: int) -> None:
        """Handle UTC day rollover, reset daily counter."""
        day_start = _utc_day_start(now)
        if day_start > self._current_day_start:
            self._current_day_start = day_start
            self._daily_used = 0
            self._observer_daily_used = 0

    def _check_clock_monotonic(self, now: int) -> None:
        """Fail closed on clock regression."""
        if now < self._high_water:
            raise ReservationError("clock moved backward")
        self._high_water = now

    def _prune_rpm_window(self, now: int) -> None:
        """Remove timestamps older than 60 seconds."""
        cutoff = now - 60
        self._rpm_window = [ts for ts in self._rpm_window if ts > cutoff]

    def _count_rpm_in_window(self) -> int:
        return len(self._rpm_window)

    def _available_slack_for_observer(self, now: int, rpm_used: int, daily_used: int) -> tuple[int, int]:
        """Calculate explicit slack remaining after baseline reserve.

        Baseline floor: BASELINE_DAILY_FLOOR of daily_ceiling
        Baseline RPM slots: BASELINE_RPM_SLOTS reserved from rpm_ceiling
        Observer can only use what's left after protecting baseline needs.
        """
        # Observer has its own counter; total usage cannot identify role usage.
        # Preserve any still-unspent baseline floor in addition to the observer cap.
        baseline_used = daily_used - self._observer_daily_used
        protected = max(0, self._baseline_daily_floor - baseline_used)
        daily_remaining_for_observer = max(0, min(
            OBSERVER_MAX_DAILY - self._observer_daily_used,
            self.daily_ceiling - daily_used - protected,
        ))
        # Keep two currently free sliding-window slots, regardless of who used others.
        rpm_remaining_for_observer = max(0, self.rpm_ceiling - rpm_used - self._baseline_rpm_slots)
        return rpm_remaining_for_observer, daily_remaining_for_observer

    def reserve(self, role: Role, reservation_id: str) -> ReservationResult:
        """Atomic reserve for baseline or observer. Consumes quota on any outcome.

        No refunds. Fail closed on any error. No sleep/retry or provider wait; Python lock contention is not a hard time bound.
        """
        _validate_reservation_id(reservation_id)

        # Validate role
        if not isinstance(role, Role):
            raise ReservationError("role must be Role.BASELINE or Role.OBSERVER")

        with self._lock:
            now = _validate_clock(self.clock())
            # Monotonic clock check
            self._check_clock_monotonic(now)

            # Day rollover
            self._rollover_day_if_needed(now)

            # Prune RPM window
            self._prune_rpm_window(now)

            rpm_used = self._count_rpm_in_window()
            daily_used = self._daily_used

            # Check global ceilings first (hard limits)
            if rpm_used >= self.rpm_ceiling:
                return ReservationResult(
                    allowed=False,
                    role=role,
                    remaining_rpm=0,
                    remaining_daily=max(0, self.daily_ceiling - daily_used),
                    reservation_id=reservation_id,
                    timestamp=now,
                    reason="rpm_exhausted",
                    rpm_used_in_window=rpm_used,
                    daily_used=daily_used,
                )

            if daily_used >= self.daily_ceiling:
                return ReservationResult(
                    allowed=False,
                    role=role,
                    remaining_rpm=max(0, self.rpm_ceiling - rpm_used),
                    remaining_daily=0,
                    reservation_id=reservation_id,
                    timestamp=now,
                    reason="daily_exhausted",
                    rpm_used_in_window=rpm_used,
                    daily_used=daily_used,
                )

            # Role-specific checks
            if role == Role.BASELINE:
                # Baseline always gets priority if global ceiling not hit
                # But still respect baseline RPM slot reserve conceptually
                pass  # Baseline proceeds if global allows

            elif role == Role.OBSERVER:
                # Observer: check explicit slack after baseline reserve
                rpm_slack, daily_slack = self._available_slack_for_observer(now, rpm_used, daily_used)

                if rpm_slack <= 0:
                    return ReservationResult(
                        allowed=False,
                        role=role,
                        remaining_rpm=0,
                        remaining_daily=max(0, self.daily_ceiling - daily_used),
                        reservation_id=reservation_id,
                        timestamp=now,
                        reason="observer_rpm_slack_exhausted",
                        rpm_used_in_window=rpm_used,
                        daily_used=daily_used,
                    )

                if daily_slack <= 0:
                    return ReservationResult(
                        allowed=False,
                        role=role,
                        remaining_rpm=max(0, self.rpm_ceiling - rpm_used),
                        remaining_daily=0,
                        reservation_id=reservation_id,
                        timestamp=now,
                        reason="observer_daily_slack_exhausted",
                        rpm_used_in_window=rpm_used,
                        daily_used=daily_used,
                    )

            # All checks passed: consume quota atomically (no refund on failure)
            self._rpm_window.append(now)
            self._daily_used += 1
            if role is Role.OBSERVER:
                self._observer_daily_used += 1

            rpm_remaining = max(0, self.rpm_ceiling - len(self._rpm_window))
            daily_remaining = max(0, self.daily_ceiling - self._daily_used)

            return ReservationResult(
                allowed=True,
                role=role,
                remaining_rpm=rpm_remaining,
                remaining_daily=daily_remaining,
                reservation_id=reservation_id,
                timestamp=now,
                reason="reserved",
                rpm_used_in_window=len(self._rpm_window),
                daily_used=self._daily_used,
            )

    def check_observer_admission(
        self,
        baseline_cycle_complete: bool,
        next_baseline_deadline_slack_s: float,
        observer_full_budget_required: int,
        *,
        hard_deadline_verified: bool = False,
        observer_total_bound_s: float | None = None,
    ) -> AdmissionCheck:
        """Explicit finite latency admission check for observers.

        Advisory only: does not reserve quota, issue a permit, or authorize launch.
        Per-frame/cycle caps remain the separate runner contract, not this ledger.
        No work queue, no activation. Policy only.
        """
        if type(baseline_cycle_complete) is not bool or type(hard_deadline_verified) is not bool:
            raise ReservationError("admission flags must be exact bool")
        _validate_positive_int(observer_full_budget_required, "observer_full_budget_required", MAX_CALLS_PER_CYCLE)
        for value in (next_baseline_deadline_slack_s, observer_total_bound_s):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise ReservationError("deadline bounds must be finite non-negative numbers")
        if next_baseline_deadline_slack_s is None:
            raise ReservationError("missing next baseline deadline slack")
        with self._lock:
            now = _validate_clock(self.clock())
            self._check_clock_monotonic(now)
            self._rollover_day_if_needed(now)
            self._prune_rpm_window(now)

            rpm_used = self._count_rpm_in_window()
            daily_used = self._daily_used

            if not baseline_cycle_complete:
                return AdmissionCheck(
                    allowed=False,
                    reason="baseline_cycle_incomplete",
                    baseline_cycle_complete=False,
                    next_baseline_deadline_slack_s=next_baseline_deadline_slack_s,
                    observer_full_budget_required=observer_full_budget_required,
                    slack_after_baseline_reserve=0,
                )

            # Check if sufficient slack for FULL observer budget
            rpm_slack, daily_slack = self._available_slack_for_observer(now, rpm_used, daily_used)
            min_slack = min(rpm_slack, daily_slack)

            if min_slack < observer_full_budget_required:
                return AdmissionCheck(
                    allowed=False,
                    reason="insufficient_slack_for_full_observer_budget",
                    baseline_cycle_complete=True,
                    next_baseline_deadline_slack_s=next_baseline_deadline_slack_s,
                    observer_full_budget_required=observer_full_budget_required,
                    slack_after_baseline_reserve=min_slack,
                )

            # No guessed seconds-per-call. A real total bound must be established
            # independently by the eventual runtime adapter; default is closed.
            if not hard_deadline_verified or observer_total_bound_s is None or observer_total_bound_s <= 0:
                return AdmissionCheck(False, "total_deadline_unverified", True,
                    next_baseline_deadline_slack_s, observer_full_budget_required, min_slack)
            if next_baseline_deadline_slack_s <= observer_total_bound_s:
                return AdmissionCheck(False, "next_baseline_deadline_slack_insufficient", True,
                    next_baseline_deadline_slack_s, observer_full_budget_required, min_slack)
            return AdmissionCheck(
                allowed=True,
                reason="admitted",
                baseline_cycle_complete=True,
                next_baseline_deadline_slack_s=next_baseline_deadline_slack_s,
                observer_full_budget_required=observer_full_budget_required,
                slack_after_baseline_reserve=min_slack,
            )

    def get_status(self) -> dict:
        """Current budget status (for observability, not for admission decisions)."""
        with self._lock:
            now = _validate_clock(self.clock())
            self._check_clock_monotonic(now)
            self._rollover_day_if_needed(now)
            self._prune_rpm_window(now)
            rpm_used = self._count_rpm_in_window()
            daily_used = self._daily_used
            rpm_slack, daily_slack = self._available_slack_for_observer(now, rpm_used, daily_used)
            return {
                "rpm_used": rpm_used,
                "rpm_ceiling": self.rpm_ceiling,
                "rpm_remaining": max(0, self.rpm_ceiling - rpm_used),
                "daily_used": daily_used,
                "observer_daily_used": self._observer_daily_used,
                "daily_ceiling": self.daily_ceiling,
                "daily_remaining": max(0, self.daily_ceiling - daily_used),
                "baseline_daily_floor": self._baseline_daily_floor,
                "baseline_rpm_slots": self._baseline_rpm_slots,
                "observer_rpm_slack": rpm_slack,
                "observer_daily_slack": daily_slack,
                "observer_max_daily_proposal": OBSERVER_MAX_DAILY,
                "current_day_start_utc": self._current_day_start,
            }
