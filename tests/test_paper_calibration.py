"""Calibração paper: confiança declarada vs frequência real de acerto.

Ciclo completo em banco de teste: PaperCycle registra decisões com votos de
confiança conhecida, ticks sintéticos resolvem as posições, e o ciclo de
calibração mede o ECE por agente. Sem rede, sem Deriv, sem IA.
"""
import json
import sqlite3

import pytest

from engine.jobs.paper_calibration_cycle import (
    calibration_from_memory, run_paper_calibration, SCHEMA)
from engine.jobs.paper_cycle import PaperCycle
from engine.models import Vote

NOW = 1_794_088_800
SYMBOL = "R_100"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE ticks (symbol TEXT, epoch INTEGER, quote REAL)")
    return conn


def _seed_ticks(conn, spots):
    for epoch, quote in spots:
        conn.execute("INSERT INTO ticks VALUES (?,?,?)", (SYMBOL, epoch, quote))
    conn.commit()


def _resolve(cycle, position_id, entry_spot, exit_spot, duration_s=60,
             confidence=0.9, agent="analista_a", decided_ts=NOW - 600):
    _seed_ticks(cycle.conn, [(decided_ts + 1, entry_spot),
                             (decided_ts + 1 + duration_s, exit_spot)])
    ok = cycle.record_decision(
        signal_id=position_id, symbol=SYMBOL, direction="CALL",
        regime="trend", duration_s=duration_s, payout=1.9,
        votes=[Vote(agent_name=agent, approve=True, confidence=confidence,
                    rationale="teste")],
        decided_ts=decided_ts)
    assert ok
    outcomes = cycle.on_new_prices()
    assert outcomes and outcomes[0].position_id == position_id
    return outcomes[0].outcome


def test_ciclo_completo_ece_conhecido():
    conn = _conn()
    cycle = PaperCycle(conn, clock=lambda: NOW)
    # confiança 0.9: 1 win + 1 loss -> win_rate 0.5 no bin 9 -> |0.9-0.5| = 0.4
    assert _resolve(cycle, "p1", 100.0, 101.0) == "win"
    assert _resolve(cycle, "p2", 100.0, 99.0, decided_ts=NOW - 500) == "loss"
    report = calibration_from_memory(conn, now=NOW)
    assert report["dropped"] == 0
    assert report["considered"] == 2
    a = report["agents"]["analista_a"]
    assert a["n"] == 2
    assert a["ece"] == pytest.approx(0.4)
    b9 = a["bins"][9]
    assert b9["count"] == 2
    assert b9["mean_confidence"] == pytest.approx(0.9)
    assert b9["observed_win_rate"] == pytest.approx(0.5)
    # bins vazios: indisponível (None), nunca zero
    assert a["bins"][0]["count"] == 0
    assert a["bins"][0]["mean_confidence"] is None
    assert a["bins"][0]["observed_win_rate"] is None


def test_resultado_futuro_nao_vaza():
    conn = _conn()
    cycle = PaperCycle(conn, clock=lambda: NOW)
    assert _resolve(cycle, "p1", 100.0, 101.0) == "win"
    # corte ANTES da resolução: nada entra, linha conta como dropped
    report = calibration_from_memory(conn, now=NOW - 599)
    assert report["considered"] == 0
    assert report["dropped"] == 1
    assert report["agents"] == {}


def test_escopo_legado_e_lixo_sao_descartados():
    conn = _conn()
    cycle = PaperCycle(conn, clock=lambda: NOW)
    assert _resolve(cycle, "p1", 100.0, 101.0) == "win"
    sid = "p1#analista_a"
    conn.execute("UPDATE agent_memory SET scope='legacy_unscoped' WHERE signal_id=?", (sid,))
    conn.commit()
    report = calibration_from_memory(conn, now=NOW)
    assert report["considered"] == 0
    # fora do filtro de proveniência: nem dropped conta (outro escopo)
    assert report["dropped"] == 0
    # escopo corrompido mas com a proveniência no texto: descartado e contado
    conn.execute("UPDATE agent_memory SET scope=? WHERE signal_id=?",
                 ('{"provenance_class": "paper_price_proxy" QUEBRADO', sid))
    conn.commit()
    report = calibration_from_memory(conn, now=NOW)
    assert report["considered"] == 0
    assert report["dropped"] == 1


