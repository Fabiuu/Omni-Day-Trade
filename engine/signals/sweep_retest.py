"""Bounded generic offline sweep/retest OBSERVATION detector (shadow only).

Detects price excursions beyond a reference level and subsequent retests.
No trading logic, no orders, no confidence/winrate. Pure observation.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Literal


SweepSide = Literal["low", "high"]


@dataclass(frozen=True)
class SweepRetestEvent:
    level: float
    sweep_side: SweepSide
    sweep_epoch: int
    sweep_confirmed_at: int
    retest_epoch: int
    retest_confirmed_at: int
    level_known_at: int


@dataclass(frozen=True)
class SweepRetestResult:
    available: bool
    reason: str
    events: tuple[SweepRetestEvent, ...]
    shadow_only: bool = True
    calibrated: bool = False


def _finite(value) -> bool:
    """Check if value is a finite number (excludes bool)."""
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def _validate_scalar_config(
    current_epoch: int,
    level_known_at: int,
    level: float,
    retest_tolerance: float,
    max_retest_candles: int,
) -> str | None:
    """Validate scalar configuration. Returns error message or None if valid."""
    if type(current_epoch) is not int or current_epoch < 0:
        return "current_epoch must be a non-negative integer (not bool)"
    if type(level_known_at) is not int or level_known_at < 0:
        return "level_known_at must be a non-negative integer (not bool)"
    if level_known_at > current_epoch:
        return "level_known_at cannot exceed current_epoch"
    if not _finite(level):
        return "level must be a finite number (not bool, string, NaN, or inf)"
    if not _finite(retest_tolerance) or retest_tolerance < 0:
        return "retest_tolerance must be a finite non-negative number"
    if type(max_retest_candles) is not int:
        return "max_retest_candles must be an integer (not bool)"
    if not 1 <= max_retest_candles <= 100:
        return "max_retest_candles must be in range 1..100"
    # Validate tolerance band arithmetic for overflow
    try:
        _ = level - retest_tolerance
        _ = level + retest_tolerance
        if not _finite(level - retest_tolerance) or not _finite(level + retest_tolerance):
            return "tolerance band arithmetic overflow"
    except (OverflowError, ValueError):
        return "tolerance band arithmetic overflow"
    return None


def _validate_candle_metadata(candles: list, current_epoch: int) -> tuple[list, str | None]:
    """Validate and select closed candles. Returns (selected_candles, error_message)."""
    selected = []
    for candle in candles:
        epoch = getattr(candle, 'epoch', None)
        if type(epoch) is not int or epoch < 0:
            return [], "invalid epoch"
        if epoch > current_epoch:
            continue  # Future candle - ignore without validating OHLC
        granularity = getattr(candle, 'granularity_s', None)
        if type(granularity) is not int or granularity <= 0:
            return [], "non-positive granularity or invalid integer"
        if epoch + granularity > current_epoch:
            continue  # Incomplete candle - ignore without validating OHLC
        selected.append(candle)
        if len(selected) > 5000:
            return [], "too many candles (max 5000)"
    
    if not selected:
        return [], "no closed candles"
    
    # Validate metadata consistency
    first = selected[0]
    if not isinstance(getattr(first, 'symbol', None), str) or not first.symbol:
        return [], "invalid symbol"
    
    previous_epoch = -1
    for candle in selected:
        if getattr(candle, 'symbol', None) != first.symbol:
            return [], "mixed symbols"
        if getattr(candle, 'granularity_s', None) != first.granularity_s:
            return [], "mixed granularity"
        epoch = candle.epoch
        if epoch <= previous_epoch:
            return [], "non-chronological or duplicate epoch"
        # Check contiguity (gap detection)
        if previous_epoch >= 0:
            expected = previous_epoch + first.granularity_s
            if epoch != expected:
                return [], "gap in candle series"
        previous_epoch = epoch
        
        # Validate finite OHLC
        for k in ('open', 'high', 'low', 'close'):
            val = getattr(candle, k, None)
            if not _finite(val):
                return [], "non-finite or invalid OHLC"
        # Validate OHLC consistency
        if not (candle.low <= candle.open <= candle.high and candle.low <= candle.close <= candle.high):
            return [], "OHLC outside low-high range"
    
    return selected, None


def detect_sweep_retests(
    candles: list,
    current_epoch: int,
    *,
    level: float,
    level_known_at: int,
    sweep_side: SweepSide,
    retest_tolerance: float,
    max_retest_candles: int,
) -> SweepRetestResult:
    """
    Detect sweep/retest observation events.
    
    Args:
        candles: List of Candle objects (may include future/incomplete)
        current_epoch: Current time in seconds UTC (only closed candles <= this used)
        level: Externally supplied reference level (POC, swing, etc.)
        level_known_at: Epoch when level became known (causality gate)
        sweep_side: "low" (excursion below level) or "high" (excursion above level)
        retest_tolerance: Inclusive band around level for retest confirmation
        max_retest_candles: Max candles after sweep to wait for retest (1..100)
    
    Returns:
        SweepRetestResult with available/reason/events (shadow_only=True, calibrated=False)
    """
    # Validate scalar config
    config_error = _validate_scalar_config(current_epoch, level_known_at, level, retest_tolerance, max_retest_candles)
    if config_error:
        raise ValueError(config_error)
    
    if sweep_side not in ("low", "high"):
        raise ValueError("sweep_side must be 'low' or 'high'")
    
    # Validate and select closed candles
    selected, meta_error = _validate_candle_metadata(candles, current_epoch)
    if meta_error:
        return SweepRetestResult(False, meta_error, ())
    
    # Filter to candles starting at or after level_known_at (causality)
    eligible = [c for c in selected if c.epoch >= level_known_at]
    if not eligible:
        return SweepRetestResult(True, "no eligible candles after level_known_at", ())
    
    # Precompute tolerance band
    band_low = level - retest_tolerance
    band_high = level + retest_tolerance
    
    # One pending sweep: later excursions cannot reset it or extend its deadline.
    events = []
    pending = None
    for index, candle in enumerate(eligible):
        if pending is not None:
            sweep_index, sweep = pending
            if index - sweep_index > max_retest_candles:
                pending = None  # This candle may now start a new sweep.
            else:
                reclaimed = candle.close > level if sweep_side == "low" else candle.close < level
                if not reclaimed:
                    pending = None  # Invalidating candle cannot also reclaim.
                    continue
                intersects = candle.low <= band_high and candle.high >= band_low
                if intersects:
                    events.append(SweepRetestEvent(
                        level, sweep_side, sweep.epoch,
                        sweep.epoch + sweep.granularity_s,
                        candle.epoch, candle.epoch + candle.granularity_s,
                        level_known_at))
                    pending = None
                continue  # Never reuse pending/confirmation candles as new sweeps.
        sweep = (candle.low < level and candle.close > level) if sweep_side == "low" else (candle.high > level and candle.close < level)
        if sweep:
            pending = (index, candle)
    return SweepRetestResult(True, "ok", tuple(events))
