import math

import numpy as np

from engine.models import Candle, Regime
from engine.signals.indicators import (INDICATOR_NAMES, LIMIAR_VOL_EXTREMA_M15,
                                       compute_indicators, detect_regime,
                                       limiar_vol_extrema)


def make_candles(closes: np.ndarray) -> list[Candle]:
    return [
        Candle(
            symbol="R_100",
            granularity_s=60,
            epoch=index * 60,
            open=float(close - 0.0005),
            high=float(close + 0.002),
            low=float(close - 0.002),
            close=float(close),
        )
        for index, close in enumerate(closes)
    ]


def test_uptrend_is_trend_and_indicators_are_finite() -> None:
    rng = np.random.default_rng(17)
    closes = 100 + np.arange(100) * 0.01 + rng.normal(0, 0.001, 100)
    candles = make_candles(closes)

    indicators = compute_indicators(candles)

    assert set(INDICATOR_NAMES) <= indicators.keys()
    assert all(math.isfinite(indicators[name]) for name in INDICATOR_NAMES)
    assert detect_regime(candles, indicators) is Regime.TREND


def test_flat_market_is_sideways() -> None:
    rng = np.random.default_rng(29)
    closes = 100 + rng.normal(0, 0.001, 100)
    candles = make_candles(closes)

    indicators = compute_indicators(candles)

    assert detect_regime(candles, indicators) is Regime.SIDEWAYS


def test_limiar_vol_extrema_calibrado_e_escala_por_granularidade() -> None:
    # Percentil 99,9 real M15 (0,002179) arredondado para cima; o
    # limiar antigo de 0,004 ficava acima do maximo real observado.
    assert LIMIAR_VOL_EXTREMA_M15 == 0.0022
    assert limiar_vol_extrema(900) == 0.0022
    assert limiar_vol_extrema(60) == 0.0022 * math.sqrt(60 / 900)
    assert limiar_vol_extrema(300) == 0.0022 * math.sqrt(300 / 900)
    # Granularidade ausente/invalida aperta (M1), nunca afrouxa.
    for invalida in (None, 0, -60, True, "900"):
        assert limiar_vol_extrema(invalida) == limiar_vol_extrema(60)


def test_regime_volatile_alcancavel_no_m1_e_no_m15() -> None:
    base = {"adx_14": 10.0, "ema_20": 100.0, "ema_50": 100.0}
    for granularity_s, atr in ((60, 0.06), (900, 0.23)):
        candles = [Candle(symbol="frxEURUSD", granularity_s=granularity_s,
                          epoch=0, open=100.0, high=100.0, low=100.0,
                          close=100.0)]
        assert detect_regime(candles, {**base, "atr_14": atr}) \
            is Regime.VOLATILE
    # Logo abaixo do limiar M1 nao e volatile.
    candles = [Candle(symbol="frxEURUSD", granularity_s=60, epoch=0,
                      open=100.0, high=100.0, low=100.0, close=100.0)]
    assert detect_regime(candles, {**base, "atr_14": 0.05}) \
        is Regime.SIDEWAYS


def test_requires_at_least_fifty_candles() -> None:
    candles = make_candles(np.linspace(100, 101, 49))

    try:
        compute_indicators(candles)
    except ValueError as error:
        assert str(error) == "poucos candles"
    else:
        raise AssertionError("esperava ValueError")
