# -*- coding: utf-8 -*-
"""Testes adversariais dos indicadores sobre seleções (frente D, v2).

Referências RSI/ATR computadas por implementação independente inline (sem
chamar o módulo). Mistura/continuidade não provada = erro, nunca concatenação.
"""

import math

import pytest

from engine.data.selection_indicators import (
    IndicatorError,
    atr,
    compute_over_pages,
    ema,
    rsi,
    sma,
)
from engine.data.agent_selection_runtime import AgentSelectionRuntime
from tests.test_agent_selection_runtime import (
    CUTOFF,
    NOW,
    T0_EPOCH,
    _FakeMono,
    _mk_conn,
    _proposal,
    _rows,
)


@pytest.fixture(autouse=True)
def _clean_rounds():
    from engine.data import agent_selection_runtime as m
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()
    yield
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()


def _rt(conn, **kw):
    args = dict(approved_symbols={"R_100"}, monotonic=_FakeMono(), now_fn=lambda: NOW,
                round_id="ri1", coverage_conn=conn, coverage_conn_exclusive=True)
    args.update(kw)
    return AgentSelectionRuntime(conn, **args)


def _bars(epoch0, n, *, step=60, base=100.0, symbol="R_100", g=60, derived=False):
    out = []
    for i in range(n):
        b = {"epoch": epoch0 + i * step, "open": base + i, "high": base + i + 1.0,
             "low": base + i - 1.0, "close": base + i + 0.5,
             "granularity_s": g}
        if derived:
            b["derived"] = True
        out.append(b)
    return out


def _pages(bars, *, symbol="R_100", g=60, chunk=None):
    if chunk is None:
        return [{"symbol": symbol, "granularity_s": g, "bars": bars}]
    return [{"symbol": symbol, "granularity_s": g, "bars": bars[i:i + chunk]}
            for i in range(0, len(bars), chunk)]


def _rsi_reference(closes, n=14):
    """Implementação independente (loop direto de Wilder) para conferência."""
    gains, losses = [], []
    for a, b in zip(closes, closes[1:]):
        d = b - a
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    for g, l in zip(gains[n:], losses[n:]):
        ag = (ag * (n - 1) + g) / n
        al = (al * (n - 1) + l) / n
    if al == 0.0:
        return 100.0 if ag > 0.0 else 50.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def _atr_reference(bars, n=14):
    trs = []
    pc = None
    for b in bars:
        h, l, c = b["high"], b["low"], b["close"]
        tr = h - l if pc is None else max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
        pc = c
    trs = trs[1:]
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


class TestKnownValues:
    def test_sma_ema(self):
        assert sma([1.0, 2.0, 3.0, 4.0], 2) == 3.5
        assert ema([1.0, 2.0, 3.0], 3) == 2.0
        assert ema([1.0, 2.0, 3.0, 4.0], 3) == pytest.approx(3.0)

    def test_rsi_mixed_vector_matches_reference(self):
        # vetor misto (altas, baixas, empates) contra referência independente
        closes = [100.0, 101.2, 100.8, 102.5, 102.1, 103.7, 102.9, 104.4,
                  103.8, 105.0, 104.2, 103.3, 104.9, 106.1, 105.5, 107.0,
                  106.2, 107.8, 108.4, 107.6, 109.0]
        v = rsi(closes, 14)
        assert v == pytest.approx(_rsi_reference(closes, 14), rel=1e-12)
        assert 50.0 < v < 100.0  # viés de alta, não saturado

    def test_atr_mixed_vector_matches_reference(self):
        base = _bars(T0_EPOCH, 20)
        # perturba altos/baixos para TRs variados (gaps, ranges maiores)
        for i, b in enumerate(base):
            if i % 3 == 0:
                b["high"] += 0.7
            if i % 4 == 0:
                b["low"] -= 0.4
        v = atr(base, 14)
        assert v == pytest.approx(_atr_reference(base, 14), rel=1e-12)

    def test_rsi_extremes(self):
        assert rsi([float(i) for i in range(1, 20)], 14) == 100.0
        assert rsi([float(100 - i) for i in range(19)], 14) == 0.0


