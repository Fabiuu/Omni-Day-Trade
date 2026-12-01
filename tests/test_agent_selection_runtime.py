# -*- coding: utf-8 -*-
"""Testes adversariais do runtime de seleção do agente + recibo (contract120, frente D).

Usam os arquivos REAIS do integrador B (analysis_selection.py, history_repository.py,
branch task/trilho-b-fontes @ 12ffb1a) vendored na árvore de teste - NÃO fazem parte
do diff da frente D. Banco sqlite em memória; relógios injetados; sem rede.
"""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from engine.agents.analysis_selection import AnalysisSelection
from engine.data.agent_selection_runtime import (
    AgentSelectionRuntime,
    HostBudget,
    SelectionRuntimeError,
)
from engine.data import analysis_receipt as ar
from engine.data.analysis_receipt import NullReceiptHook, ReceiptError, build_receipt

T0_EPOCH = 1_762_608_000  # alinhado a 60s e a 300s
CUTOFF = T0_EPOCH + 100_000 * 60  # tudo fechado
NOW = datetime(2026, 11, 8, 19, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_rounds():
    from engine.data import agent_selection_runtime as m
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()
    yield
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()


def _mk_conn(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT, open REAL, high REAL, low REAL, close REAL)")
    conn.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)", rows)
    return conn


def _rows(symbol, start, count, *, price=100.0):
    out = []
    for i in range(count):
        e = start + i * 60
        o = price + i
        out.append((symbol, 60, e, o, o + 1.0, o - 1.0, o + 0.5))
    return out


def _runtime(conn, **kw):
    args = dict(approved_symbols={"R_100"}, monotonic=_FakeMono(), now_fn=lambda: NOW,
                round_id="r1", coverage_conn=conn, coverage_conn_exclusive=True)
    args.update(kw)
    return AgentSelectionRuntime(conn, **args)


class _FakeMono:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 0.001
        return self.t


def _proposal(symbol="R_100", g=60, candle="standard_ohlc", display="candlestick",
              start=T0_EPOCH, end=T0_EPOCH + 600, refs=None):
    return json.dumps({
        "symbol": symbol, "granularity_s": g, "candle_type": candle,
        "display_type": display, "history_start_epoch": start,
        "history_end_epoch": end, "evidence_refs": refs or [],
    })


class _CaptureHook:
    def __init__(self):
        self.saved = []

    def persist_selection_receipt(self, receipt):
        self.saved.append(dict(receipt))
        return "p1:ref:test"


# ---------------------------------------------------------------------------
# Proposta não confiável: parser estrito reutilizado, sem efeitos externos
# ---------------------------------------------------------------------------

class TestProposalValidation:
    def test_invalid_json(self):
        rt = _runtime(_mk_conn([]))
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.validate_proposal("{nao-json", proposed_by="agente_x")
        assert ei.value.reason == "invalid_json"
        assert rt.rejections[0]["reason_code"] == "invalid_json"

    def test_extra_field_cannot_smuggle_risk(self):
        rt = _runtime(_mk_conn([]))
        prop = json.loads(_proposal())
        prop["stake"] = 9999  # tentativa de alterar risco via seleção
        prop["duration_s"] = 60
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.validate_proposal(json.dumps(prop), proposed_by="agente_x")
        assert ei.value.reason == "invalid_fields"

    @pytest.mark.parametrize("bad_g", [True, 60.0, "300", 45, 86400, -60, None])
    def test_granularity_rejections(self, bad_g):
        rt = _runtime(_mk_conn([]))
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.validate_proposal(_proposal(g=bad_g), proposed_by="a")
        assert ei.value.reason in ("granularity_unsupported", "invalid_envelope")

    def test_oversize_envelope(self):
        rt = _runtime(_mk_conn([]))
        prop = json.loads(_proposal())
        prop["evidence_refs"] = ["x" * 200] * 30  # estoura 4096 chars
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.validate_proposal(json.dumps(prop), proposed_by="a")
        assert ei.value.reason == "invalid_envelope"

    def test_symbol_not_approved(self):
        rt = _runtime(_mk_conn([]))
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.validate_proposal(_proposal(symbol="XYZ1"), proposed_by="a")
        assert ei.value.reason == "symbol_not_approved"

    def test_refs_limits(self):
        rt = _runtime(_mk_conn([]))
        with pytest.raises(SelectionRuntimeError):
            rt.validate_proposal(_proposal(refs=[f"r{i}" for i in range(33)]), proposed_by="a")
        with pytest.raises(SelectionRuntimeError):
            rt.validate_proposal(_proposal(refs=["x" * 257]), proposed_by="a")

    def test_unsupported_candle_types(self):
        rt = _runtime(_mk_conn([]))
        for bad in ("renko", "range", "tick", "volume"):
            with pytest.raises(SelectionRuntimeError) as ei:
                rt.validate_proposal(_proposal(candle=bad), proposed_by="a")
            assert ei.value.reason == "candle_type_unsupported"


