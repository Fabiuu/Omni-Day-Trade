"""Testes offline: balões de fala vêm sempre do voto real registrado.

Contrato da futura UI: texto verbatim do journal; ausência vira balão
marcado, nunca fala inventada. Sem rede, sem IA.
"""

from engine.agents.speech_balloons import (
    PLACEHOLDER_NO_RECORD,
    balloons_from_vote_rows,
)


def _row(agent, approve, confidence, rationale, signal_id=7):
    return {
        "agent_name": agent,
        "approve": approve,
        "confidence": confidence,
        "rationale": rationale,
        "signal_id": signal_id,
    }


def test_balao_carrega_rationale_verbatim_com_proveniencia():
    rows = [
        _row("favor", True, 0.7, "tendência e momento alinhados no R_100"),
        _row("contra", False, 0.6, "notícia de alto impacto atrasada"),
        _row("synthesis", False, 0.4, "modelo indisponível (ModelTimeout), sem retry"),
    ]
    balloons = balloons_from_vote_rows(rows)
    assert [b.agent for b in balloons] == ["favor", "contra", "synthesis"]
    for row, balloon in zip(rows, balloons):
        assert balloon.text == row["rationale"]  # verbatim, sem reescrita
        assert balloon.origin == "journal"
        assert balloon.unavailable is False
        assert balloon.signal_id == 7
    # Rationale real de indisponibilidade também passa verbatim:
    assert balloons[2].text.startswith("modelo indisponível")


def test_rationale_ausente_vira_placeholder_marcado_nunca_inventado():
    for vazio in (None, "", "   "):
        [balloon] = balloons_from_vote_rows([_row("favor", False, 0.0, vazio)])
        assert balloon.text == PLACEHOLDER_NO_RECORD
        assert balloon.unavailable is True
        assert balloon.origin == "journal"


def test_sem_votos_sem_baloes():
    assert balloons_from_vote_rows([]) == []


def test_texto_do_balao_sempre_rastreia_para_registro_ou_placeholder():
    rows = [
        _row("favor", True, 0.9, "fala real A"),
        _row("contra", False, 0.1, ""),
        _row("technical", True, 0.5, "fala real B"),
    ]
    recorded = {r["rationale"] for r in rows if r["rationale"]}
    for balloon in balloons_from_vote_rows(rows):
        if balloon.unavailable:
            assert balloon.text == PLACEHOLDER_NO_RECORD
        else:
            assert balloon.text in recorded


# --- lote B: ligacao em GET /live -------------------------------------

def _api_live(tmp_path, monkeypatch, votos):
    from fastapi.testclient import TestClient

    from engine.api import main
    from engine.storage.db import connect

    path = str(tmp_path / "panel.db")
    monkeypatch.setattr(main, "DB_PATH", path)
    with connect(path) as db:
        db.execute(
            "INSERT INTO signals(symbol,epoch,regime,indicators) "
            "VALUES('R_100',1,'trend','{}')")
        sid = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute(
            "INSERT INTO decisions(signal_id,direction,payout,duration_s,"
            "approved,stake,reasons) VALUES(?,'CALL',.9,60,1,1,'[]')",
            (sid,))
        for agent, approve, confidence, rationale in votos:
            db.execute(
                "INSERT INTO votes(signal_id,agent_name,approve,confidence,"
                "rationale) VALUES(?,?,?,?,?)",
                (sid, agent, approve, confidence, rationale))
    return TestClient(main.app), sid


def test_live_expoe_baloes_dos_votos_reais(tmp_path, monkeypatch):
    # lote B: GET /live monta speech_balloons dos votos registrados da
    # ultima decisao, na ordem de registro, sem tocar for/against
    client, sid = _api_live(tmp_path, monkeypatch, [
        ("favor", 1, 0.7, "tendência e momento alinhados"),
        ("contra", 0, 0.6, "notícia de alto impacto atrasada"),
        ("synthesis", 0, 0.4, ""),
    ])
    j = client.get("/live").json()
    assert j["for"] == [{"agent": "favor",
                         "reason": "tendência e momento alinhados"}]
    assert j["against"] == [
        {"agent": "contra", "reason": "notícia de alto impacto atrasada"},
        {"agent": "synthesis", "reason": ""},
    ]
    assert j["speech_balloons"] == [
        {"agent": "favor", "text": "tendência e momento alinhados",
         "approve": True, "confidence": 0.7, "signal_id": sid,
         "origin": "journal", "unavailable": False},
        {"agent": "contra", "text": "notícia de alto impacto atrasada",
         "approve": False, "confidence": 0.6, "signal_id": sid,
         "origin": "journal", "unavailable": False},
        {"agent": "synthesis", "text": PLACEHOLDER_NO_RECORD,
         "approve": False, "confidence": 0.4, "signal_id": sid,
         "origin": "journal", "unavailable": True},
    ]


def test_live_sem_decisao_sem_baloes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from engine.api import main
    from engine.storage.db import connect

    path = str(tmp_path / "panel.db")
    monkeypatch.setattr(main, "DB_PATH", path)
    with connect(path):
        pass
    j = TestClient(main.app).get("/live").json()
    assert j == {"operation": None, "for": [], "against": [],
                 "speech_balloons": []}


def test_live_delega_ao_balloons_from_vote_rows(tmp_path, monkeypatch):
    # lote B: a rota usa o modulo, nao uma remontagem paralela
    from engine.api import main

    client, sid = _api_live(tmp_path, monkeypatch, [
        ("favor", 1, 0.7, "fala real"),
    ])
    chamadas = []
    original = main.balloons_from_vote_rows

    def espiao(rows):
        chamadas.append(rows)
        return original(rows)

    monkeypatch.setattr(main, "balloons_from_vote_rows", espiao)
    j = client.get("/live").json()
    assert chamadas == [[{"agent_name": "favor", "approve": 1,
                          "confidence": 0.7, "rationale": "fala real",
                          "signal_id": sid}]]
    assert j["speech_balloons"][0]["text"] == "fala real"
