# -*- coding: utf-8 -*-
"""Testes do artefato de decisão/comparação (frente D, v4).

Proveniência auditável (dev A, rodadas v1-v3): páginas verificadas contra
o recibo (hash/janela/cutoff) no cálculo, digest do resultado, digest do
recibo canônico completo, host esperado, allowlist de fontes externas e
linhagem. Envelope = metadado transportável, NÃO assinatura (rotulado).
"""

import json

import pytest

from engine.data.analysis_receipt import content_hash
from engine.data.selection_decision_artifact import (
    DecisionArtifactError,
    build_decision_artifact,
    compute_for_selection,
)
from engine.data.selection_indicators import (
    INDICATOR_VERSION,
    compute_over_pages,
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


def _bars(epoch0, n, step=60, base=100.0, g=60, derived=False):
    out = []
    for i in range(n):
        b = {"epoch": epoch0 + i * step, "open": base + i,
             "high": base + i + 1.0, "low": base + i - 1.0,
             "close": base + i + 0.5, "granularity_s": g}
        if derived:
            b["derived"] = True
        out.append(b)
    return out


def _mk_pages(bars, g=60, symbol="R_100", chunk=None):
    if chunk is None:
        return [{"symbol": symbol, "granularity_s": g, "bars": bars}]
    return [{"symbol": symbol, "granularity_s": g, "bars": bars[i:i + chunk]}
            for i in range(0, len(bars), chunk)]


def _receipt(sid, who, round_id="r1", account="demo:DONO", symbol="R_100",
             g=60, cutoff=None, candle_type=None, pages=None,
             code_version="test-host/1.0", lineage=("test_collector",)):
    rec = {"selection_id": sid, "round_id": round_id, "proposed_by": who,
           "account_scope": account, "symbol": symbol,
           "analysis_timeframe_s": g, "candle_type": candle_type,
           "code_version": code_version}
    if pages:
        refs = []
        for i, p in enumerate(pages):
            bars = p["bars"]
            refs.append({
                "page_id": "page:%s:%d" % (symbol, i),
                "start_epoch": bars[0]["epoch"],
                "end_epoch": bars[-1]["epoch"] + g,
                "bar_count": len(bars),
                "content_hash": content_hash(p),
            })
        rec["page_refs"] = refs
        rec["effective_window"] = (refs[0]["start_epoch"], refs[-1]["end_epoch"])
        rec["final_content"] = content_hash([r["content_hash"] for r in refs])
        rec["cutoff_epoch"] = cutoff if cutoff is not None else refs[-1]["end_epoch"]
    else:
        rec["cutoff_epoch"] = cutoff if cutoff is not None else CUTOFF
    if lineage is not None:
        rec["collector_lineage"] = lineage
    return rec


def _entry(who, sid, indicators=None, **rk):
    rec = _receipt(sid, who, **rk)
    return {"proposed_by": who, "round_id": rec["round_id"],
            "selection": rec, "indicators": indicators or []}


def _ind(rec, pages, name="sma", n=3):
    return compute_for_selection(rec, pages, name, n)


class TestHappyPath:
    def test_two_agents_real_runtime_end_to_end(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 3000))
        rt = _rt(conn, account_scope="demo:DONO")
        win = 30 * 60
        sel_a = rt.validate_proposal(_proposal(g=60, end=T0_EPOCH + win),
                                     proposed_by="agente_a@v3")
        sel_b = rt.validate_proposal(_proposal(g=300, end=T0_EPOCH + win),
                                     proposed_by="agente_b@v2")
        pages_a, rec_a, _ = rt.serve(sel_a, proposed_by="agente_a@v3",
                                     round_id="ri1", cutoff_epoch=CUTOFF)
        pages_b, rec_b, _ = rt.serve(sel_b, proposed_by="agente_b@v2",
                                     round_id="ri1", cutoff_epoch=CUTOFF)
        # recibo real do B não traz collector_lineage ainda (campo a adicionar
        # pelo B): o host o envolve declarando a linhagem do collector
        rec_a = dict(rec_a.to_dict(), collector_lineage=["deriv_ws_demo"])
        rec_b = dict(rec_b.to_dict(), collector_lineage=["deriv_ws_demo"])
        ia = compute_for_selection(rec_a, pages_a, "sma", 3)
        ib = compute_for_selection(rec_b, pages_b, "sma", 3)
        art = build_decision_artifact("ri1", [
            {"proposed_by": "agente_a@v3", "selection": rec_a,
             "indicators": [ia], "pages_served": len(pages_a)},
            {"proposed_by": "agente_b@v2", "selection": rec_b,
             "indicators": [ib], "pages_served": len(pages_b)},
        ], expected_host=ia["envelope"]["host_id"])
        assert art["schema_version"] == "decision_artifact_v5"
        assert art["decision"] is None
        cmp_ = art["comparisons"]["sma:3"]
        assert cmp_["all_present"] is True
        assert cmp_["same_granularity"] is False
        org = art["agents"][0]["indicators"]["sma:3"]["origin"]
        assert org["kind"] == "host_computed"
        assert org["cryptographic_signature"] is None  # rótulo honesto
        assert set(org["verified"]) == {"envelope_fields", "receipt_digest",
                                        "result_digest", "pages_vs_receipt"}
        json.dumps(art)
        rt.close()

    def test_determinism_and_n_keying(self):
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        i3 = _ind(rec, pages, "sma", 3)
        i5 = _ind(rec, pages, "sma", 5)
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [i3, i5]}
        a1 = build_decision_artifact("r1", [e])
        e2 = dict(e, indicators=[i5, i3])
        a2 = build_decision_artifact("r1", [e2])
        assert set(a1["comparisons"]) == {"sma:3", "sma:5"}
        assert json.dumps(a1, sort_keys=True) == json.dumps(a2, sort_keys=True)

    def test_duplicate_key_is_conflict(self):
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        i3a = _ind(rec, pages)
        i3b = _ind(rec, pages)  # mesmo (nome,n) de novo: conflito
        e = {"proposed_by": "agente_x", "selection": rec,
             "indicators": [i3a, i3b]}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "duplicate_indicator"


