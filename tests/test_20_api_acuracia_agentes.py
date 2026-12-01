import json
import sqlite3

import pytest
from fastapi import HTTPException

from engine.api import main
from engine.models import Regime
from engine.storage.db import SCHEMA_PATH


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    monkeypatch.setattr(main, "_db", lambda: conn)
    yield conn
    conn.close()


def add_trade(db, agent, regime, approve, status, won, contract):
    signal = db.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1,?,'{}')", (regime,)).lastrowid
    db.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,1,'fixture')", (signal, agent, approve))
    decision = db.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,60,1,1,'[]')", (signal,)).lastrowid
    db.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,1,1,60,?)", (decision, contract, status))
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)", (json.dumps({"contract_id": contract, "won": won}),))


def test_accuracy_proof_state_and_read_only(db):
    for i in range(30):
        add_trade(db, "analyst", "trend", 1, "won" if i < 18 else "lost", i < 18, i + 1)
    db.execute("INSERT INTO agent_scores VALUES('analyst','trend',0,1000)")
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(2,'promotion',?)", (json.dumps({"agent_name":"analyst","regime":"trend","eligible":30,"correct":18,"accuracy":.6}),))
    db.commit()
    before = db.execute("SELECT COUNT(*) FROM journal").fetchone()[0]
    row = main.agents_accuracy("trend", view="legacy")["agents"][0]
    assert row == {"agent_name":"analyst","regime":"trend","eligible":30,"correct":18,"accuracy":.6,"weight":.64,"state":"active","acuracia_7d":0.0,"acuracia_30d":0.0}
    assert db.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == before
    assert main.agents_accuracy(agent_name="new", view="legacy") ["agents"] == [
        {"agent_name":"new","regime":r.value,"eligible":0,"correct":0,"accuracy":0.0,"weight":.1,"state":"shadow","acuracia_7d":0.0,"acuracia_30d":0.0}
        for r in sorted(Regime, key=lambda x:x.value)
    ]


def test_promotions_filters_malformed_and_invalid_regime(db):
    def event(kind, payload):
        db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,?,?)", (kind, payload))
    valid = {"agent_name":"shadow:a","regime":"trend","eligible":30,"correct":20,"accuracy":2/3}
    event("promotion", json.dumps(valid)); event("demotion", "not json")
    event("result", json.dumps(valid)); event("promotion", json.dumps({"agent_name":"x"}))
    events = main.agents_promotions("shadow:a", "trend", view="legacy")["events"]
    assert len(events) == 1 and events[0]["kind"] == "promotion"
    with pytest.raises(HTTPException) as exc:
        main.agents_accuracy("bad", view="legacy")
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        main.agents_promotions(regime="bad", view="legacy")
    assert exc.value.status_code == 422
