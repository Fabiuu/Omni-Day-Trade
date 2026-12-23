"""Estudo de grafico calculado (decisão registrada, aprovado 12:42; +DI/-DI item 8).

Sinais deterministicos sobre candles M1 fechados: +DI/-DI, estocastico,
Bollinger, padroes de candle, pivos suporte/resistencia, Fibonacci da
ultima perna e tendencia em multiplos tempos (M5/M15). Cada sinal vota
-1 (PUT), 0 (neutro/sem sinal) ou +1 (CALL). Sem LLM, sem rede, sem
autoridade: os nomes entram no aprendizado numerico com peso aprendido
comecando baixo; nada aqui muda gate, quorum ou presenca.
"""
from __future__ import annotations

import math

from engine.models import Candle
from engine.signals.indicators import (_adx_series, _atr_series,
                                       _bbands_series, _stoch_k_series)

CHART_SIGNAL_NAMES = (
    'plus_di_cross', 'stoch_extreme', 'bollinger_touch', 'candle_pattern',
    'pivot_sr', 'fibonacci_zone', 'mtf_trend',
)



def _sinal(valor):
    if valor > 0:
        return 1
    if valor < 0:
        return -1
    return 0


def _padroes_candle(ordered):
    """Engolfo/martelo/doji/estrela nas 2 ultimas velas fechadas."""
    if len(ordered) < 2:
        return 0
    a, b = ordered[-2], ordered[-1]
    corpo_b = b.close - b.open
    range_b = b.high - b.low
    if range_b <= 0:
        return 0
    # doji: corpo <= 10% do range = indecisao, neutro
    if abs(corpo_b) <= 0.1 * range_b:
        return 0
    pavio_inf = min(b.open, b.close) - b.low
    pavio_sup = b.high - max(b.open, b.close)
    # martelo: pavio inferior >= 2x corpo, pavio superior pequeno
    if corpo_b > 0 and pavio_inf >= 2 * abs(corpo_b) and pavio_sup <= abs(corpo_b):
        return 1
    # estrela cadente: pavio superior >= 2x corpo, pavio inferior pequeno
    if corpo_b < 0 and pavio_sup >= 2 * abs(corpo_b) and pavio_inf <= abs(corpo_b):
        return -1
    # engolfo: corpo de b cobre o corpo de a
    corpo_a = a.close - a.open
    if corpo_b > 0 and corpo_a < 0 and b.close >= a.open and b.open <= a.close:
        return 1
    if corpo_b < 0 and corpo_a > 0 and b.open >= a.close and b.close <= a.open:
        return -1
    return 0


def _pivos(ordered, atr):
    """Pivo classico das ultimas 50 velas; toque em S1/R1 com folga 0.25*ATR."""
    janela = ordered[-50:]
    alta = max(c.high for c in janela)
    baixa = min(c.low for c in janela)
    fecho = ordered[-1].close
    pivo = (alta + baixa + fecho) / 3.0
    r1 = 2 * pivo - baixa
    s1 = 2 * pivo - alta
    folga = 0.25 * atr if atr > 0 else 0.0
    if fecho <= s1 + folga:
        return 1
    if fecho >= r1 - folga:
        return -1
    return 0


def _fibonacci(ordered):
    """Retracement 61.8% da ultima perna (50 velas): zona de reacao."""
    janela = ordered[-50:]
    alta = max(c.high for c in janela)
    baixa = min(c.low for c in janela)
    if alta <= baixa:
        return 0
    i_alta = max(range(len(janela)), key=lambda i: janela[i].high)
    i_baixa = min(range(len(janela)), key=lambda i: janela[i].low)
    fecho = ordered[-1].close
    pos = (fecho - baixa) / (alta - baixa)
    # perna de alta (topo depois do fundo): compra na zona 0.35..0.45
    if i_alta > i_baixa and 0.35 <= pos <= 0.45:
        return 1
    # perna de baixa: venda na zona 0.55..0.65
    if i_baixa > i_alta and 0.55 <= pos <= 0.65:
        return -1
    return 0


