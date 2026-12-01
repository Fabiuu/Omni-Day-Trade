# -*- coding: utf-8 -*-
"""Indicadores sobre páginas servidas pelo runtime de seleção (frente D, v3).

Resposta ao dev A (rodadas do patch9 v1/v2):
- Heikin Ashi é page-local (seed = 1º bar da página): QUALQUER entrada com
  barras derivadas tem continuity="page_local_only" - inclusive página única.
  Multi-página derivada NUNCA é concatenada: resultado POR PÁGINA
  (values_per_page) com value=None no topo;
- mistura é rejeitada, não misturada: símbolo único, granularidade única,
  candle_type/algorithm homogêneo (raw e HA não se misturam, nem na mesma
  página nem entre páginas), epochs estritamente crescentes e CONTÍGUOS;
- validação estrita: tipos canônicos (epoch/granularity_s int, sem coação de
  float/bool/str), OHLC finito e POSSÍVEL (high >= max(open,close),
  low <= min(open,close), high >= low), granularidade declarada da página
  igual à das barras e > 0;
- páginas fora de ordem são ORDENADAS pelo primeiro epoch antes do cálculo
  cross-page (ordenar != misturar: duplicata/gap continuam erro);
- bars_used = barras EFETIVAMENTE consumidas; ausência honesta (None).
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence

INDICATOR_VERSION = "selection_indicators_v4"

# boundary de tipos de vela (dev A, rodada v4): enum FECHADO. Declaração
# nova de candle_type/algorithm fora daqui é erro, nunca inferência.
SUPPORTED_CANDLE_TYPES = frozenset({"raw", "heikin_ashi"})
# algoritmos suportados por tipo; None = omitido (usa o padrão do tipo)
SUPPORTED_ALGORITHMS = {
    "raw": frozenset({"standard_ohlc"}),
    "heikin_ashi": frozenset({"ha-classic", "ha-v1"}),
}


class IndicatorError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _strict_int(x: Any) -> int:
    """int canônico ou erro: sem coação de bool/float/str."""
    if isinstance(x, bool) or not isinstance(x, int):
        raise IndicatorError("invalid_type")
    return x


def _strict_number(x: Any) -> float:
    """número real finito ou erro: bool/str não são preço."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise IndicatorError("invalid_type")
    if not math.isfinite(x):
        raise IndicatorError("invalid_numeric")
    return float(x)


def _candle_kind(b: Mapping) -> tuple:
    """(candle_type, algorithm) canônicos de UMA vela, com validação exata.

    - candle_type declarado precisa estar no enum fechado (desconhecido =>
      unknown_candle_type, nunca inferência por prefixo);
    - 'derived' contradizendo candle_type (derived=True + 'raw', ou
      derived=False + 'heikin_ashi') => conflicting_candle_declaration;
    - algorithm, quando presente, precisa ser suportado PARA o tipo
      (unsupported_algorithm); omitido cai no padrão do tipo.
    """
    ct = b.get("candle_type")
    if ct is not None:
        if not isinstance(ct, str) or ct not in SUPPORTED_CANDLE_TYPES:
            raise IndicatorError("unknown_candle_type")
    derived = b.get("derived")
    if derived is not None and not isinstance(derived, bool):
        raise IndicatorError("invalid_type")
    if ct is None:
        ct = "heikin_ashi" if derived else "raw"
    elif derived is not None and derived != (ct == "heikin_ashi"):
        raise IndicatorError("conflicting_candle_declaration")
    algo = b.get("algorithm")
    if algo is not None:
        if not isinstance(algo, str) or not algo:
            raise IndicatorError("invalid_type")
        if algo not in SUPPORTED_ALGORITHMS[ct]:
            raise IndicatorError("unsupported_algorithm")
    else:
        algo = "standard_ohlc" if ct == "raw" else "ha-classic"
    return ct, algo


