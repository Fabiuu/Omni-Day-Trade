"""Indicadores tecnicos em Python puro (item 31: sem pandas no motor)."""
from __future__ import annotations

import math

from engine.models import Candle, Regime

# As formulas abaixo reproduzem a inicializacao e os NaNs do caminho
# anterior, sem importar pandas/pandas_ta/numba no processo do motor.
# Equivalencia numerica e ausencia desses modulos sao cobertas por teste.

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


_EPS = 2.220446049250313e-16
_NAN = float('nan')


def _ewm_alpha(values, alpha):
    out = []
    state = None
    for value in values:
        if not math.isfinite(value):
            out.append(_NAN if state is None else state)
            continue
        state = value if state is None else alpha * value + (1.0 - alpha) * state
        out.append(state)
    return out


def _rma(values, length):
    return _ewm_alpha(values, 1.0 / length)


def _ema_presma(values, length):
    out = [_NAN] * len(values)
    if len(values) < length:
        return out
    seed = sum(values[:length]) / length
    tail = _ewm_alpha([seed] + list(values[length:]), 2.0 / (length + 1))
    out[length - 1:] = tail
    return out


def _sma_series(values, length):
    out = [_NAN] * len(values)
    total = 0.0
    valid = 0
    for i, value in enumerate(values):
        if math.isfinite(value):
            total += value
            valid += 1
        if i >= length:
            old = values[i - length]
            if math.isfinite(old):
                total -= old
                valid -= 1
        if i >= length - 1 and valid == length:
            out[i] = total / length
    return out


def _rsi_series(closes, length=14):
    positive = [_NAN]
    negative = [_NAN]
    for prev, cur in zip(closes, closes[1:]):
        diff = cur - prev
        positive.append(diff if diff > 0 else 0.0)
        negative.append(diff if diff < 0 else 0.0)
    pos_avg = _rma(positive, length)
    neg_avg = _rma(negative, length)
    out = []
    for pos, neg in zip(pos_avg, neg_avg):
        denom = pos + abs(neg)
        out.append(100.0 * pos / denom if denom else _NAN)
    return out


def _macd_series(closes, fast=12, slow=26, signal=9):
    fast_ma = _ema_presma(closes, fast)
    slow_ma = _ema_presma(closes, slow)
    macd = [f - s if math.isfinite(f) and math.isfinite(s) else _NAN
            for f, s in zip(fast_ma, slow_ma)]
    first = next((i for i, v in enumerate(macd) if math.isfinite(v)), len(macd))
    signal_tail = _ema_presma(macd[first:], signal)
    signal_ma = [_NAN] * first + signal_tail
    hist = [m - s if math.isfinite(m) and math.isfinite(s) else _NAN
            for m, s in zip(macd, signal_ma)]
    return macd, signal_ma, hist


def _bbands_series(closes, length=20, std=2.0):
    mid = _sma_series(closes, length)
    upper = [_NAN] * len(closes)
    lower = [_NAN] * len(closes)
    for i in range(length - 1, len(closes)):
        window = closes[i - length + 1:i + 1]
        mean = mid[i]
        var = sum((v - mean) ** 2 for v in window) / (length - 1)
        dev = std * math.sqrt(var)
        upper[i] = mean + dev
        lower[i] = mean - dev
    return upper, mid, lower


def _non_zero_range(left, right):
    diffs = [a - b for a, b in zip(left, right)]
    if any(diff == 0 for diff in diffs):
        diffs = [diff + _EPS for diff in diffs]
    return diffs


def _true_range_series(highs, lows, closes, *, prenan=False):
    hl = _non_zero_range(highs, lows)
    out = []
    for i, (high, low) in enumerate(zip(highs, lows)):
        if i == 0:
            out.append(_NAN if prenan else abs(hl[i]))
        else:
            prev = closes[i - 1]
            out.append(max(abs(hl[i]), abs(high - prev), abs(prev - low)))
    return out


def _atr_series(highs, lows, closes, length=14, *, prenan=False):
    tr = _true_range_series(highs, lows, closes, prenan=prenan)
    if len(tr) >= length:
        seed_values = [v for v in tr[:length] if math.isfinite(v)]
        seed = sum(seed_values) / len(seed_values)
        tr = [_NAN] * (length - 1) + [seed] + tr[length:]
    return _rma(tr, length)


def _adx_series(highs, lows, closes, length=14):
    atr = _atr_series(highs, lows, closes, length, prenan=True)
    pos = [_NAN]
    neg = [_NAN]
    for i in range(1, len(closes)):
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        p = up if up > dn and up > 0 else 0.0
        n = dn if dn > up and dn > 0 else 0.0
        pos.append(0.0 if abs(p) < _EPS else p)
        neg.append(0.0 if abs(n) < _EPS else n)
    pos_rma = _rma(pos, length)
    neg_rma = _rma(neg, length)
    dmp = []
    dmn = []
    dx = []
    for a, p, n in zip(atr, pos_rma, neg_rma):
        if not math.isfinite(a) or a == 0:
            dmp.append(_NAN); dmn.append(_NAN); dx.append(_NAN); continue
        k = 100.0 / a
        plus = k * p
        minus = k * n
        dmp.append(plus); dmn.append(minus)
        denom = plus + minus
        dx.append(100.0 * abs(plus - minus) / denom if denom else _NAN)
    return _rma(dx, length), dmp, dmn


def _stoch_k_series(highs, lows, closes, length=14, smooth=3):
    raw = [_NAN] * len(closes)
    ranges = []
    windows = []
    for i in range(length - 1, len(closes)):
        hh = max(highs[i - length + 1:i + 1])
        ll = min(lows[i - length + 1:i + 1])
        windows.append((i, hh, ll))
        ranges.append(hh - ll)
    add_eps = any(v == 0 for v in ranges)
    for (i, hh, ll), diff in zip(windows, ranges):
        raw[i] = 100.0 * (closes[i] - ll) / (diff + (_EPS if add_eps else 0.0))
    first = next((i for i, v in enumerate(raw) if math.isfinite(v)), len(raw))
    return [_NAN] * first + _sma_series(raw[first:], smooth)


def compute_indicators(candles: list[Candle]) -> dict[str, float]:
    """Calcula o conjunto fixo de indicadores sobre os candles (ordem crescente)."""
    if len(candles) < 50:
        raise ValueError("poucos candles")
    ordered = sorted(candles, key=lambda candle: candle.epoch)
    highs = [c.high for c in ordered]
    lows = [c.low for c in ordered]
    closes = [c.close for c in ordered]
    macd, macd_signal, macd_hist = _macd_series(closes)
    bb_upper, bb_mid, bb_lower = _bbands_series(closes)
    adx, _, _ = _adx_series(highs, lows, closes)
    values = {
        "rsi_14": _rsi_series(closes)[-1],
        "macd": macd[-1],
        "macd_signal": macd_signal[-1],
        "macd_hist": macd_hist[-1],
        "bb_upper": bb_upper[-1],
        "bb_mid": bb_mid[-1],
        "bb_lower": bb_lower[-1],
        "atr_14": _atr_series(highs, lows, closes)[-1],
        "ema_20": _ema_presma(closes, 20)[-1],
        "ema_50": _ema_presma(closes, 50)[-1],
        "adx_14": adx[-1],
    }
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