def test_bundle_escrito_com_digest_e_rotulos_sombra(tmp_path):
    conn = _conn()
    cycle = PaperCycle(conn, clock=lambda: NOW)
    assert _resolve(cycle, "p1", 100.0, 101.0) == "win"
    out = tmp_path / "calibracao.json"
    payload = run_paper_calibration(conn, out, now=NOW)
    assert payload["schema"] == SCHEMA
    assert payload["calibrated"] is False
    assert payload["shadow_only"] is True
    assert payload["orders"] is False
    assert payload["weight_change"] is False
    assert payload["considered"] == 1
    disk = json.loads(out.read_text())
    assert disk["digest"] == payload["digest"]
    assert not (tmp_path / "calibracao.tmp").exists()


def test_sem_dados_bundle_diz_indisponivel(tmp_path):
    conn = _conn()
    PaperCycle(conn, clock=lambda: NOW)
    payload = run_paper_calibration(conn, tmp_path / "c.json", now=NOW)
    assert payload["considered"] == 0
    assert payload["agents"] == {}
    assert payload["dropped"] == 0


def test_relogio_e_bins_validados(tmp_path):
    conn = _conn()
    PaperCycle(conn, clock=lambda: NOW)
    with pytest.raises(ValueError):
        calibration_from_memory(conn, now=1_794_088_800.5)
    with pytest.raises(ValueError):
        calibration_from_memory(conn, now=NOW, bins=1)
    with pytest.raises(ValueError):
        calibration_from_memory(conn, now=NOW, bins=51)
    with pytest.raises(ValueError):
        run_paper_calibration(conn, tmp_path / "c.json", now="agora")


def _bundle(path, accepted, valid_until, generated=NOW - 60):
    import hashlib
    body = {"schema": "omnidayt.metric_context.v1", "generated_at": generated,
            "valid_until": valid_until, "symbol": "XYZ1",
            "evidence": {"accepted": accepted}}
    body["digest"] = hashlib.sha256(json.dumps(
        body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    path.write_text(json.dumps(body))


def test_contexto_sombra_com_contadores_honestos(tmp_path):
    conn = _conn()
    PaperCycle(conn, clock=lambda: NOW)
    bundle = tmp_path / "ctx.json"
    _bundle(bundle, [
        {"source": "Source A", "payload": {"value": 1}},
        {"source": "Source A", "payload": {"value": 2}},
        {"source": "fonte-b", "payload": {"value": 3}}], NOW + 900)
    payload = run_paper_calibration(
        conn, tmp_path / "c.json", now=NOW,
        context_bundles={"XYZ1": bundle, "EURUSD": tmp_path / "nada.json"})
    ctx = payload["context_evidence"]
    assert ctx["XYZ1"]["accepted"] == 3
    assert ctx["XYZ1"]["per_source"] == {"Source A": 2,
                                            "fonte-b": 1}
    assert ctx["XYZ1"]["stale"] is False
    assert ctx["XYZ1"]["digest"]
    assert ctx["EURUSD"] == {"status": "indisponivel"}
    assert payload["context_role"] == "shadow_input_only"
    assert payload["calibrated"] is False and payload["weight_change"] is False


def test_contexto_vencido_rotulado_stale(tmp_path):
    conn = _conn()
    PaperCycle(conn, clock=lambda: NOW)
    bundle = tmp_path / "ctx.json"
    _bundle(bundle, [], NOW - 100, generated=NOW - 2000)
    payload = run_paper_calibration(conn, tmp_path / "c.json", now=NOW,
                                    context_bundles={"XYZ1": bundle})
    assert payload["context_evidence"]["XYZ1"]["stale"] is True
    assert payload["context_evidence"]["XYZ1"]["accepted"] == 0