class TestPagesVerifiedAgainstReceipt:
    def test_dev_a_repro_raw_bars_outside_window_rejected(self):
        # repro 1 do dev A: recibo cutoff 600 + barras raw 6000/6060/6120
        good_pages = _mk_pages(_bars(600 - 3 * 60, 3))
        rec = _receipt("sel-1", "agente_x", pages=good_pages)
        bad_pages = _mk_pages(_bars(6000, 3))
        with pytest.raises(DecisionArtifactError) as ei:
            compute_for_selection(rec, bad_pages, "sma", 3)
        assert ei.value.reason == "pages_receipt_mismatch"

    def test_pages_beyond_cutoff_rejected(self):
        # páginas são as do recibo (hash bate) mas a janela passa do cutoff
        pages = _mk_pages(_bars(T0_EPOCH, 20))
        rec = _receipt("sel-1", "agente_x", pages=pages,
                       cutoff=T0_EPOCH + 600)  # cutoff no meio da janela
        with pytest.raises(DecisionArtifactError) as ei:
            compute_for_selection(rec, pages, "sma", 3)
        assert ei.value.reason == "pages_receipt_mismatch"

    def test_wrong_page_count_and_order_rejected(self):
        pages = _mk_pages(_bars(T0_EPOCH, 20), chunk=10)
        rec = _receipt("sel-1", "agente_x", pages=pages)
        with pytest.raises(DecisionArtifactError):
            compute_for_selection(rec, pages[:1], "sma", 3)      # count
        with pytest.raises(DecisionArtifactError):
            compute_for_selection(rec, [pages[1], pages[0]], "sma", 3)  # ordem

    def test_receipt_without_page_refs_unverifiable(self):
        rec = _receipt("sel-1", "agente_x")  # sem pages -> sem page_refs
        with pytest.raises(DecisionArtifactError) as ei:
            compute_for_selection(rec, _mk_pages(_bars(T0_EPOCH, 5)), "sma", 3)
        assert ei.value.reason == "unverifiable_pages"