class TestHonestAbsenceAndInvalidInput:
    def test_insufficient_data_none(self):
        assert sma([1.0, 2.0], 3) is None
        assert ema([1.0], 2) is None
        assert rsi([1.0, 2.0], 14) is None
        assert atr(_bars(T0_EPOCH, 5), 14) is None

    def test_nan_inf_rejected(self):
        b = _bars(T0_EPOCH, 20)
        b[7]["close"] = float("nan")
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "invalid_numeric"
        b2 = _bars(T0_EPOCH, 20)
        b2[3]["high"] = float("inf")
        with pytest.raises(IndicatorError):
            compute_over_pages(_pages(b2), "atr", 14)

    def test_bad_n_and_unknown_indicator(self):
        for bad in (0, -1, True, 2.5):
            with pytest.raises(IndicatorError):
                sma([1.0, 2.0, 3.0], bad)
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(_bars(T0_EPOCH, 5)), "bollinger", 20)
        assert ei.value.reason == "unknown_indicator"

    def test_empty_pages_missing_input(self):
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages([], "sma", 3)
        assert ei.value.reason == "missing_input"


class TestNoMixing:
    def test_mixed_symbols_rejected(self):
        p1 = _pages(_bars(T0_EPOCH, 10), symbol="R_100")
        p2 = _pages(_bars(T0_EPOCH + 600, 10), symbol="R_50")
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(p1 + p2, "sma", 3)
        assert ei.value.reason == "mixed_symbols"

    def test_mixed_granularity_rejected(self):
        p1 = _pages(_bars(T0_EPOCH, 10), g=60)
        p2 = _pages(_bars(T0_EPOCH + 600, 2, step=300, g=300), g=300)
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(p1 + p2, "sma", 3)
        assert ei.value.reason == "mixed_granularity"

    def test_duplicate_epochs_rejected(self):
        b = _bars(T0_EPOCH, 10)
        b.append(dict(b[5]))  # duplicata
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "duplicate_epochs"

    def test_gap_rejected_not_bridged(self):
        b = _bars(T0_EPOCH, 10) + _bars(T0_EPOCH + 30 * 60, 10)  # gap de 20 min
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "non_contiguous_history"

    def test_cross_page_gap_rejected(self):
        pages = _pages(_bars(T0_EPOCH, 6) + _bars(T0_EPOCH + 600, 6), chunk=6)
        # página 1 termina em T0+5min, página 2 começa em T0+10min: gap
        pages[1]["bars"] = _bars(T0_EPOCH + 10 * 60, 6)
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(pages, "sma", 3)
        assert ei.value.reason == "non_contiguous_history"


