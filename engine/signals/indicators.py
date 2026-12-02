"""Indicadores técnicos com pandas-ta. TAREFA 03 implementa."""
from __future__ import annotations

import math

from engine.models import Candle, Regime

# pandas/pandas_ta entram com import tardio dentro de compute_indicators
# (decisão registrada): sao ~110 MiB de RSS de boot e so este caminho os usa.
# Nada e removido: o primeiro ciclo que calcula indicadores importa e o
# cache de modulos do Python mantem o custo uma unica vez.

# Conjunto fixo de indicadores calculados a cada ciclo (nomes usados no journal):
# rsi_14, macd, macd_signal, macd_hist, bb_upper, bb_mid, bb_lower, atr_14,
# ema_20, ema_50, adx_14
INDICATOR_NAMES = [
    "rsi_14", "macd", "macd_signal", "macd_hist",
    "bb_upper", "bb_mid", "bb_lower", "atr_14",
    "ema_20", "ema_50", "adx_14",
]


def compute_indicators(candles: list[Candle]) -> dict[str, float]:
    """Calcula o conjunto fixo de indicadores sobre os candles (ordem crescente)."""
    if len(candles) < 50:
        raise ValueError("poucos candles")

    import pandas as pd
    import pandas_ta as ta  # noqa: F401 - registra o acessor .ta (mesmo padrao chart_study/base_study)

    ordered = sorted(candles, key=lambda candle: candle.epoch)
    frame = pd.DataFrame(
        {
            "open": [candle.open for candle in ordered],
            "high": [candle.high for candle in ordered],
            "low": [candle.low for candle in ordered],
            "close": [candle.close for candle in ordered],
        },
        index=[candle.epoch for candle in ordered],
    )
    frame.ta.rsi(length=14, append=True)
    frame.ta.macd(fast=12, slow=26, signal=9, append=True)
    frame.ta.bbands(length=20, std=2, append=True)
    frame.ta.atr(length=14, append=True)
    frame.ta.ema(length=20, append=True)
    frame.ta.ema(length=50, append=True)
    frame.ta.adx(length=14, append=True)

    columns = {
        "rsi_14": "RSI_14",
        "macd": "MACD_12_26_9",
        "macd_signal": "MACDs_12_26_9",
        "macd_hist": "MACDh_12_26_9",
        "bb_upper": "BBU_20_2.0_2.0",
        "bb_mid": "BBM_20_2.0_2.0",
        "bb_lower": "BBL_20_2.0_2.0",
        "atr_14": "ATRr_14",
        "ema_20": "EMA_20",
        "ema_50": "EMA_50",
        "adx_14": "ADX_14",
    }
    values = {name: float(frame[column].iloc[-1]) for name, column in columns.items()}
    if not all(math.isfinite(value) for value in values.values()):
        raise ValueError("indicadores indisponíveis")
    return values


def detect_regime(candles: list[Candle], indicators: dict[str, float]) -> Regime:
    """Classifica o cenário: TREND, SIDEWAYS ou VOLATILE (regras na tarefa 03)."""
    close = candles[-1].close
    if indicators["atr_14"] / close > 0.004:
        return Regime.VOLATILE
    if indicators["adx_14"] >= 25 and indicators["ema_20"] != indicators["ema_50"]:
        return Regime.TREND
    return Regime.SIDEWAYS