class TestDigestsAndHost:
    def test_dev_a_repro_result_tampering_rejected(self):
        # repro 2 do dev A: value alterado DEPOIS do compute_for_selection
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        item = _ind(rec, pages)
        item["result"] = dict(item["result"], value=999.0)  # adulterado
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [item]}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "result_tampered"

    def test_receipt_digest_covers_full_receipt(self):
        # repro 3 do dev A: digest só de metadados — agora mudar a JANELA do
        # recibo muda o digest e quebra o envelope
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        item = _ind(rec, pages)
        rec2 = dict(rec, effective_window=(rec["effective_window"][0],
                                           rec["effective_window"][1] + 60))
        e = {"proposed_by": "agente_x", "selection": rec2,
             "indicators": [item]}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "envelope_receipt_mismatch"

    def test_expected_host_enforced(self):
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        item = _ind(rec, pages)
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [item]}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e], expected_host="outro-host/9.9")
        assert ei.value.reason == "unexpected_host"

    def test_envelope_field_by_field(self):
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        good = _ind(rec, pages)
        for field, bad in (("selection_id", "OTHER"), ("round_id", "OTHER"),
                           ("cutoff_epoch", 999999),
                           ("account_scope", "demo:OUTRA"),
                           ("proposed_by", "agente_y"), ("symbol", "R_50"),
                           ("granularity_s", 300), ("receipt_digest", "0" * 64),
                           ("pages_digest", "0" * 64),
                           ("result_digest", "0" * 64)):
            forged = {"envelope": dict(good["envelope"], **{field: bad}),
                      "result": good["result"]}
            e = {"proposed_by": "agente_x", "selection": rec,
                 "indicators": [forged]}
            with pytest.raises(DecisionArtifactError) as ei:
                build_decision_artifact("r1", [e])
            assert ei.value.reason in ("envelope_receipt_mismatch",
                                       "pages_receipt_mismatch",
                                       "result_tampered"), field