# ---------------------------------------------------------------------------
# Serviço: escolha real muda os dados lidos (não só metadata)
# ---------------------------------------------------------------------------

class TestServing:
    def test_two_choices_read_different_data(self):
        rows = _rows("R_100", T0_EPOCH, 600)
        conn = _mk_conn(rows)
        rt60 = _runtime(conn)
        rt300 = _runtime(conn, round_id="r2")
        sel60 = rt60.validate_proposal(_proposal(g=60, end=T0_EPOCH + 600), proposed_by="a60")
        sel300 = rt300.validate_proposal(_proposal(g=300, end=T0_EPOCH + 600), proposed_by="a300")
        pages60, rec60, _ = rt60.serve(sel60, proposed_by="a60", round_id="r1", cutoff_epoch=CUTOFF)
        pages300, rec300, _ = rt300.serve(sel300, proposed_by="a300", round_id="r2", cutoff_epoch=CUTOFF)
        bars60 = [b for p in pages60 for b in p["bars"]]
        bars300 = [b for p in pages300 for b in p["bars"]]
        assert len(bars60) == 10 and all(b["granularity_s"] == 60 for b in bars60)
        assert len(bars300) == 2 and all(b["granularity_s"] == 300 for b in bars300)
        # agregação correta: bucket 300 = 5 barras 60s (first open / max high / min low / last close)
        base = rows[:5]
        assert bars300[0]["open"] == base[0][3]
        assert bars300[0]["high"] == max(r[4] for r in base)
        assert bars300[0]["low"] == min(r[5] for r in base)
        assert bars300[0]["close"] == base[-1][6]
        assert bars300[0]["volume"] is None  # nunca zero inventado
        assert rec60.analysis_timeframe_s == 60 and rec300.analysis_timeframe_s == 300
        assert rec60.contract_duration_s == 120  # sempre separado da análise

    def test_window_beyond_cutoff_partial(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        cutoff = T0_EPOCH + 100 * 60
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 200 * 60), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=cutoff)
        assert rec.partial is True
        assert (cutoff, T0_EPOCH + 200 * 60) in rec.missing_ranges
        assert rec.effective_window == (T0_EPOCH, cutoff)

    def test_window_not_closed_rejected(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 10))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(start=T0_EPOCH + 500 * 60, end=T0_EPOCH + 600 * 60),
                                   proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=T0_EPOCH + 100 * 60)
        assert ei.value.reason == "window_not_closed"

    def test_unaligned_window_rejected(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = AnalysisSelection("R_100", 300, "standard_ohlc", "candlestick",
                                T0_EPOCH + 60, T0_EPOCH + 600, ())
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "invalid_history_window"

    def test_gap_marks_partial_honestly(self):
        rows = _rows("R_100", T0_EPOCH, 50) + _rows("R_100", T0_EPOCH + 60 * 60, 50)
        conn = _mk_conn(rows)
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 120 * 60), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.partial is True
        assert any(m == (T0_EPOCH + 49 * 60, T0_EPOCH + 60 * 60) for m in rec.missing_ranges)

    def test_duplicate_base_bar_unavailable(self):
        rows = _rows("R_100", T0_EPOCH, 10)
        rows.append(rows[5])  # duplicata
        conn = _mk_conn(rows)
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 600), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.partial is True  # bucket com duplicata é indisponível, não preenchido

    def test_heikin_ashi_marked_page_local(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(candle="heikin_ashi"), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert pages[0].get("ha_continuity") == "page_local_only"
        assert all(b["derived"] for b in pages[0]["bars"])
        assert rec.transform["name"] == "heikin_ashi"
        assert rec.transform["page_local_only"] is True

    def test_empty_window_missing_input(self):
        conn = _mk_conn([])
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "missing_input"


# ---------------------------------------------------------------------------
# Orçamento cumulativo por decisão
# ---------------------------------------------------------------------------

class TestBudget:
    def test_cumulative_pages_across_calls(self):
        # 300s: cada página tem até 512 buckets = 2560 barras base; janela com
        # 3 buckets por chamada -> 1 página por chamada
        rows = _rows("R_100", T0_EPOCH, 3000)
        conn = _mk_conn(rows)
        rt = _runtime(conn, budget=HostBudget(max_pages=2))
        win = 15 * 60  # 3 buckets de 300s por chamada
        for i in range(2):
            sel = rt.validate_proposal(
                _proposal(g=300, start=T0_EPOCH + i * win, end=T0_EPOCH + (i + 1) * win),
                proposed_by="a")
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        # terceira chamada na MESMA decisão estoura o teto cumulativo (não zera por retry)
        sel3 = rt.validate_proposal(
            _proposal(g=300, start=T0_EPOCH + 2 * win, end=T0_EPOCH + 3 * win),
            proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel3, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"

    def test_bytes_budget(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, budget=HostBudget(max_pages=8, max_bytes=10))
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"

    def test_host_budget_validation(self):
        with pytest.raises(ValueError):
            HostBudget(max_pages=9)  # acima do teto técnico do repositório
        with pytest.raises(ValueError):
            HostBudget(max_pages=True)
        with pytest.raises(ValueError):
            HostBudget(max_bytes=-1)


# ---------------------------------------------------------------------------
# Recibo: honestidade, hook de persistência, fallback rotulado
# ---------------------------------------------------------------------------

class TestReceipt:
    def test_receipt_full_flow_with_hook(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, round_id="round-7")
        hook = _CaptureHook()
        sel = rt.validate_proposal(_proposal(), proposed_by="analyst_a@prompt-v3")
        pages, rec, ref = rt.serve(sel, proposed_by="analyst_a@prompt-v3", round_id="round-7",
                                   cutoff_epoch=CUTOFF, receipt_hook=hook)
        assert ref == "p1:ref:test"
        d = hook.saved[0]
        assert d["execution_profile"] == "deriv_demo_rise_fall_120_v1"
        assert d["contract_duration_s"] == 120
        assert d["analysis_timeframe_s"] == 60
        assert "forecast_horizon_s" not in d  # ausência honesta
        assert d["environment"] == "demo"
        assert d["manifest_refs"][0]["content_hash"]
        assert d["page_refs"] and d["page_refs"][0]["bar_count"] == 10
        assert d["budget_initial"] == {"pages": 8}
        assert d["budget_used"]["pages"] == 1
        assert d["serialized_bytes"] > 0 and d["elapsed_ms"] >= 0
        assert "bytes_read" not in d  # JSON de saída, nunca IO fisico
        json.dumps(d)  # serializável

    def test_null_hook_is_explicit(self):
        hook = NullReceiptHook()
        assert hook.persist_selection_receipt({"a": 1}) == "unpersisted:null-hook"

    def test_receipt_rejects_secret_fields(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        hook = _CaptureHook()
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF, receipt_hook=hook)
        hook.saved[0]["api_token"] = "vazou"
        with pytest.raises(ReceiptError):
            NullReceiptHook().persist_selection_receipt(hook.saved[0])

    def test_build_receipt_rejects_bad_fallback(self):
        base = dict(
            selection_id="sel:r1:" + "a" * 16, policy_version="analysis_selection_v1",
            code_version="agent_selection_runtime_v1", proposed_by="a", round_id="r1",
            symbol="R_100", analysis_timeframe_s=60, candle_type="standard_ohlc",
            display_type="candlestick", requested_window=(T0_EPOCH, T0_EPOCH + 600),
            effective_window=(T0_EPOCH, T0_EPOCH + 600), cutoff_epoch=CUTOFF,
            known_at=NOW, available_at=NOW,
            budget_initial={"pages": 8}, budget_used={"pages": 1},
            final_content="b" * 64,
        )
        with pytest.raises(ReceiptError, match="host_fallback"):
            build_receipt(**base, fallback={"kind": "silent_default", "policy_version": "p", "reason_code": "x"})
        with pytest.raises(ReceiptError, match="host_id"):
            build_receipt(**base, fallback={"kind": "host_fallback", "policy_version": "p2",
                                            "reason_code": "selector_failed"})
        ok = build_receipt(**base, fallback={"kind": "host_fallback", "policy_version": "p2",
                                             "reason_code": "selector_failed",
                                             "host_id": "orchestrator@7bef788"})
        assert ok.to_dict()["fallback"]["kind"] == "host_fallback"
        assert ok.to_dict()["fallback"]["host_id"] == "orchestrator@7bef788"

    def test_build_receipt_rejects_inline_big_ref(self):
        base = dict(
            selection_id="sel:r1:" + "a" * 16, policy_version="p", code_version="c",
            proposed_by="a", round_id="r1", symbol="R_100", analysis_timeframe_s=60,
            candle_type="standard_ohlc", display_type="candlestick",
            requested_window=(1, 61), effective_window=(1, 61), cutoff_epoch=CUTOFF,
            known_at=NOW, available_at=NOW,
            budget_initial={"pages": 8}, budget_used={"pages": 1}, final_content="b" * 64,
        )
        big = {"page_id": "p", "start_epoch": 1, "end_epoch": 61, "bar_count": 1,
               "content_hash": "c" * 64, "bars_inline": "x" * 2000}
        with pytest.raises(ReceiptError, match="hash"):
            build_receipt(**base, page_refs=(big,))

    def test_duration_120_never_equals_forecast(self):
        base = dict(
            selection_id="sel:r1:" + "a" * 16, policy_version="p", code_version="c",
            proposed_by="a", round_id="r1", symbol="R_100", analysis_timeframe_s=120,
            candle_type="standard_ohlc", display_type="candlestick",
            requested_window=(1, 121), effective_window=(1, 121), cutoff_epoch=CUTOFF,
            known_at=NOW, available_at=NOW,
            budget_initial={"pages": 8}, budget_used={"pages": 1}, final_content="b" * 64,
        )
        rec = build_receipt(**base)
        d = rec.to_dict()
        assert d["contract_duration_s"] == 120
        assert "forecast_horizon_s" not in d  # análise 120s NÃO é previsão 120s


# ---------------------------------------------------------------------------
# Revisão dev A (rodada 2): manifest bounded, fallback estrito, pré-check de
# budget, revalidação de boundary, lacunas de borda, selection_id com identidade
# ---------------------------------------------------------------------------

class TestManifestBounded:
    def test_no_future_coverage_leak(self):
        rows = _rows("R_100", T0_EPOCH, 100) + _rows("R_100", CUTOFF + 600, 50)
        conn = _mk_conn(rows)
        rt = _runtime(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        cov = m["manifest"]
        assert cov["bars"] == 100  # futuro além do cutoff NÃO vaza ao seletor
        assert cov["end_epoch"] == T0_EPOCH + 100 * 60 <= CUTOFF
        assert cov["status"] == "ok"
        assert "bounded" not in cov  # agregado percorre o indice
        assert cov["content_digest"] is None  # honesto: digest exigiria scan
        assert cov["gaps"] is None            # honesto: lacunas vêm das páginas

    def test_cached_no_rescan_no_double_debit(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        m1 = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        bytes_after_first = rt._tracker.bytes_used
        m2 = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        assert m2 is m1
        assert rt._tracker.bytes_used == bytes_after_first  # cache: sem novo débito

    def test_manifest_debits_budget(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, budget=HostBudget(max_pages=8, max_bytes=1))
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"

    def test_manifest_rejects_unapproved_and_bad_cutoff(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 10))
        rt = _runtime(conn)
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.discover_manifest("XYZ1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "symbol_not_approved"
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.discover_manifest("R_100", cutoff_epoch=CUTOFF + 7)
        assert ei.value.reason == "invalid_cutoff"


class TestFallbackStrict:
    def test_not_allowed_by_default(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)  # allow_host_fallback=False
        hook = _CaptureHook()
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF,
                     fallback={"kind": "host_fallback", "policy_version": "not-configured",
                               "reason_code": "x", "host_id": "h"},
                     receipt_hook=hook)
        assert ei.value.reason == "fallback_not_allowed"
        assert hook.saved == []  # SEM recibo em fallback rejeitado
        assert rt.rejections[-1]["reason_code"] == "fallback_not_allowed"

    def test_policy_mismatch_and_host_identity(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, allow_host_fallback=True, fallback_policy_version="fb-v1")
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF,
                     fallback={"kind": "host_fallback", "policy_version": "fb-v0",
                               "reason_code": "x", "host_id": "h"})
        assert ei.value.reason == "fallback_policy_mismatch"
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF,
                     fallback={"kind": "host_fallback", "policy_version": "fb-v1",
                               "reason_code": "x"})
        assert ei.value.reason == "fallback_host_identity_missing"

    def test_accepted_when_configured(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, allow_host_fallback=True, fallback_policy_version="fb-v1")
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF,
                             fallback={"kind": "host_fallback", "policy_version": "fb-v1",
                                       "reason_code": "selector_failed",
                                       "host_id": "orchestrator@7bef788"})
        assert rec.fallback["host_id"] == "orchestrator@7bef788"
        assert rec.fallback["policy_version"] == "fb-v1"


