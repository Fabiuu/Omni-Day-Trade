"""Auditoria de seleção wave3 - wrapper puro sobre select_instrument com reason detalhado.

Não adiciona I/O, logs, timestamps, fórmulas de mercado, executor, nem altera o seletor.
Reutiliza APPROVED_SYMBOLS do seletor existente.
"""
from __future__ import annotations

from typing import Mapping

from engine.data.w3_selector import (
    APPROVED_SYMBOLS,
    select_instrument,
)


def audit_selection(
    candidates: list[str],
    scores: Mapping[str, float] | None = None,
) -> dict:
    """Audita a seleção chamando select_instrument e anexando reason detalhado.

    Args:
        candidates: Lista de símbolos candidatos.
        scores: Mapeamento opcional de símbolo para score (float/int).

    Returns:
        Dict com:
        - symbol: símbolo selecionado
        - selected_score: score do selecionado (None se scores não fornecido)
        - reason: "first_approved_without_scores" | "highest_score" | "tied_highest_score_original_order"
        - selection_digest: digest SHA256 estável do resultado

    Raises: SelectionError propagado de select_instrument (no_candidates, symbol_not_approved, invalid_scores).
    """
    # Chama o seletor existente para validar e obter symbol + selection_digest
    result = select_instrument(candidates, scores)
    symbol = result["symbol"]
    selection_digest = result["instrument_scope"]["selection_digest"]

    # Sem scores: reason é primeiro aprovado
    if scores is None:
        return {
            "symbol": symbol,
            "selected_score": None,
            "reason": "first_approved_without_scores",
            "selection_digest": selection_digest,
        }

    # Com scores: determinar reason baseado em empate entre aprovados distintos
    # selected_score é o score do símbolo selecionado
    selected_score = scores[symbol]

    # winners = set(s for s in candidates if s in APPROVED_SYMBOLS and scores[s] == selected_score)
    winners = {s for s in candidates if s in APPROVED_SYMBOLS and scores.get(s) == selected_score}

    if len(winners) > 1:
        reason = "tied_highest_score_original_order"
    else:
        reason = "highest_score"

    return {
        "symbol": symbol,
        "selected_score": selected_score,
        "reason": reason,
        "selection_digest": selection_digest,
    }