class TestAllowlistAdmissibility:
    def _ext(self, source, derived_from=None):
        res = compute_over_pages(_mk_pages(_bars(T0_EPOCH, 30)), "sma", 3)
        item = {"external": True, "result": res, "source": source,
                "admission_policy": "revisao_humana_2026-11-08"}
        if derived_from is not None:
            item["derived_from"] = derived_from
        return item

    def test_default_deny_no_allowlist(self):
        e = _entry("agente_x", "sel-1",
                   indicators=[self._ext("planilha_manual_operador")])
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "inadmissible_source"

    def test_substring_bypass_now_blocked(self):
        # repro 4 do dev A: 'cache_local' com outputs proibidos passava por
        # substring; com allowlist, nome inócuo NÃO admitido = fora
        e = _entry("agente_x", "sel-1", indicators=[self._ext("cache_local")])
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact(
                "r1", [e],
                allowed_external_sources=frozenset({"planilha_manual_operador"}))
        assert ei.value.reason == "inadmissible_source"

    def test_cut_tools_inadmissible_even_allowlisted(self):
        # mesmo que alguém coloque na allowlist, cortado não entra
        e = _entry("agente_x", "sel-1",
                   indicators=[self._ext("timesfm-export")])
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact(
                "r1", [e], allowed_external_sources=frozenset({"timesfm-export"}))
        assert ei.value.reason == "inadmissible_source"

    def test_derived_dataset_lineage_checked(self):
        # dataset derivado de output cortado: ancestral inadmissível
        item = self._ext("planilha_manual_operador",
                         derived_from=["cache_timesfm_historico"])
        e = _entry("agente_x", "sel-1", indicators=[item])
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact(
                "r1", [e],
                allowed_external_sources=frozenset({"planilha_manual_operador"}))
        assert ei.value.reason == "inadmissible_source"

    def test_external_admitted_with_full_labels(self):
        item = self._ext("planilha_manual_operador",
                         derived_from=["anotacao_operador"])
        e = _entry("agente_x", "sel-1", indicators=[item])
        art = build_decision_artifact(
            "r1", [e],
            allowed_external_sources=frozenset({"planilha_manual_operador",
                                                "anotacao_operador"}))
        ind = art["agents"][0]["indicators"]["sma:3"]
        assert ind["origin"]["kind"] == "external_declared"
        assert ind["origin"]["verified"] == []  # declarado, não verificado
        assert ind["origin"]["derived_from"] == ["anotacao_operador"]

    def test_host_computed_ignores_source_field(self):
        # host_computed com "source" enfiado: não pode virar externo
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages)
        item = dict(_ind(rec, pages))
        item["external"] = True
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [item]}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "ambiguous_origin"

    def test_collector_lineage_allowlist(self):
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        rec = _receipt("sel-1", "agente_x", pages=pages,
                       lineage=["deriv_ws_demo"])
        item = _ind(rec, pages)
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [item]}
        ok = build_decision_artifact(
            "r1", [e], allowed_collector_lineage=frozenset({"deriv_ws_demo"}))
        assert ok["agents"][0]["collector_lineage"] == ["deriv_ws_demo"]
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact(
                "r1", [e], allowed_collector_lineage=frozenset({"outro"}))
        assert ei.value.reason == "inadmissible_lineage"

    def test_v5_lineage_default_deny_and_forbidden_always(self):
        # repro do dev A: lineage ['mirofish'] + compute + build default
        # NÃO pode passar; e lineage ausente falha sem argumento algum
        pages = _mk_pages(_bars(T0_EPOCH, 30))
        bad = _receipt("sel-1", "agente_x", pages=pages, lineage=["mirofish"])
        with pytest.raises(DecisionArtifactError) as ei:
            compute_for_selection(bad, pages, "sma", 3)
        assert ei.value.reason == "inadmissible_source"
        e = {"proposed_by": "agente_x", "selection": bad, "indicators": []}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "inadmissible_source"
        nolin = _receipt("sel-1", "agente_x", pages=pages, lineage=None)
        with pytest.raises(DecisionArtifactError) as ei:
            compute_for_selection(nolin, pages, "sma", 3)
        assert ei.value.reason == "missing_lineage"
        e2 = {"proposed_by": "agente_x", "selection": nolin, "indicators": []}
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e2])  # default, sem argumento
        assert ei.value.reason == "missing_lineage"


class TestPreservedFromV3:
    def test_ha_per_page_and_absence(self):
        pages = _mk_pages(_bars(T0_EPOCH, 20, derived=True), chunk=10)
        rec = _receipt("sel-1", "agente_x", pages=pages,
                       candle_type="heikin_ashi")
        item = _ind(rec, pages, "ema", 3)
        e = {"proposed_by": "agente_x", "selection": rec, "indicators": [item]}
        art = build_decision_artifact("r1", [e])
        kept = art["agents"][0]["indicators"]["ema:3"]
        assert len(kept["values_per_page"]) == 2
        assert art["absences"][0]["why"] == "page_local_only"
        assert len(art["absences"][0]["per_page"]) == 2

    def test_missing_envelope_and_loose_result(self):
        e = _entry("agente_x", "sel-1")
        loose = compute_over_pages(_mk_pages(_bars(T0_EPOCH, 30)), "sma", 3)
        e["indicators"] = [loose]
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "missing_envelope"

    def test_basic_rejections(self):
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("", [_entry("a", "sel-1")])
        assert ei.value.reason == "empty_round_id"
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [])
        assert ei.value.reason == "no_agents"
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [_entry("a", "sel-1"),
                                           _entry("a", "sel-2")])
        assert ei.value.reason == "duplicate_agent"
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [_entry("a", "sel-1", account="demo:A"),
                                           _entry("b", "sel-2", account="demo:B")])
        assert ei.value.reason == "mixed_account_scopes"
        e = _entry("a", "sel-1")
        e["selection"]["round_id"] = "WRONG"
        with pytest.raises(DecisionArtifactError) as ei:
            build_decision_artifact("r1", [e])
        assert ei.value.reason == "receipt_round_mismatch"
