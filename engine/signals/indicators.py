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
# Limiar da faixa de volatilidade extrema (item 21): ATR14/close acima
# dele classifica VOLATILE e alimenta a sombra de vol extrema e o guard
# de vol alta (fonte unica; consumidores importam daqui).
# Calibracao com dados reais: percentil 99,9 do ATR14/close em candles
# M15 de 25 pares forex ao longo de 12 meses = 0,002179 (maximo
# 0,003533); o limiar antigo de 0,004 ficava acima do maximo observado,
# ou seja, a faixa era vazia ate no dia mais extremo da amostra.
# 0,0022 e esse percentil arredondado para cima (lado conservador).
# O ATR cresce com a raiz do tempo do candle, entao o limiar escala com
# sqrt(granularidade/900): sem a escala a faixa tambem era vazia no M1
# do motor (maximo M1 real 0,001886 em 1,57M de candles dos 25 pares;
# p99,9 M1 = 0,000676 na janela recente medida).
LIMIAR_VOL_EXTREMA_M15 = 0.0022


def limiar_vol_extrema(granularity_s) -> float:
    """Limiar ATR14/close da faixa extrema para a granularidade dada.

    Granularidade ausente/invalida cai no M1 (menor limiar, lado que
    mais aperta: fail-closed, nunca afrouxa por falta de dado)."""
    if type(granularity_s) is not int or granularity_s <= 0:
        granularity_s = 60
    return LIMIAR_VOL_EXTREMA_M15 * math.sqrt(granularity_s / 900)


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
    limiar = limiar_vol_extrema(getattr(candles[-1], "granularity_s", 60))
    if indicators["atr_14"] / close > limiar:
        return Regime.VOLATILE
    if indicators["adx_14"] >= 25 and indicators["ema_20"] != indicators["ema_50"]:
        return Regime.TREND
    return Regime.SIDEWAYS
