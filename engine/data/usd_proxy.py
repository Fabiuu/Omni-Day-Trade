from __future__ import annotations

import math
from typing import Any

# frx pair keys (exact Deriv format)
FRX_PAIRS = (
    "frxEURUSD",
    "frxUSDJPY",
    "frxGBPUSD",
    "frxUSDCAD",
    "frxUSDCHF",
)

# Signed DXY weights (renormalized sum of absolute values = 0.958)
SIGNED_WEIGHTS = {
    "frxEURUSD": -0.576,
    "frxUSDJPY": 0.136,
    "frxGBPUSD": -0.119,
    "frxUSDCAD": 0.091,
    "frxUSDCHF": 0.036,
}

WEIGHT_SUM_ABS = 0.958
LABEL = "PROXY"

"""
Caveat: This module computes a USD PROXY (not DXY) from Deriv frx pairs.
It provides context only — no order signals, no clock/freshness guarantees.
"""


def _is_finite_number(value: Any) -> bool:
    """Return True if value is a finite int/float (not bool), without raising OverflowError."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_prices(data: dict[str, dict[str, Any]], label: str) -> tuple[Any, dict[str, float]] | None:
    """Validate that all 5 pairs exist with same epoch and positive finite prices.
    Returns (epoch, prices_dict) or None if invalid.
    Epoch is preserved as-is (int or float) without truncation.
    """
    if not isinstance(data, dict):
        return None

    # Check all 5 pairs present
    for pair in FRX_PAIRS:
        if pair not in data:
            return None

    epochs = []
    prices = {}

    for pair in FRX_PAIRS:
        entry = data[pair]
        if not isinstance(entry, dict):
            return None

        # Check required keys
        if "epoch" not in entry or "close" not in entry:
            return None

        epoch = entry["epoch"]
        close = entry["close"]

        # epoch must be finite number (int or float), not bool
        if not _is_finite_number(epoch):
            return None

        # close must be positive finite number (int or float), not bool
        if not _is_finite_number(close) or close <= 0:
            return None

        epochs.append(epoch)
        prices[pair] = float(close)

    # All 5 must have EXACT same epoch
    if len(set(epochs)) != 1:
        return None

    return epochs[0], prices


def usd_proxy_context(previous: dict[str, dict[str, Any]], current: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """
    Compute USD proxy context from previous and current tick snapshots.

    Args:
        previous: Dict mapping frxPAIR -> {epoch, close} for previous snapshot
        current: Dict mapping frxPAIR -> {epoch, close} for current snapshot

    Returns:
        Dict with keys: previous_epoch, as_of_epoch, label, log_return, return, available
        Or None if invalid/missing/mixed timestamp/non-finite/overflow
    """
    # Validate previous
    prev_validated = _validate_prices(previous, "previous")
    if prev_validated is None:
        return None
    prev_epoch, prev_prices = prev_validated

    # Validate current
    curr_validated = _validate_prices(current, "current")
    if curr_validated is None:
        return None
    curr_epoch, curr_prices = curr_validated

    # current epoch must be > previous epoch
    if not (curr_epoch > prev_epoch):
        return None

    # Compute log_return using fsum for accuracy
    # log_return = fsum(signed_weight / 0.958 * (log(current) - log(previous)))
    try:
        terms = []
        for pair in FRX_PAIRS:
            weight = SIGNED_WEIGHTS[pair]
            prev_price = prev_prices[pair]
            curr_price = curr_prices[pair]
            term = (weight / WEIGHT_SUM_ABS) * (math.log(curr_price) - math.log(prev_price))
            terms.append(term)

        log_return = math.fsum(terms)

        # Check for overflow/non-finite
        if not math.isfinite(log_return):
            return None

        ret = math.expm1(log_return)

        if not math.isfinite(ret):
            return None

    except (OverflowError, ValueError):
        return None

    return {
        "previous_epoch": prev_epoch,
        "as_of_epoch": curr_epoch,
        "label": LABEL,
        "log_return": log_return,
        "return": ret,
        "available": True,
    }
