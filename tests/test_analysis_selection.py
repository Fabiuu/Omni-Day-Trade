"""Contrato de seleção de análise do agente (contract120): JSON estrito."""
import dataclasses
import json

import pytest

from engine.agents.analysis_selection import (AnalysisSelection,
                                              SelectionError, receipt)

APPROVED = frozenset({"R_100"})
BASE = dict(symbol="R_100", granularity_s=120, candle_type="standard_ohlc",
            display_type="candlestick", history_start_epoch=1_700_000_000,
            history_end_epoch=1_700_060_000, evidence_refs=["manifest:abc"])


def sel(**over):
    data = dict(BASE, **over)
    return AnalysisSelection.from_json(json.dumps(data), approved_symbols=APPROVED)


def test_selecao_valida():
    s = sel()
    assert s.granularity_s == 120 and s.candle_type == "standard_ohlc"
    assert s.display_type == "candlestick" and s.evidence_refs == ("manifest:abc",)


def test_recusas_estaveis():
    with pytest.raises(SelectionError) as e:
        sel(candle_type="renko")
    assert e.value.reason == "candle_type_unsupported"
    for bad, reason in [
        ({"granularity_s": True}, "granularity_unsupported"),
        ({"granularity_s": 120.0}, "granularity_unsupported"),
        ({"granularity_s": "120"}, "granularity_unsupported"),
        ({"granularity_s": 45}, "granularity_unsupported"),
        ({"symbol": "BTCUSD"}, "symbol_not_approved"),
        ({"display_type": "tradingview"}, "display_type_unsupported"),
        ({"candle_type": "heikin_ashi_pro"}, "candle_type_unsupported"),
        ({"history_start_epoch": 200, "history_end_epoch": 100}, "invalid_history_window"),
        ({"history_start_epoch": 1.5}, "invalid_history_window"),
        ({"evidence_refs": "manifest:abc"}, "invalid_evidence_refs"),
    ]:
        with pytest.raises(SelectionError) as e:
            sel(**bad)
        assert e.value.reason == reason


def test_campo_extra_ou_faltante_recusado():
    data = dict(BASE, risk_limit=999)  # JSON do agente nunca toca risco
    with pytest.raises(SelectionError) as e:
        AnalysisSelection.from_json(json.dumps(data), approved_symbols=APPROVED)
    assert e.value.reason == "invalid_fields"
    data = dict(BASE)
    del data["display_type"]
    with pytest.raises(SelectionError):
        AnalysisSelection.from_json(json.dumps(data), approved_symbols=APPROVED)
    with pytest.raises(SelectionError):
        AnalysisSelection.from_json("{not json", approved_symbols=APPROVED)


def test_selecao_imutavel_e_sem_efeito_colateral():
    s = sel()
    assert dataclasses.is_dataclass(s) and s.__dataclass_params__.frozen
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.granularity_s = 60


def test_recibo_digest_estavel_e_honesto():
    s = sel(candle_type="heikin_ashi")
    coverage = {"bars_read": 120, "pages": 1, "partial_history": False}
    r1, r2 = receipt(s, coverage), receipt(s, coverage)
    assert r1 == r2
    assert len(r1["selection_digest_sha256"]) == 64
    assert r1["derived"] is True  # heikin_ashi marcado como derivado
    assert r1["analysis_timeframe_s"] == 120
    assert r1["coverage"] == coverage
    assert "contract_duration_s" not in r1  # seleção não carrega contrato
    s60 = sel(granularity_s=60, candle_type="standard_ohlc")
    assert receipt(s60, coverage)["selection_digest_sha256"] != r1["selection_digest_sha256"]
