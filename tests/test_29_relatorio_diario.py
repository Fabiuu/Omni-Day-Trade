import json
import sqlite3

import pytest

from engine.agents import scoreboard as scoreboard_module
from engine.api import main
from engine.storage.db import SCHEMA_PATH


NOW = 2_000_000_000


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    monkeypatch.setattr(scoreboard_module.time, "time", lambda: NOW)
    monkeypatch.setattr(main, "_db", lambda: conn)
    yield conn
    conn.close()


def add_trade(db, agent, regime, approve, won, contract, close=NOW - 100):
    signal = db.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',?,?, '{}')",
        (NOW - 100, regime),
    ).lastrowid
    db.execute(
        "INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,1,'fixture')",
        (signal, agent, int(approve)),
    )
    decision = db.execute(
        "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) "
        "VALUES(?,'CALL',.9,60,1,1,'[]')", (signal,),
    ).lastrowid
    db.execute(
        "INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) "
        "VALUES(?,?,1,1,60,?)", (decision, contract, "won" if won else "lost"),
    )
    db.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)",
        (json.dumps({"contract_id": contract, "won": won, "epoch_close": close}),),
    )


def add_event(db, kind, payload):
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,?,?)", (kind, payload))


def test_report_metrics_transitions_and_read_only(db):
    for i in range(30):
        add_trade(db, "shadow:analyst_technical", "trend", i < 18, True, i + 1)
    add_trade(db, "second", "sideways", True, True, 100)
    db.execute("INSERT INTO agent_scores VALUES('shadow:analyst_technical','trend',0,1000)")
    first = {"agent_name": "shadow:analyst_technical", "regime": "trend", "eligible": 30,
             "correct": 18, "accuracy": .6}
    latest = {**first, "eligible": 99}
    add_event(db, "promotion", json.dumps(first))
    add_event(db, "demotion", "not json")
    add_event(db, "promotion", json.dumps(["not", "object"]))
    add_event(db, "result", json.dumps({**first, "eligible": 1}))
    add_event(db, "demotion", json.dumps(latest))
    add_event(db, "promotion", json.dumps({"agent_name": "broken"}))
    db.commit()
    before = db.execute("SELECT id,kind,payload FROM journal ORDER BY id").fetchall()

    report = main.agents_relatorio_diario(view="legacy")
    item = next(row for row in report["agents"]
                if row["agent_name"] == "shadow:analyst_technical" and row["regime"] == "trend")
    assert (item["eligible"], item["correct"], item["accuracy"]) == (30, 18, .6)
    assert item["acuracia_7d"] == item["acuracia_30d"] == .6
    assert item["state"] == "shadow"
    assert item["ultima_transicao"] == {
        "id": before[-2]["id"], "kind": "demotion", "payload": latest,
    }
    other = next(row for row in report["agents"]
                 if row["agent_name"] == "second" and row["regime"] == "sideways")
    assert other["eligible"] == 1 and other["acuracia_7d"] == 1.0
    assert other["state"] == "shadow" and other["ultima_transicao"] is None
    assert report["agents"] == sorted(report["agents"], key=lambda row: (row["agent_name"], row["regime"]))
    assert db.execute("SELECT id,kind,payload FROM journal ORDER BY id").fetchall() == before


def test_report_summary_minimum_and_deterministic_ties(db):
    # Três pares com amostra completa: dois empatam no topo; o nome resolve o empate.
    for i in range(30):
        for agent, approve in (("a", i < 24), ("b", i < 24), ("c", i < 12)):
            add_trade(db, agent, "trend", approve, True, 10000 + i * 10 + ord(agent))
    db.commit()
    summary = main.agents_relatorio_diario(view="legacy")["resumo"]
    assert summary == "Destaques em 7 dias: melhor b (trend), 80% em 30 casos; pior c (trend), 40% em 30 casos."


def test_report_summary_is_insufficient_below_30(db):
    for i in range(29):
        add_trade(db, "a", "trend", True, True, i + 1)
    db.commit()
    report = main.agents_relatorio_diario(view="legacy")
    assert "Amostra mínima insuficiente" in report["resumo"]
    assert all(row["state"] == "shadow" for row in report["agents"] if row["ultima_transicao"] is None)
