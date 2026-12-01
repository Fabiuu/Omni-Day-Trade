"""Telemetria de cortes (motivo de veto) no painel. Offline, sem rede nem producao."""
import json
import sqlite3

import pytest

from engine.reporting import fetch_recent_cuts
from engine.ui import protocol as p


def _conn(rows=()):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
    for ts, kind, payload in rows:
        conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (?,?,?)",
                     (ts, kind, json.dumps(payload)))
    return conn


def _cut(ts, reason, stage="running", cycle_id=7, signal_id=3, **extra):
    payload = {"cut_id": f"cut_{ts}", "cycle_id": cycle_id, "signal_id": signal_id,
               "stage": stage, "reason": reason}
    payload.update(extra)
    return (ts, "dl_cut", payload)


def test_recent_cuts_order_limit_and_fields():
    conn = _conn([_cut(1000, "r1"), _cut(3000, "r3"), _cut(2000, "r2")])
    items = fetch_recent_cuts(conn, 2)
    assert [i["ts"] for i in items] == [3000, 2000]
    assert set(items[0]) == {"ts", "estagio", "motivo", "cycle_id", "signal_id"}
    assert items[0]["estagio"] == "running" and items[0]["cycle_id"] == 7


def test_reason_livre_nao_validada_vira_rotulo_generico():
    conn = _conn([_cut(1000, "payout_baixo")])
    items = fetch_recent_cuts(conn)
    assert items[0]["motivo"] == "corte (motivo indisponível)"
    assert "payout_baixo" not in json.dumps(items, ensure_ascii=False)


def test_details_nunca_expostos():
    conn = _conn([_cut(1000, "r1", details={"rawnews": "PRIVATE_PROCESS_SENTINEL_x"})])
    blob = json.dumps(fetch_recent_cuts(conn), ensure_ascii=False)
    assert "PRIVATE_PROCESS_SENTINEL" not in blob and "details" not in blob


def test_payload_malformado_ignorado():
    conn = _conn([(1000, "dl_cut", {})])
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (2000,'dl_cut','{bad json')")
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [1000]


def test_outros_kinds_nao_entram():
    conn = _conn([(1000, "dl_decision", {"reason": "r"}), *[_cut(2000, "r2")]])
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [2000]


@pytest.mark.parametrize("bad", [True, 0, -1, 101, 1.5, "10", None])
def test_limit_validation(bad):
    with pytest.raises(ValueError):
        fetch_recent_cuts(_conn(), bad)


def test_cut_epoch_exclui_legado():
    conn = _conn([_cut(1000, "r1", signal_id=1), _cut(2000, "r2", signal_id=9)])
    conn.execute("CREATE TABLE engine_state (key TEXT, value TEXT)")
    conn.execute("INSERT INTO engine_state (key,value) VALUES ('cut_epoch_signal_id','5')")
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [2000]


def test_topico_ausente_sem_journal():
    conn = sqlite3.connect(":memory:")
    assert p.topic_cortes_recentes(conn) is None


def test_gate_desligado_por_padrao_e_ligado_explicito():
    conn = _conn([_cut(1000, "r1")])
    snap = p.snapshot(conn, now_ms=5000)
    assert "cortes.recentes" not in snap["data"] and "cortes.recentes" not in snap["absent"]
    snap = p.snapshot(conn, now_ms=5000, cuts_enabled=True)
    assert snap["data"]["cortes.recentes"]["items"][0]["ts"] == 1000
    assert snap["meta"]["cortes.recentes"]["source_status"] == "db_local"
    snap = p.snapshot(conn, now_ms=5000, cuts_enabled=False)
    assert "cortes.recentes" not in snap["data"]


def test_gate_ligado_sem_journal_marca_absent():
    conn = sqlite3.connect(":memory:")
    snap = p.snapshot(conn, now_ms=5000, cuts_enabled=True)
    assert "cortes.recentes" in snap["absent"]
    assert "cortes.recentes" not in snap["data"]
def test_estagio_fora_da_allowlist_vira_desconhecido():
    conn = _conn([_cut(1000, "r1", stage="PRIVATE_STAGE_SENTINEL_x")])
    items = fetch_recent_cuts(conn)
    assert items[0]["estagio"] == "desconhecido"
    assert "PRIVATE_STAGE_SENTINEL" not in json.dumps(items, ensure_ascii=False)
@pytest.mark.parametrize("bad_id", [{"a": 1}, [1, 2], "7", 1.5, True])
def test_cycle_id_nao_escalar_vira_none(bad_id):
    conn = _conn([_cut(1000, "r1", cycle_id=bad_id)])
    assert fetch_recent_cuts(conn)[0]["cycle_id"] is None
@pytest.mark.parametrize("bad_id", [{"a": 1}, [3], "3", 1.5, True])
def test_signal_id_nao_escalar_vira_none(bad_id):
    conn = _conn([_cut(1000, "r1", signal_id=bad_id)])
    assert fetch_recent_cuts(conn)[0]["signal_id"] is None
def test_ids_escalares_validos_passam():
    conn = _conn([_cut(1000, "r1", cycle_id=7, signal_id=None), _cut(2000, "r2", cycle_id=8, signal_id=0)])
    items = fetch_recent_cuts(conn)
    assert items[0]["cycle_id"] == 8 and items[0]["signal_id"] == 0
    assert items[1]["cycle_id"] == 7 and items[1]["signal_id"] is None