def _ema_series(fechos, n):
    alfa = 2.0 / (n + 1)
    ema = fechos[0]
    for f in fechos[1:]:
        ema = alfa * f + (1 - alfa) * ema
    return ema


def _resample(ordered, fator):
    """Agrupa velas M1 em blocos de `fator` minutos (OHLC)."""
    blocos = []
    for i in range(0, len(ordered) - fator + 1, fator):
        g = ordered[i:i + fator]
        blocos.append((g[0].open, max(c.high for c in g),
                       min(c.low for c in g), g[-1].close))
    return blocos


def _mtf_tendencia(ordered, h1_candles=None):
    """Tendencia M5/M15 (reamostradas) e H1 (velas proprias da Deriv,
    so leitura - decisão registrada) por EMA20xEMA50. Sem vela H1: voto so
    M5/M15. Qualquer tempo grafico sem amostra tira o consenso."""
    votos = []
    for fator in (5, 15):
        blocos = _resample(ordered, fator)
        if len(blocos) < 50:
            return 0
        fechos = [b[3] for b in blocos]
        e20 = _ema_series(fechos[-60:], 20) if len(fechos) >= 60 else _ema_series(fechos, 20)
        e50 = _ema_series(fechos, 50)
        votos.append(_sinal(e20 - e50))
    if h1_candles is not None:
        h1 = sorted(h1_candles, key=lambda c: c.epoch)
        if len(h1) < 50:
            return 0
        fechos_h1 = [c.close for c in h1]
        e20_h1 = _ema_series(fechos_h1[-60:], 20) if len(fechos_h1) >= 60 else _ema_series(fechos_h1, 20)
        e50_h1 = _ema_series(fechos_h1, 50)
        votos.append(_sinal(e20_h1 - e50_h1))
    if all(v == 1 for v in votos):
        return 1
    if all(v == -1 for v in votos):
        return -1
    return 0


def compute_chart_study(candles: list[Candle], *,
                        h1_candles: list[Candle] | None = None
                        ) -> dict[str, int]:
    """Calcula os 7 sinais do estudo de grafico sobre candles M1 fechados
    (ordem crescente). Requer >= 300 velas (MTF M15 precisa de 750;
    sem isso o MTF sai neutro). Levanta ValueError com < 60 velas.
    h1_candles (opcional): velas H1 proprias (busca read-only na Deriv);
    com elas o mtf_trend exige consenso M5/M15/H1 (decisão registrada)."""
    if len(candles) < 60:
        raise ValueError('poucos candles')
    ordered = sorted(candles, key=lambda c: c.epoch)

    highs = [c.high for c in ordered]
    lows = [c.low for c in ordered]
    closes = [c.close for c in ordered]
    _adx, dmp, dmn = _adx_series(highs, lows, closes)
    stoch = _stoch_k_series(highs, lows, closes)
    bb_upper, _bb_mid, bb_lower = _bbands_series(closes)
    atr = _atr_series(highs, lows, closes)[-1]
    plus_di = dmp[-1]
    minus_di = dmn[-1]
    stoch_k = stoch[-1]
    fecho = closes[-1]
    bb_sup = bb_upper[-1]
    bb_inf = bb_lower[-1]
    valores = (plus_di, minus_di, stoch_k, bb_sup, bb_inf, atr)
    if not all(math.isfinite(v) for v in valores):
        raise ValueError('estudo indisponivel')

    saida = {
        'plus_di_cross': _sinal(plus_di - minus_di),
        'stoch_extreme': 1 if stoch_k < 20 else (-1 if stoch_k > 80 else 0),
        'bollinger_touch': 1 if fecho <= bb_inf else (-1 if fecho >= bb_sup else 0),
        'candle_pattern': _padroes_candle(ordered),
        'pivot_sr': _pivos(ordered, atr),
        'fibonacci_zone': _fibonacci(ordered),
        'mtf_trend': (_mtf_tendencia(ordered, h1_candles)
                      if len(ordered) >= 750 else 0),
    }
    return saida
