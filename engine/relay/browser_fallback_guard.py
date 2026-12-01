"""Offline safety boundary for a future embedded browser. Not a browser driver.

No login, credential storage, DOM inspection, network, restarts or orders.
Unverified layout, account identity or source timestamps always block data.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from collections.abc import Mapping


@dataclass(frozen=True)
class BrowserFallbackPolicy:
    expected_layout: str
    max_source_age_s: float
    max_delivery_age_s: float
    enabled: bool = False

    def __post_init__(self):
        if type(self.enabled) is not bool or not isinstance(self.expected_layout, str) or not self.expected_layout.strip():
            raise ValueError("explicit layout contract and boolean enabled required")
        for age in (self.max_source_age_s, self.max_delivery_age_s):
            if isinstance(age, bool) or not isinstance(age, (int, float)) or not 0 < age <= 300:
                raise ValueError("explicit finite age limit required (0,300]")


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("source and local timestamps require explicit timezone")
    return value.astimezone(timezone.utc)


FIELDS = frozenset({'layout_version','account_mode','symbol','granularity_s',
                    'epoch','open','high','low','close','source_time','received_at'})


class BrowserFallbackGuard:
    def __init__(self, policy: BrowserFallbackPolicy):
        if not isinstance(policy, BrowserFallbackPolicy):
            raise ValueError("validated policy required")
        self.policy = policy
        self.state = "disabled" if not policy.enabled else "awaiting_user_login"
        self.reason = self.state
        self._accepted = None
        self._blocked = False

    def _block(self, reason):
        self.state = "blocked"
        self.reason = reason
        self._accepted = None
        self._blocked = True
        return False

    def stop(self):
        self._accepted = None
        self._blocked = True
        self.state = self.reason = "stopped"

    def challenge(self):
        return self._block("user_interaction_required")

    def accept(self, snapshot, *, now):
        if not self.policy.enabled or self._blocked:
            return False
        try:
            clock = _utc(now)
            if not isinstance(snapshot, Mapping) or set(snapshot) != FIELDS:
                return self._block("layout_contract_mismatch")
            if snapshot['layout_version'] != self.policy.expected_layout:
                return self._block("layout_contract_mismatch")
            if snapshot['account_mode'] != 'demo':
                return self._block("demo_identity_not_verified")
            if snapshot['symbol'] != 'R_100' or type(snapshot['granularity_s']) is not int or snapshot['granularity_s'] != 60:
                return self._block("instrument_mismatch")
            epoch = snapshot['epoch']
            if type(epoch) is not int or epoch < 0 or epoch % 60:
                return self._block("invalid_epoch")
            source, received = _utc(snapshot['source_time']), _utc(snapshot['received_at'])
            if not source <= received <= clock:
                return self._block("future_or_reordered_timestamp")
            if source.timestamp() < epoch or source.timestamp() >= epoch + 60:
                return self._block("source_candle_identity_mismatch")
            if (clock-source).total_seconds() > self.policy.max_source_age_s or (clock-received).total_seconds() > self.policy.max_delivery_age_s:
                return self._block("stale_data")
            if self._accepted is not None and source < self._accepted['source_time']:
                return self._block("out_of_order_source")
            prices = [snapshot[k] for k in ('open','high','low','close')]
            if any(isinstance(p, bool) or not isinstance(p,(int,float)) or p <= 0 or p > 1e308 or not math.isfinite(p) for p in prices):
                return self._block("invalid_ohlc")
            o,h,l,c = prices
            if not l <= min(o,c) <= max(o,c) <= h:
                return self._block("invalid_ohlc")
            # Retain normalized market fields only, never raw DOM/page/session.
            self._accepted = dict(snapshot, source_time=source, received_at=received)
            self.state = "ready_readonly"
            self.reason = "validated_market_snapshot"
            return True
        except (ValueError, TypeError, OverflowError):
            return self._block("invalid_contract")

    def current(self, *, now):
        if self._accepted is None or self._blocked:
            return None
        try:
            clock = _utc(now)
        except (ValueError, TypeError, OverflowError):
            self._block("invalid_local_clock")
            return None
        source, received = self._accepted['source_time'], self._accepted['received_at']
        if clock < received:
            self._block("clock_rollback")
            return None
        if (clock-source).total_seconds() > self.policy.max_source_age_s or (clock-received).total_seconds() > self.policy.max_delivery_age_s:
            self._block("stale_data")
            return None
        result = dict(self._accepted)
        result['closed'] = result['epoch'] + 60 <= clock.timestamp()
        result['read_only'] = True
        result['orders_enabled'] = False
        return result