def _validate_bar(b: Mapping) -> dict:
    o = _strict_number(b.get("open"))
    h = _strict_number(b.get("high"))
    l = _strict_number(b.get("low"))
    c = _strict_number(b.get("close"))
    if h < l or h < max(o, c) or l > min(o, c):
        raise IndicatorError("impossible_ohlc")
    epoch = _strict_int(b.get("epoch"))
    g = _strict_int(b.get("granularity_s"))
    if g < 1:
        raise IndicatorError("invalid_granularity")
    ct, algo = _candle_kind(b)
    return {"open": o, "high": h, "low": l, "close": c,
            "epoch": epoch, "granularity_s": g,
            "kind": "%s:%s" % (ct, algo), "candle_type": ct}


def _validated_page(page: Mapping) -> tuple:
    """Valida UMA página: barras canônicas/possíveis, tipo de vela homogêneo,
    granularidade declarada == das barras e > 0, epochs únicos/crescentes/
    contíguos. Retorna (barras ordenadas, granularidade, kind)."""
    symbol = page.get("symbol")
    if not isinstance(symbol, str) or not symbol:
        raise IndicatorError("missing_symbol")  # identidade completa exigida
    raw = list(page.get("bars") or [])
    if not raw:
        raise IndicatorError("missing_input")
    bars = [_validate_bar(b) for b in raw]
    kinds = {b["kind"] for b in bars}
    if len(kinds) > 1:
        raise IndicatorError("mixed_candle_types")
    grans = {b["granularity_s"] for b in bars}
    if len(grans) > 1:
        raise IndicatorError("mixed_granularity")
    g = next(iter(grans))
    declared = page.get("granularity_s")
    if declared is not None and _strict_int(declared) != g:
        raise IndicatorError("granularity_mismatch")
    bars.sort(key=lambda b: b["epoch"])
    epochs = [b["epoch"] for b in bars]
    if len(epochs) != len(set(epochs)):
        raise IndicatorError("duplicate_epochs")
    for a, b_ in zip(epochs, epochs[1:]):
        if b_ - a != g:
            raise IndicatorError("non_contiguous_history")
    return bars, g, next(iter(kinds))


def sma(values: Sequence[float], n: int) -> Optional[float]:
    """Média simples dos últimos n valores; None se dados < n (honesto)."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise IndicatorError("invalid_n")
    if len(values) < n:
        return None
    return sum(values[-n:]) / n


def ema(values: Sequence[float], n: int) -> Optional[float]:
    """EMA clássica (semente = SMA dos primeiros n); None se dados < n."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise IndicatorError("invalid_n")
    if len(values) < n:
        return None
    k = 2.0 / (n + 1)
    e = sum(values[:n]) / n
    for v in values[n:]:
        e = v * k + e * (1 - k)
    return e


def rsi(closes: Sequence[float], n: int = 14) -> Optional[float]:
    """RSI de Wilder; None se dados < n+1. Sem suavização fingida em série curta."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise IndicatorError("invalid_n")
    if len(closes) < n + 1:
        return None
    gains, losses = [], []
    for a, b in zip(closes, closes[1:]):
        d = b - a
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains[:n]) / n
    avg_loss = sum(losses[:n]) / n
    for g, l in zip(gains[n:], losses[n:]):
        avg_gain = (avg_gain * (n - 1) + g) / n
        avg_loss = (avg_loss * (n - 1) + l) / n
    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0.0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def atr(bars: Sequence[Mapping], n: int = 14) -> Optional[float]:
    """ATR de Wilder sobre barras OHLC; None se dados < n+1."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise IndicatorError("invalid_n")
    if len(bars) < n + 1:
        return None
    trs = []
    prev_close = None
    for b in bars:
        h, l, c = b["high"], b["low"], b["close"]
        if prev_close is None:
            tr = h - l
        else:
            tr = max(h - l, abs(h - prev_close), abs(l - prev_close))
        trs.append(tr)
        prev_close = c
    trs = trs[1:]  # primeiro TR não tem close anterior: descartado, não fingido
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


# quantas barras o cálculo EFETIVAMENTE consome (bars_used honesto)
def _bars_consumed(name: str, total: int, n: int) -> int:
    if name == "sma":
        return min(total, n)
    if name == "ema":
        return total if total >= n else 0
    return total if total >= n + 1 else 0  # rsi/atr


_REGISTRY = {
    "sma": lambda bars, n: sma([b["close"] for b in bars], n),
    "ema": lambda bars, n: ema([b["close"] for b in bars], n),
    "rsi": lambda bars, n: rsi([b["close"] for b in bars], n),
    "atr": lambda bars, n: atr(bars, n),
}