class TestHeikinAshiContinuity:
    def test_multipage_ha_never_concatenated(self):
        pages = _pages(_bars(T0_EPOCH, 20, derived=True), chunk=10)
        out = compute_over_pages(pages, "ema", 3)
        assert out["continuity"] == "page_local_only"
        assert out["value"] is None            # NUNCA valor de série fingida
        assert len(out["values_per_page"]) == 2
        assert all(pp["value"] is not None for pp in out["values_per_page"])
        assert out["bars_used"] == 0
        assert out["bars_available"] == 20
        assert out["derived_heikin_ashi"] is True

    def test_single_page_ha_computes_flagged(self):
        out = compute_over_pages(_pages(_bars(T0_EPOCH, 20, derived=True)), "rsi", 14)
        assert out["value"] == 100.0  # série sintética monotônica
        assert out["derived_heikin_ashi"] is True
        # QUALQUER HA é page-local, inclusive página única (pedido do dev A)
        assert out["continuity"] == "page_local_only"
        assert len(out["values_per_page"]) == 1

    def test_mixed_candle_types_rejected(self):
        # raw + HA na MESMA página: recusado, nunca misturado
        b = _bars(T0_EPOCH, 10)
        b[5] = dict(b[5], derived=True)
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "mixed_candle_types"
        # raw e HA em páginas DIFERENTES também não se misturam
        p1 = _pages(_bars(T0_EPOCH, 10))
        p2 = _pages(_bars(T0_EPOCH + 600, 10, derived=True))
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(p1 + p2, "sma", 3)
        assert ei.value.reason == "mixed_candle_types"
        # candle_type/algorithm declarados entram na homogeneidade
        b2 = _bars(T0_EPOCH, 10)
        b2[3] = dict(b2[3], candle_type="heikin_ashi", algorithm="ha-v1")
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b2), "sma", 3)
        assert ei.value.reason == "mixed_candle_types"

    def test_impossible_ohlc_rejected(self):
        for bad in ({"high": 99.0},            # high < max(open, close)
                    {"low": 200.0},            # low > min(open, close)
                    {"high": 90.0, "low": 95.0}):  # high < low
            b = _bars(T0_EPOCH, 5)
            b[2] = dict(b[2], **bad)
            with pytest.raises(IndicatorError) as ei:
                compute_over_pages(_pages(b), "sma", 3)
            assert ei.value.reason == "impossible_ohlc"

    def test_canonical_types_no_coercion(self):
        for bad in ({"epoch": T0_EPOCH + 0.5}, {"epoch": True},
                    {"close": "101.5"}, {"granularity_s": 60.0},
                    {"granularity_s": True}):
            b = _bars(T0_EPOCH, 5)
            b[1] = dict(b[1], **bad)
            with pytest.raises(IndicatorError) as ei:
                compute_over_pages(_pages(b), "sma", 3)
            assert ei.value.reason == "invalid_type"
        b = _bars(T0_EPOCH, 5)
        b[0]["granularity_s"] = 0
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "invalid_granularity"

    def test_declared_page_granularity_must_match(self):
        page = {"symbol": "R_100", "granularity_s": 300, "bars": _bars(T0_EPOCH, 5)}
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages([page], "sma", 3)
        assert ei.value.reason == "granularity_mismatch"
        # declarada correta passa
        ok = {"symbol": "R_100", "granularity_s": 60, "bars": _bars(T0_EPOCH, 5)}
        assert compute_over_pages([ok], "sma", 3)["granularity_s"] == 60

    def test_v4_boundary_exact_candle_identity(self):
        # derived contradizendo candle_type: conflito, nunca prioridade
        for bad in ({"derived": True, "candle_type": "raw"},
                    {"derived": False, "candle_type": "heikin_ashi"}):
            b = _bars(T0_EPOCH, 5)
            b[1] = dict(b[1], **bad)
            with pytest.raises(IndicatorError) as ei:
                compute_over_pages(_pages(b), "sma", 3)
            assert ei.value.reason == "conflicting_candle_declaration"
        # candle_type fora do enum fechado: desconhecido, não inferido
        b = _bars(T0_EPOCH, 5)
        b[1] = dict(b[1], candle_type="renko")
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "unknown_candle_type"
        # algoritmo não suportado para o tipo
        b = _bars(T0_EPOCH, 5)
        b[1] = dict(b[1], algorithm="ha-v9")
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages(_pages(b), "sma", 3)
        assert ei.value.reason == "unsupported_algorithm"
        # declarações coerentes passam: raw+standard_ohlc, ha+ha-v1, derived+ha
        for ok in ({"candle_type": "raw", "algorithm": "standard_ohlc"},
                   {"candle_type": "heikin_ashi", "algorithm": "ha-v1"},
                   {"derived": True, "candle_type": "heikin_ashi"}):
            b = _bars(T0_EPOCH, 5, derived="heikin_ashi" in str(ok))
            for x in b:
                x.update(ok)
            out = compute_over_pages(_pages(b), "sma", 3)
            assert out["candle_type"] == ok["candle_type"]

    def test_v4_page_symbol_required(self):
        page = {"granularity_s": 60, "bars": _bars(T0_EPOCH, 5)}  # sem symbol
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages([page], "sma", 3)
        assert ei.value.reason == "missing_symbol"
        page2 = {"symbol": "", "granularity_s": 60, "bars": _bars(T0_EPOCH, 5)}
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages([page2], "sma", 3)
        assert ei.value.reason == "missing_symbol"

    def test_out_of_order_pages_sorted_not_mixed(self):
        # páginas fora de ordem são ORDENADAS pelo 1º epoch; o resultado é
        # idêntico ao ordenado (ordenar != misturar)
        p = _pages(_bars(T0_EPOCH, 6) + _bars(T0_EPOCH + 360, 6), chunk=6)
        ordered = compute_over_pages(p, "sma", 3)
        shuffled = compute_over_pages([p[1], p[0]], "sma", 3)
        assert ordered["value"] == shuffled["value"]
        # sobreposição entre páginas continua duplicate_epochs
        p2 = _pages(_bars(T0_EPOCH, 6) + _bars(T0_EPOCH + 300, 6), chunk=6)
        with pytest.raises(IndicatorError) as ei:
            compute_over_pages([p2[1], p2[0]], "sma", 3)
        assert ei.value.reason == "duplicate_epochs"


