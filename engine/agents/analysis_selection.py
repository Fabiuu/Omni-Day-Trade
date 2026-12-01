"""Contrato de seleção de análise do agente (perfil contract120, desenho dev A).

O agente propõe JSON estrito, não código: {symbol, granularity_s,
candle_type, display_type, history_start_epoch, history_end_epoch,
evidence_refs}. O host valida e produz um recibo com digest e cobertura.

A seleção NÃO altera contrato, duração, stake, limites de risco, latch
PARAR TUDO, cooldowns nem fonte de preços: ela só descreve como o agente
quer LER o histórico local. Renko/range/tick/volume são recusados como
unsupported (nunca fingidos com OHLC 1min).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from engine.data.history_repository import (ALLOWED_GRANULARITIES,
                                            MAX_BARS_PER_PAGE,
                                            MAX_PAGES_PER_DECISION,
                                            validate_granularity)

CANDLE_TYPES = ("standard_ohlc", "heikin_ashi")
DISPLAY_TYPES = ("candlestick", "ohlc_bar", "close_line")
FIELDS = ("symbol", "granularity_s", "candle_type", "display_type",
          "history_start_epoch", "history_end_epoch", "evidence_refs")
POLICY_VERSION = "analysis_selection_v1"


class SelectionError(ValueError):
    """Seleção inválida; reason é código estável [a-z0-9_]."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class AnalysisSelection:
    symbol: str
    granularity_s: int
    candle_type: str
    display_type: str
    history_start_epoch: int
    history_end_epoch: int
    evidence_refs: tuple

    @staticmethod
    def from_json(text, *, approved_symbols) -> "AnalysisSelection":
        if not isinstance(text, str) or len(text) > 4096:
            raise SelectionError("invalid_envelope")
        try:
            data = json.loads(text)
        except ValueError:
            raise SelectionError("invalid_json") from None
        if not isinstance(data, dict) or set(data) != set(FIELDS):
            raise SelectionError("invalid_fields")
        symbol = data["symbol"]
        if not isinstance(symbol, str) or symbol not in approved_symbols:
            raise SelectionError("symbol_not_approved")
        try:
            granularity = validate_granularity(data["granularity_s"])
        except ValueError:
            raise SelectionError("granularity_unsupported") from None
        candle = data["candle_type"]
        if not isinstance(candle, str) or candle not in CANDLE_TYPES:
            raise SelectionError("candle_type_unsupported")
        display = data["display_type"]
        if not isinstance(display, str) or display not in DISPLAY_TYPES:
            raise SelectionError("display_type_unsupported")
        start, end = data["history_start_epoch"], data["history_end_epoch"]
        if (type(start) is not int or type(end) is not int or start < 0
                or not start < end):
            raise SelectionError("invalid_history_window")
        refs = data["evidence_refs"]
        if (not isinstance(refs, list)
                or any(not isinstance(r, str) or not r or len(r) > 256 for r in refs)
                or len(refs) > 32):
            raise SelectionError("invalid_evidence_refs")
        return AnalysisSelection(symbol, granularity, candle, display,
                                 start, end, tuple(refs))

    def canonical(self) -> str:
        return json.dumps({
            "symbol": self.symbol, "granularity_s": self.granularity_s,
            "candle_type": self.candle_type, "display_type": self.display_type,
            "history_start_epoch": self.history_start_epoch,
            "history_end_epoch": self.history_end_epoch,
            "evidence_refs": list(self.evidence_refs),
            "policy": POLICY_VERSION,
        }, sort_keys=True, ensure_ascii=False, allow_nan=False)


def receipt(selection: AnalysisSelection, coverage: dict) -> dict:
    """Recibo do host: digest da seleção + cobertura efetivamente lida.
    Nunca afirma que o agente leu todo o histórico."""
    if not isinstance(selection, AnalysisSelection):
        raise ValueError("validated selection required")
    digest = hashlib.sha256(selection.canonical().encode()).hexdigest()
    return {
        "schema": "omnidayt.analysis_receipt.v1",
        "policy": POLICY_VERSION,
        "selection_digest_sha256": digest,
        "symbol": selection.symbol,
        "analysis_timeframe_s": selection.granularity_s,
        "candle_type": selection.candle_type,
        "display_type": selection.display_type,
        "derived": selection.candle_type != "standard_ohlc",
        "coverage": coverage,
        "limits": {"max_bars_per_page": MAX_BARS_PER_PAGE,
                   "max_pages_per_decision": MAX_PAGES_PER_DECISION},
    }