def compute_over_pages(pages: Sequence[Mapping], name: str, n: int) -> dict:
    """Computa um indicador sobre páginas servidas, com auditoria.

    Retorna dict: indicator, n, version, value (ou None honesto), bars_used,
    bars_available, symbol, granularity_s, candle_type, continuity
    ("continuous" só para raw contíguo; qualquer HA => "page_local_only"),
    values_per_page (quando page-local).
    Levanta IndicatorError(reason) em mistura ou entrada inválida.
    Páginas fora de ordem são ordenadas pelo primeiro epoch (documentado);
    duplicata/gap entre páginas continuam erro.
    """
    fn = _REGISTRY.get(name)
    if fn is None:
        raise IndicatorError("unknown_indicator")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise IndicatorError("invalid_n")
    if not pages:
        raise IndicatorError("missing_input")

    symbols = {p.get("symbol") for p in pages}
    if None in symbols or any(not isinstance(s, str) or not s for s in symbols):
        raise IndicatorError("missing_symbol")
    if len(symbols) > 1:
        raise IndicatorError("mixed_symbols")

    validated = [_validated_page(p) for p in pages]
    kinds = {k for _, _, k in validated}
    if len(kinds) > 1:
        raise IndicatorError("mixed_candle_types")  # raw e HA nunca se misturam
    grans = {g for _, g, _ in validated}
    if len(grans) > 1:
        raise IndicatorError("mixed_granularity")
    kind = next(iter(kinds))
    g = next(iter(grans))
    candle_type = next(iter(validated[0][0]))["candle_type"]
    derived = candle_type != "raw"  # enum fechado, sem startswith
    # ordenar páginas pelo primeiro epoch: ordenar != concatenar às cegas
    validated.sort(key=lambda t: t[0][0]["epoch"])

    if derived:
        # HA page-local: cada página é série independente (seed próprio),
        # QUALQUER quantidade de páginas. NUNCA série contínua fingida.
        per_page = [{"page_first_epoch": bars[0]["epoch"],
                     "bars": len(bars), "value": fn(bars, n)}
                    for bars, _, _ in validated]
        if len(validated) == 1:
            # página única: série interna consistente, ainda page-local
            return {
                "indicator": name, "n": n, "version": INDICATOR_VERSION,
                "value": per_page[0]["value"],
                "values_per_page": per_page,
                "bars_used": (_bars_consumed(name, per_page[0]["bars"], n)
                              if per_page[0]["value"] is not None else 0),
                "bars_available": per_page[0]["bars"],
                "symbol": next(iter(symbols)),
                "granularity_s": g,
                "candle_type": candle_type,
                "derived_heikin_ashi": True,
                "continuity": "page_local_only",
            }
        return {
            "indicator": name, "n": n, "version": INDICATOR_VERSION,
            "value": None,                      # honesto: sem série contínua
            "values_per_page": per_page,
            "bars_used": 0,                     # nenhuma barra alimentou UM valor
            "bars_available": sum(p["bars"] for p in per_page),
            "symbol": next(iter(symbols)),
            "granularity_s": g,
            "candle_type": candle_type,
            "derived_heikin_ashi": True,
            "continuity": "page_local_only",
        }

    bars = [b for v_bars, _, _ in validated for b in v_bars]
    # concatenação cross-página (raw): contiguidade GLOBAL exigida
    if len(validated) > 1:
        epochs = [b["epoch"] for b in bars]
        if len(epochs) != len(set(epochs)):
            raise IndicatorError("duplicate_epochs")
        for a, b_ in zip(epochs, epochs[1:]):
            if b_ - a != g:
                raise IndicatorError("non_contiguous_history")
    value = fn(bars, n)
    return {
        "indicator": name, "n": n, "version": INDICATOR_VERSION,
        "value": value,
        "bars_used": _bars_consumed(name, len(bars), n) if value is not None else 0,
        "bars_available": len(bars),
        "symbol": next(iter(symbols)),
        "granularity_s": g,
        "candle_type": candle_type,
        "derived_heikin_ashi": False,
        "continuity": "continuous",
    }
