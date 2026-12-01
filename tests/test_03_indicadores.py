import math

import numpy as np

from engine.models import Candle, Regime
from engine.signals.indicators import INDICATOR_NAMES, compute_indicators, detect_regime


def make_candles(closes: np.ndarray) -> list[Candle]:
    return [
        Candle(
            symbol="R_100",
            granularity_s=60,
            epoch=index * 60,
            open=float(close - 0.005),
            high=float(close + 0.02),
            low=float(close - 0.02),
            close=float(close),
        )
        for index, close in enumerate(closes)
    ]


def test_uptrend_is_trend_and_indicators_are_finite() -> None:
    rng = np.random.default_rng(17)
    closes = 100 + np.arange(100) * 0.1 + rng.normal(0, 0.005, 100)
    candles = make_candles(closes)

    indicators = compute_indicators(candles)

    assert set(INDICATOR_NAMES) <= indicators.keys()
    assert all(math.isfinite(indicators[name]) for name in INDICATOR_NAMES)
    assert detect_regime(candles, indicators) is Regime.TREND


def test_flat_market_is_sideways() -> None:
    rng = np.random.default_rng(29)
    closes = 100 + rng.normal(0, 0.005, 100)
    candles = make_candles(closes)

    indicators = compute_indicators(candles)

    assert detect_regime(candles, indicators) is Regime.SIDEWAYS


def test_requires_at_least_fifty_candles() -> None:
    candles = make_candles(np.linspace(100, 101, 49))

    try:
        compute_indicators(candles)
    except ValueError as error:
        assert str(error) == "poucos candles"
    else:
        raise AssertionError("esperava ValueError")