class TestBarsUsedHonesty:
    def test_sma_uses_only_last_n(self):
        out = compute_over_pages(_pages(_bars(T0_EPOCH, 30)), "sma", 3)
        assert out["bars_used"] == 3
        assert out["bars_available"] == 30

    def test_ema_uses_all_after_seed(self):
        out = compute_over_pages(_pages(_bars(T0_EPOCH, 30)), "ema", 10)
        assert out["bars_used"] == 30

    def test_insufficient_uses_zero(self):
        out = compute_over_pages(_pages(_bars(T0_EPOCH, 3)), "rsi", 14)
        assert out["value"] is None
        assert out["bars_used"] == 0
        assert out["bars_available"] == 3


class TestTwoAgentsOneDecision:
    def test_two_agents_distinct_selections_compared(self):
        # gate do dev A: DOIS agentes (proposed_by distintos), seleções
        # diferentes na MESMA decisão/round, indicadores comparados num artefato
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 3000))
        rt = _rt(conn)
        win = 30 * 60
        sel_a = rt.validate_proposal(_proposal(g=60, end=T0_EPOCH + win),
                                     proposed_by="agente_a@prompt-v3")
        sel_b = rt.validate_proposal(_proposal(g=300, end=T0_EPOCH + win),
                                     proposed_by="agente_b@prompt-v2")
        pages_a, rec_a, _ = rt.serve(sel_a, proposed_by="agente_a@prompt-v3",
                                     round_id="ri1", cutoff_epoch=CUTOFF)
        pages_b, rec_b, _ = rt.serve(sel_b, proposed_by="agente_b@prompt-v2",
                                     round_id="ri1", cutoff_epoch=CUTOFF)
        ind_a = compute_over_pages(pages_a, "sma", 3)
        ind_b = compute_over_pages(pages_b, "sma", 3)
        assert ind_a["value"] is not None and ind_b["value"] is not None
        assert ind_a["granularity_s"] == 60 and ind_b["granularity_s"] == 300
        # artefato de comparação: qual seleção vê preço médio mais alto no fim
        comparison = {
            "round_id": "ri1",
            "agents": ["agente_a@prompt-v3", "agente_b@prompt-v2"],
            "selection_ids": [rec_a.selection_id, rec_b.selection_id],
            "sma3": {"60s": ind_a["value"], "300s": ind_b["value"]},
            "higher_sma": "60s" if ind_a["value"] > ind_b["value"] else "300s",
        }
        assert comparison["higher_sma"] in ("60s", "300s")
        assert rec_a.selection_id != rec_b.selection_id
        assert rt._tracker.pages_used == 2  # orçamento cumulativo entre agentes
        rt.close()
