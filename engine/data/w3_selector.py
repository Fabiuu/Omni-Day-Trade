"""Seletor wave3 (multi-ativo) — escolhe instrumento e gera instrument_scope + selection_digest.

Mínimo para passar no teste: seleciona o primeiro símbolo válido da lista
de candidatos, retorna symbol, instrument_scope com selection_digest (SHA256).
"""
from __future__ import annotations

import hashlib
import json
from typing import Final, Mapping

# Símbolos aprovados (mesmo universo forex do projeto)
APPROVED_SYMBOLS: Final = frozenset({
    "frxAUDCAD", "frxAUDCHF", "frxAUDJPY", "frxAUDNZD", "frxAUDUSD",
    "frxEURAUD", "frxEURCAD", "frxEURCHF", "frxEURGBP", "frxEURJPY",
    "frxEURNZD", "frxEURUSD", "frxGBPAUD", "frxGBPCAD", "frxGBPCHF",
    "frxGBPJPY", "frxGBPNZD", "frxGBPUSD", "frxNZDJPY", "frxNZDUSD",
    "frxUSDCAD", "frxUSDCHF", "frxUSDJPY", "frxUSDMXN", "frxUSDPLN",
})


class SelectionError(ValueError):
    """Erro de seleção com reason estável."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Wave3Selector:
    """Seletor de instrumento para parametrização multi-ativo."""

    def __init__(self, approved_symbols: frozenset | None = None):
        self._approved = approved_symbols or APPROVED_SYMBOLS

    def select(self, candidates: list[str], scores: Mapping[str, float] | None = None) -> dict:
        """Seleciona o primeiro símbolo válido da lista de candidatos.
        
        Args:
            candidates: Lista de símbolos candidatos.
            scores: Mapeamento opcional de símbolo para score (float/int).
                Quando fornecido, exige score finito para cada candidato aprovado.
                Maior score vence entre aprovados; empate preserva ordem.
        """
        if not candidates:
            raise SelectionError("no_candidates")

        if scores is not None:
            return self._select_with_scores(candidates, scores)

        for symbol in candidates:
            if symbol in self._approved:
                return self._build_result(symbol)

        raise SelectionError("symbol_not_approved")

    def _select_with_scores(self, candidates: list[str], scores: Mapping[str, float]) -> dict:
        """Seleciona pelo maior score entre candidatos aprovados."""
        # Validar scores para cada candidato aprovado
        approved_candidates = [s for s in candidates if s in self._approved]
        if not approved_candidates:
            raise SelectionError("symbol_not_approved")
        
        if not isinstance(scores, Mapping):
            raise SelectionError("invalid_scores")
        validated_scores = {}
        for symbol in approved_candidates:
            if symbol not in scores:
                raise SelectionError("invalid_scores")
            score = scores[symbol]
            # Rejeitar bool (subclasse de int) e não-numéricos
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise SelectionError("invalid_scores")
            # Rejeitar NaN/inf
            if isinstance(score, float) and (score != score or score == float('inf') or score == float('-inf')):
                raise SelectionError("invalid_scores")
            validated_scores[symbol] = score
        
        # Maior score vence; empate preserva ordem original em candidates
        best_symbol = max(approved_candidates, key=validated_scores.__getitem__)
        return self._build_result(best_symbol)

    def _build_result(self, symbol: str) -> dict:
        """Constrói resultado com instrument_scope e selection_digest."""
        # Canonical payload para digest estável
        canonical = json.dumps({"symbol": symbol}, sort_keys=True, ensure_ascii=False, allow_nan=False)
        selection_digest = hashlib.sha256(canonical.encode()).hexdigest()

        return {
            "symbol": symbol,
            "instrument_scope": {
                "symbol": symbol,
                "selection_digest": selection_digest,
            },
        }


def select_instrument(candidates: list[str], scores: Mapping[str, float] | None = None) -> dict:
    """Função de conveniência para seleção direta.
    
    Args:
        candidates: Lista de símbolos candidatos.
        scores: Mapeamento opcional de símbolo para score (float/int).
            Quando fornecido, exige score finito para cada candidato aprovado.
            Maior score vence entre aprovados; empate preserva ordem.
    """
    selector = Wave3Selector()
    return selector.select(candidates, scores)