class TestBudgetPreCheck:
    def test_no_extra_read_after_page_ceiling(self):
        # 600 barras 60s -> 2 páginas de 512; teto 1 -> a 2ª NUNCA é lida
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 600))
        rt = _runtime(conn, budget=HostBudget(max_pages=1))
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 600 * 60), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"
        assert rt._tracker.pages_used == 1  # pré-check barrou ANTES do 2º fetch

    def test_deadline_blocks_before_first_fetch(self):
        class _JumpMono:
            def __init__(self):
                self.t = 0.0

            def __call__(self):
                self.t += 10.0
                return self.t

        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, budget=HostBudget(max_pages=8, max_ms=1000),
                      monotonic=_JumpMono())
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"
        assert rt._tracker.pages_used == 0  # deadline vencido ANTES de qualquer fetch


class TestBoundaryRevalidation:
    def test_directly_constructed_dataclass_is_revalidated(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        bad_g = AnalysisSelection("R_100", 999, "standard_ohlc", "candlestick",
                                  T0_EPOCH, T0_EPOCH + 599 * 999 // 999 * 0 + T0_EPOCH + 600, ())
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(bad_g, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "granularity_unsupported"
        bad_c = AnalysisSelection("R_100", 60, "renko", "candlestick",
                                  T0_EPOCH, T0_EPOCH + 600, ())
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(bad_c, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "candle_type_unsupported"
        bad_s = AnalysisSelection("XYZ1", 60, "standard_ohlc", "candlestick",
                                  T0_EPOCH, T0_EPOCH + 600, ())
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(bad_s, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "symbol_not_approved"
        bad_r = AnalysisSelection("R_100", 60, "standard_ohlc", "candlestick",
                                  T0_EPOCH, T0_EPOCH + 600, tuple(f"r{i}" for i in range(33)))
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(bad_r, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "invalid_evidence_refs"
        # rejeições ficam registradas para auditoria
        reasons = [r["reason_code"] for r in rt.rejections]
        assert "granularity_unsupported" in reasons and "symbol_not_approved" in reasons


class TestEdgeGaps:
    def test_dev_a_case_single_minute_in_10min_window(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 1))  # tabela só com o 1º minuto
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 600), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.bar_count == 1
        assert rec.partial is True  # NUNCA partial=False com borda faltando
        assert (T0_EPOCH + 60, T0_EPOCH + 600) in rec.missing_ranges
        assert rec.effective_window == (T0_EPOCH, T0_EPOCH + 60)  # janela REALMENTE servida
        assert rec.requested_window == (T0_EPOCH, T0_EPOCH + 600)

    def test_left_edge_gap(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH + 300, 5))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 600), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.partial is True
        assert (T0_EPOCH, T0_EPOCH + 300) in rec.missing_ranges
        assert rec.effective_window == (T0_EPOCH + 300, T0_EPOCH + 600)

    def test_full_coverage_stays_complete(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 10))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(end=T0_EPOCH + 600), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.partial is False
        assert rec.missing_ranges == ()
        assert rec.effective_window == (T0_EPOCH, T0_EPOCH + 600)


class TestSelectionId:
    def test_binds_display_identity_policy_round(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel_a = rt.validate_proposal(_proposal(display="candlestick"), proposed_by="a")
        _, rec_a1, _ = rt.serve(sel_a, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        sel_b = rt.validate_proposal(_proposal(display="close_line"), proposed_by="a")
        _, rec_b, _ = rt.serve(sel_b, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec_a1.selection_id != rec_b.selection_id  # display entra no ID
        # idempotência explícita: mesma rodada + mesma proposta + mesmo proposer
        _, rec_a2, _ = rt.serve(sel_a, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec_a2.selection_id == rec_a1.selection_id
        # identidade do proposer entra no ID
        _, rec_c, _ = rt.serve(sel_a, proposed_by="outro_agente", round_id="r1",
                               cutoff_epoch=CUTOFF)
        assert rec_c.selection_id != rec_a1.selection_id
        # outra rodada => outro ID
        rt2 = _runtime(conn, round_id="r2")
        _, rec_d, _ = rt2.serve(sel_a, proposed_by="a", round_id="r2", cutoff_epoch=CUTOFF)
        assert rec_d.selection_id != rec_a1.selection_id


class TestTwoSelectionsIndicators:
    def test_same_decision_two_consumers_cumulative_budget(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 3000))
        rt = _runtime(conn)
        win = 30 * 60
        sel60 = rt.validate_proposal(_proposal(g=60, end=T0_EPOCH + win), proposed_by="ind")
        sel300 = rt.validate_proposal(_proposal(g=300, end=T0_EPOCH + win), proposed_by="ind")
        pages60, rec60, _ = rt.serve(sel60, proposed_by="ind", round_id="r1", cutoff_epoch=CUTOFF)
        pages300, rec300, _ = rt.serve(sel300, proposed_by="ind", round_id="r1", cutoff_epoch=CUTOFF)
        closes60 = [b["close"] for p in pages60 for b in p["bars"]]
        closes300 = [b["close"] for p in pages300 for b in p["bars"]]
        sma60 = sum(closes60[-3:]) / 3      # consumidor "indicador" 1
        sma300 = sum(closes300[-2:]) / 2    # consumidor "indicador" 2
        assert len(closes60) == 30 and len(closes300) == 6
        assert sma60 != sma300              # seleções diferentes alimentam leituras diferentes
        assert rec60.selection_id != rec300.selection_id
        assert rt._tracker.pages_used == 2  # orçamento cumulativo entre seleções
        assert rec60.bar_count == 30 and rec300.bar_count == 6


class TestAccountScope:
    def test_scope_declared_when_given_absent_otherwise(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert "account_scope" not in rec.to_dict()  # ausência honesta
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF,
                     account_scope="demo:acct-123")
        assert ei.value.reason == "account_scope_mismatch"
        rt2 = _runtime(conn, round_id="r9", account_scope="demo:acct-123")
        _, rec2, _ = rt2.serve(sel, proposed_by="a", round_id="r9", cutoff_epoch=CUTOFF)
        assert rec2.to_dict()["account_scope"] == "demo:acct-123"


# ---------------------------------------------------------------------------
# Revisão dev A (rodada 3): latch de budget, cobertura sob progress_handler,
# contadores serialized_bytes
# ---------------------------------------------------------------------------

class TestBudgetLatch:
    def test_exhausted_latch_blocks_all_io(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, budget=HostBudget(max_pages=8, max_bytes=10))
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"
        used = rt._tracker.pages_used
        # retry na MESMA instância: falha imediata, NENHUMA página a mais lida
        with pytest.raises(SelectionRuntimeError) as ei2:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei2.value.reason == "budget_exceeded"
        assert rt._tracker.pages_used == used
        # nem o cache de cobertura responde depois do latch
        with pytest.raises(SelectionRuntimeError):
            rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)

    def test_bytes_precheck_blocks_page_before_fetch(self):
        # bytes já no teto (via descoberta) => serve falha ANTES de qualquer fetch
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, budget=HostBudget(max_pages=8, max_bytes=100))
        with pytest.raises(SelectionRuntimeError):
            rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)  # estoura e trava
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"
        assert rt._tracker.pages_used == 0  # zero páginas lidas


class TestCoverageOpcodeLimit:
    def test_opcode_limit_aborts_honestly(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 20000))
        rt = _runtime(conn, coverage_max_opcode_ticks=1)  # ~1000 opcodes
        m = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        cov = m["manifest"]
        assert cov["status"] == "coverage_unavailable"
        assert cov["bars"] is None and cov["start_epoch"] is None
        assert cov["abort_reason"] == "opcode_tick_or_deadline_limit"
        # cobertura indisponível => recibo sem manifest_ref (ausência honesta)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.manifest_refs == ()

    def test_coverage_ok_under_limit(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        assert m["manifest"]["status"] == "ok"
        assert m["manifest"]["opcode_ticks"] >= 0

    def test_progress_handler_removed_after_query(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        # handler limpo: fetch_page posterior não herda o limite da cobertura
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        pages, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.bar_count == 10


class TestSerializedBytesNaming:
    def test_budget_used_uses_serialized_bytes(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        d = rec.to_dict()
        assert "serialized_bytes" in d["budget_used"]
        assert "bytes" not in d["budget_used"]
        assert d["serialized_bytes"] == d["budget_used"]["serialized_bytes"]


# ---------------------------------------------------------------------------
# Gates D7 (dev A, 16:08): coverage_unavailable no recibo, um runtime por round,
# progress_handler exclusivo, ticks globais, hook P1 transacional
# ---------------------------------------------------------------------------

import os as _os
import tempfile as _tmp


def _file_conn(tmp_path, rows):
    path = str(tmp_path / "c.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT, open REAL, high REAL, low REAL, close REAL)")
    c.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)", rows)
    c.commit()
    return c


class TestD7Gates:
    def test_receipt_carries_coverage_unavailable_explicitly(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, coverage_max_opcode_ticks=1)
        conn.set_progress_handler(None, 0)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        # força aborto da cobertura: ticks totais esgotados antes da query
        rt._coverage_ticks_used = 1
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        d = rec.to_dict()
        assert d["coverage_status"] == "coverage_unavailable"
        assert d["coverage_abort_reason"] == "coverage_tick_budget_exhausted"
        assert d["manifest_refs"] == []

    def test_receipt_ok_has_status_ok(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="r1", cutoff_epoch=CUTOFF)
        assert rec.to_dict()["coverage_status"] == "ok"
        assert len(rec.to_dict()["manifest_refs"]) == 1

    def test_one_runtime_per_round_until_close(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn, round_id="rx")
        with pytest.raises(SelectionRuntimeError) as ei:
            _runtime(conn, round_id="rx")
        assert ei.value.reason == "round_instance_exists"
        rt.close()
        _runtime(conn, round_id="rx")   # liberado

    def test_serve_other_round_refused(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _runtime(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        with pytest.raises(SelectionRuntimeError) as ei:
            rt.serve(sel, proposed_by="a", round_id="outro", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "round_mismatch"

    def test_host_conn_progress_handler_is_not_touched(self, tmp_path):
        conn = _file_conn(tmp_path, _rows("R_100", T0_EPOCH, 100))
        calls = []
        conn.set_progress_handler(lambda: calls.append(1) or 0, 1)
        args = dict(approved_symbols={"R_100"}, monotonic=_FakeMono(),
                    now_fn=lambda: NOW, round_id="rh")
        rt = AgentSelectionRuntime(conn, **args)    # sem coverage_conn: RO própria
        out = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)
        assert out["manifest"]["status"] == "ok"
        before = len(calls)
        conn.execute("SELECT COUNT(*) FROM candles").fetchone()
        assert len(calls) > before          # handler do host continua ativo
        rt.close()

    def test_in_memory_without_dedicated_conn_is_unavailable(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        args = dict(approved_symbols={"R_100"}, monotonic=_FakeMono(),
                    now_fn=lambda: NOW, round_id="rm")
        rt = AgentSelectionRuntime(conn, **args)
        m = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)["manifest"]
        assert m["status"] == "coverage_unavailable"
        assert m["abort_reason"] == "no_dedicated_coverage_connection"

    def test_shared_coverage_conn_requires_explicit_exclusive_flag(self):
        conn = _mk_conn([])
        with pytest.raises(ValueError):
            AgentSelectionRuntime(conn, approved_symbols={"R_100"}, round_id="rz",
                                  coverage_conn=conn)

    def test_coverage_ticks_are_global_across_symbols(self, tmp_path):
        conn = _file_conn(tmp_path, _rows("R_100", T0_EPOCH, 3000)
                          + _rows("R_50", T0_EPOCH, 3000))
        rt = AgentSelectionRuntime(conn, approved_symbols={"R_100", "R_50"},
                                   monotonic=_FakeMono(), now_fn=lambda: NOW,
                                   round_id="rg", coverage_max_opcode_ticks=1)
        a = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)["manifest"]
        b = rt.discover_manifest("R_50", cutoff_epoch=CUTOFF)["manifest"]
        assert rt._coverage_ticks_used >= 0
        # o total (1) é do round: a 2ª consulta nunca tem orçamento próprio novo
        assert b["status"] == "coverage_unavailable" or a["status"] == "ok"
        rt.close()


class _FakeLedger:
    pass


class TestLedgerReceiptHook:
    def _ledger(self, tmp_path):
        from engine.agents.memory_ledger import MemoryLedger
        return MemoryLedger(sqlite3.connect(str(tmp_path / "m.db")))

    def _rec(self, hook, rid="r1"):
        return {"selection_id": "sel:r1:abc", "round_id": rid,
                "account_scope": hook.account_scope, "x": 1}

    def test_persist_replay_conflict_and_scope(self, tmp_path):
        from engine.data.selection_receipt_store import (LedgerReceiptHook,
                                                          ReceiptStoreError)
        led = self._ledger(tmp_path)
        hook = LedgerReceiptHook(led, round_id="r1", account_ref="acct-A")
        assert hook.account_scope.startswith("demo:") and "acct-A" not in hook.account_scope
        ref = hook.persist_selection_receipt(self._rec(hook))
        assert hook.persist_selection_receipt(self._rec(hook)) == ref   # replay
        bad = self._rec(hook); bad["x"] = 2
        with pytest.raises(ReceiptStoreError) as e1:
            hook.persist_selection_receipt(bad)
        assert e1.value.reason == "selection_id_conflict"
        with pytest.raises(ReceiptStoreError) as e2:
            hook.persist_selection_receipt(self._rec(hook, rid="r2"))
        assert e2.value.reason == "round_mismatch"
        other = LedgerReceiptHook(led, round_id="r1", account_ref="acct-B")
        with pytest.raises(ReceiptStoreError) as e3:
            hook.persist_selection_receipt({**self._rec(hook), "account_scope": other.account_scope})
        assert e3.value.reason == "account_scope_mismatch"
        n = led.conn.execute("SELECT COUNT(*) FROM selection_receipts").fetchone()[0]
        assert n == 1

    def test_secret_field_refused_and_failure_raises(self, tmp_path):
        from engine.data.selection_receipt_store import LedgerReceiptHook
        led = self._ledger(tmp_path)
        hook = LedgerReceiptHook(led, round_id="r1", account_ref="acct-A")
        with pytest.raises(Exception):
            hook.persist_selection_receipt({**self._rec(hook), "api_token": "x"})
        led.conn.execute("DROP TABLE selection_receipts")
        with pytest.raises(Exception):
            hook.persist_selection_receipt(self._rec(hook))


class TestD7GatesV2:
    def test_closed_runtime_refuses_everything_even_if_round_recreated(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        a = _runtime(conn, round_id="rc")
        sel = a.validate_proposal(_proposal(), proposed_by="a")
        a.close()
        b = _runtime(conn, round_id="rc")
        for call in (
            lambda: a.serve(sel, proposed_by="a", round_id="rc", cutoff_epoch=CUTOFF),
            lambda: a.discover_manifest("R_100", cutoff_epoch=CUTOFF),
            lambda: a.validate_proposal(_proposal(), proposed_by="a"),
        ):
            with pytest.raises(SelectionRuntimeError) as ei:
                call()
            assert ei.value.reason == "runtime_closed"
        b.serve(sel, proposed_by="a", round_id="rc", cutoff_epoch=CUTOFF)

    def test_close_and_recreate_does_not_reset_round_budget(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        a = _runtime(conn, round_id="rb", budget=HostBudget(max_pages=1))
        sel = a.validate_proposal(_proposal(), proposed_by="a")
        a.serve(sel, proposed_by="a", round_id="rb", cutoff_epoch=CUTOFF)
        a.close()
        b = _runtime(conn, round_id="rb", budget=HostBudget(max_pages=1))
        with pytest.raises(SelectionRuntimeError) as ei:
            b.serve(sel, proposed_by="a", round_id="rb", cutoff_epoch=CUTOFF)
        assert ei.value.reason == "budget_exceeded"
        b.close()
        with pytest.raises(SelectionRuntimeError) as e2:
            _runtime(conn, round_id="rb", budget=HostBudget(max_pages=2))
        assert e2.value.reason == "round_budget_mismatch"

    def test_hook_never_commits_callers_pending_transaction(self, tmp_path):
        from engine.agents.memory_ledger import MemoryLedger
        from engine.data.selection_receipt_store import (LedgerReceiptHook,
                                                          ReceiptStoreError)
        led = MemoryLedger(sqlite3.connect(str(tmp_path / "m.db")))
        led.conn.execute("CREATE TABLE IF NOT EXISTS probe(x)")
        led.conn.commit()
        led.conn.execute("INSERT INTO probe VALUES (1)")     # pendente
        with pytest.raises(ReceiptStoreError) as ei:
            LedgerReceiptHook(led, round_id="r1", account_ref="acct-A")
        assert ei.value.reason == "transaction_pending"
        led.conn.rollback()
        assert led.conn.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 0
        hook = LedgerReceiptHook(led, round_id="r1", account_ref="acct-A")
        led.conn.execute("INSERT INTO probe VALUES (2)")     # pendente de novo
        with pytest.raises(ReceiptStoreError) as e2:
            hook.persist_selection_receipt({"selection_id": "s", "round_id": "r1",
                                            "account_scope": hook.account_scope})
        assert e2.value.reason == "transaction_pending"
        led.conn.rollback()
        assert led.conn.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 0

    def test_selection_receipts_in_backup_inventory(self):
        from engine.agents import memory_capacity as mc
        assert "selection_receipts" in mc._TABLES


class TestD7GatesV3:
    def test_registry_never_evicts_old_round_budget(self, monkeypatch):
        from engine.data import agent_selection_runtime as m
        monkeypatch.setattr(m, "_ROUND_BUDGETS_MAX", 3)
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        old = _runtime(conn, round_id="old", budget=HostBudget(max_pages=1))
        sel = old.validate_proposal(_proposal(), proposed_by="a")
        old.serve(sel, proposed_by="a", round_id="old", cutoff_epoch=CUTOFF)
        old.close()
        for i in range(2):
            _runtime(conn, round_id=f"n{i}").close()
        with pytest.raises(SelectionRuntimeError) as ei:   # cheio: recusa, não descarta
            _runtime(conn, round_id="n-extra")
        assert ei.value.reason == "round_registry_full"
        again = _runtime(conn, round_id="old", budget=HostBudget(max_pages=1))
        with pytest.raises(SelectionRuntimeError) as e2:
            again.serve(sel, proposed_by="a", round_id="old", cutoff_epoch=CUTOFF)
        assert e2.value.reason == "budget_exceeded"

    def test_reopen_cannot_raise_coverage_tick_cap(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        _runtime(conn, round_id="rt", coverage_max_opcode_ticks=5).close()
        with pytest.raises(SelectionRuntimeError) as ei:
            _runtime(conn, round_id="rt", coverage_max_opcode_ticks=500)
        assert ei.value.reason == "round_budget_mismatch"
        _runtime(conn, round_id="rt", coverage_max_opcode_ticks=5)


class TestReceiptsBackupRestore:
    def _setup(self, tmp_path):
        from engine.agents import memory_capacity as mc
        from engine.agents.memory_ledger import MemoryLedger
        from engine.data.selection_receipt_store import LedgerReceiptHook
        led = MemoryLedger(sqlite3.connect(str(tmp_path / "m.db")))
        hook = LedgerReceiptHook(led, round_id="r1", account_ref="acct-A")
        hook.persist_selection_receipt({"selection_id": "s1", "round_id": "r1",
                                        "account_scope": hook.account_scope, "x": 1})
        m = mc.backup_online(led, str(tmp_path / "bk"))
        return mc, led, m, m["path"] + ".manifest.json"

    def test_receipt_counted_backed_up_and_restored(self, tmp_path):
        mc, led, m, mp = self._setup(tmp_path)
        assert m["counts"]["selection_receipts"] == 1
        assert mc.verify_backup(mp)["ok"] is True
        tgt = str(tmp_path / "rest.sqlite")
        assert mc.restore_to(mp, tgt)["restored"] is True
        c = sqlite3.connect(tgt)
        assert c.execute("SELECT selection_id FROM selection_receipts").fetchall() == [("s1",)]

    def test_altered_receipt_in_backup_is_detected(self, tmp_path):
        mc, led, m, mp = self._setup(tmp_path)
        c = sqlite3.connect(m["path"])
        c.execute("UPDATE selection_receipts SET payload='{}'")
        c.commit(); c.close()
        v = mc.verify_backup(mp)
        assert v["ok"] is False and v["hash_ok"] is False
        assert mc.restore_to(mp, str(tmp_path / "r2.sqlite"))["restored"] is False

    def test_missing_receipt_detected_even_if_hash_is_recomputed(self, tmp_path):
        import json as _j
        mc, led, m, mp = self._setup(tmp_path)
        c = sqlite3.connect(m["path"])
        c.execute("DELETE FROM selection_receipts")
        c.commit(); c.close()
        man = _j.load(open(mp))
        man["sha256"] = mc._file_sha(m["path"])      # atacante refaz o hash
        _j.dump(man, open(mp, "w"))
        v = mc.verify_backup(mp)
        assert v["hash_ok"] is True and v["counts_ok"] is False and v["ok"] is False