def test_motivo_validado_tem_cap(monkeypatch):
    from engine.agents.decision_logger import DecisionLogger
    monkeypatch.setattr(DecisionLogger, "_has_registered_provenance", lambda self, t, a, p=None: True)
    long_reason = "x" * 500
    conn = _conn([_cut(1000, long_reason)])
    motivo = fetch_recent_cuts(conn)[0]["motivo"]
    assert motivo == long_reason[:200] and len(motivo) == 200
def test_motivo_longo_nao_validado_nao_vaza():
    long_reason = "PRIVATE_REASON_SENTINEL_" + "y" * 500
    conn = _conn([_cut(1000, long_reason)])
    blob = json.dumps(fetch_recent_cuts(conn), ensure_ascii=False)
    assert "PRIVATE_REASON_SENTINEL" not in blob
@pytest.mark.parametrize("raw", ["[]", "null", "1", '"text"', "true"])
def test_payload_json_valido_nao_dict_ignorado(raw):
    conn = _conn([_cut(1000, "r1")])
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (2000,'dl_cut',?)", (raw,))
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [1000]
def test_json_invalido_com_epoch_positivo_nao_esconde_validos():
    conn = _conn([_cut(2000, "r2", signal_id=9)])
    conn.execute("INSERT INTO journal (ts,kind,payload) VALUES (3000,'dl_cut','{bad json')")
    conn.execute("CREATE TABLE engine_state (key TEXT, value TEXT)")
    conn.execute("INSERT INTO engine_state (key,value) VALUES ('cut_epoch_signal_id','5')")
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [2000]
def test_provenance_nao_dict_nao_quebra_nem_valida():
    conn = _conn([_cut(1000, "r1", provenance=["not", "a", "dict"])])
    assert fetch_recent_cuts(conn)[0]["motivo"] == "corte (motivo indisponível)"
def _epoch5(conn):
    conn.execute("CREATE TABLE engine_state (key TEXT, value TEXT)")
    conn.execute("INSERT INTO engine_state (key,value) VALUES ('cut_epoch_signal_id','5')")
@pytest.mark.parametrize("bad_sid", ["0", "1", "9", {"a": 1}, [1], True, 1.5, None])
def test_epoch_positivo_bloqueia_signal_id_nao_inteiro_exato(bad_sid):
    conn = _conn([_cut(1000, "r1", signal_id=bad_sid), _cut(2000, "r2", signal_id=9)])
    _epoch5(conn)
    items = fetch_recent_cuts(conn)
    assert [i["ts"] for i in items] == [2000]
    assert items[0]["signal_id"] == 9
def test_epoch_positivo_controle_int_menor_bloqueado_int_maior_aceito():
    conn = _conn([_cut(1000, "r1", signal_id=1), _cut(2000, "r2", signal_id=9)])
    _epoch5(conn)
    assert [i["ts"] for i in fetch_recent_cuts(conn)] == [2000]
@pytest.mark.parametrize("bad_et", [[1, 2], {"a": 1}, None, 7])
def test_provenance_event_type_malformado_recusa_sem_quebrar(monkeypatch, bad_et):
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    monkeypatch.setattr(PROVENANCE_CONFIG, "ENABLED", True)
    monkeypatch.setattr(PROVENANCE_CONFIG, "SOURCE_EVENT_TYPE_MAP", {("dl_cut_journal", "cut_reason"): True})
    prov = {"source": "dl_cut_journal", "version": "v1", "cut_epoch": 0,
            "event_type": bad_et, "ref_id": 1}
    conn = _conn([_cut(1000, "r1", provenance=prov)])
    items = fetch_recent_cuts(conn)
    assert items[0]["motivo"] == "corte (motivo indisponível)"
def test_provenance_nao_dict_com_flag_ligada_nao_quebra(monkeypatch):
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    monkeypatch.setattr(PROVENANCE_CONFIG, "ENABLED", True)
    monkeypatch.setattr(PROVENANCE_CONFIG, "SOURCE_EVENT_TYPE_MAP", {})
    prov = ["source", "version", "cut_epoch", "event_type", "ref_id"]
    conn = _conn([_cut(1000, "r1", provenance=prov)])
    assert fetch_recent_cuts(conn)[0]["motivo"] == "corte (motivo indisponível)"
def test_snapshot_nao_derruba_com_provenance_malformada(monkeypatch):
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    monkeypatch.setattr(PROVENANCE_CONFIG, "ENABLED", True)
    monkeypatch.setattr(PROVENANCE_CONFIG, "SOURCE_EVENT_TYPE_MAP", {("dl_cut_journal", "cut_reason"): True})
    prov = {"source": "dl_cut_journal", "version": "v1", "cut_epoch": 0,
            "event_type": [1], "ref_id": 1}
    conn = _conn([_cut(1000, "r1", provenance=prov)])
    snap = p.snapshot(conn, now_ms=5000, cuts_enabled=True)
    item = snap["data"]["cortes.recentes"]["items"][0]
    assert item["motivo"] == "corte (motivo indisponível)"
