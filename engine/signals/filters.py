"""Filtros numéricos e portões de 'não operar'."""
from __future__ import annotations

import math

from engine.models import Regime, SignalSet


def break_even_win_rate(payout: float) -> float:
    """Taxa de acerto de empate para um payout. Ex.: 0.90 -> ~0.526."""
    return 1.0 / (1.0 + payout)


def min_acceptable_payout(margin: float = 0.02, max_win_rate: float = 0.60) -> float:
    """Payout mínimo para operar: empate + margem, com teto de acerto assumido."""
    if max_win_rate <= margin:
        return math.inf
    return 1.0 / (max_win_rate - margin) - 1.0


def passes_gates(
    signal: SignalSet,
    payout: float,
    in_news_blackout: bool,
) -> tuple[bool, list[str]]:
    """Aplica todos os portões. Devolve (passou, motivos em texto)."""
    reasons: list[str] = []
    if in_news_blackout:
        reasons.append("janela de notícia forte")
    if signal.regime == Regime.SIDEWAYS:
        reasons.append("mercado lateral")
    if payout < min_acceptable_payout():
        reasons.append("payout abaixo do mínimo aceitável")
    if any(math.isnan(float(value)) for value in signal.indicators.values()):
        reasons.append("indicador com valor NaN")
    return (False, reasons) if reasons else (True, ["ok"])
