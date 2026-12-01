import json
import sqlite3

import pytest

from engine.alerts import AlertQueue, find_accuracy_drops, observe_accuracy_drops
from engine.storage.db import SCHEMA_PATH

NOW = 2_000_000_000


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    yield conn
    conn.close()


def test_pure_selector_applies_active_sample_and_strict_accuracy_threshold():
    rows = [
        {"agent_name": "a", "regime": "trend", "state": "active", "eligible_7d": 15, "acuracia_7d": .4},
        {"agent_name": "b", "regime": "trend", "state": "shadow", "eligible_7d": 20, "acuracia_7d": .1},
        {"agent_name": "c", "regime": "trend", "state": "active", "eligible_7d": 14, "acuracia_7d": .1},
        {"agent_name": "d", "regime": "trend", "state": "active", "eligible_7d": 20, "acuracia_7d": .45},
        {"agent_name": "e", "regime": "trend", "state": "active", "eligible_7d": None, "acuracia_7d": .1},
    ]
    assert [item["agent_name"] for item in find_accuracy_drops(rows)] == ["a"]


def add_evidence(conn, agent, regime, contract, close, *, approve=True, won=False, duplicate=False):
    signal = conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',?,?, '{}')",
                          (close, regime)).lastrowid
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,1,'fixture')",
                 (signal, agent, int(approve)))
    decision = conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,60,1,1,'[]')",
                            (signal,)).lastrowid
    conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,1,1,60,?)",
                 (decision, contract, "won" if won else "lost"))
    payload = json.dumps({"contract_id": contract, "won": won, "epoch_close": close})
    conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)", (payload,))
    if duplicate:
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(2,'result',?)", (payload,))


def activate(conn, agent, regime):
    conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'promotion',?)",
                 (json.dumps({"agent_name": agent, "regime": regime}),))


@pytest.mark.asyncio
async def test_integration_uses_proven_seven_day_evidence_and_deduplicates(db, monkeypatch):
    import engine.agents.scoreboard as scoreboard_module
    monkeypatch.setattr(scoreboard_module.time, "time", lambda: NOW)
    for i in range(15):
        add_evidence(db, "a", "trend", i + 1, NOW - 100, approve=True, won=False,
                     duplicate=(i == 0))
    # Evidência inelegível (resultado mais recente inválido) não entra na amostra.
    add_evidence(db, "a", "trend", 100, NOW - 100, approve=True, won=False)
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(3,'result',?)",
               (json.dumps({"contract_id": 100, "won": "invalid", "epoch_close": NOW - 100}),))
    add_evidence(db, "a", "trend", 101, NOW - 8 * 86400, approve=True, won=False)
    for i in range(15):
        add_evidence(db, "a", "sideways", 200 + i, NOW - 100, approve=True, won=False)
        add_evidence(db, "b", "trend", 300 + i, NOW - 100, approve=True, won=False)
    activate(db, "a", "trend")
    activate(db, "a", "sideways")
    activate(db, "b", "trend")
    queue = AlertQueue.create()

    assert await observe_accuracy_drops(db, queue, now=NOW) == 3
    first = [await queue.get(), await queue.get(), await queue.get()]
    assert len(first) == 3
    assert any("agente a" in item and "regime trend" in item and "0.00%" in item and "15 votos" in item for item in first)
    assert any("agente a" in item and "regime sideways" in item for item in first)
    assert await observe_accuracy_drops(db, queue, now=NOW + 3600) == 0
    assert await observe_accuracy_drops(db, queue, now=NOW + 86400) == 3
    repeated = [await queue.get(), await queue.get(), await queue.get()]
    assert all(item in first for item in repeated)


@pytest.mark.asyncio
async def test_observation_does_not_write_transitions_or_operations(db, monkeypatch):
    import engine.agents.scoreboard as scoreboard_module
    monkeypatch.setattr(scoreboard_module.time, "time", lambda: NOW)
    for i in range(15):
        add_evidence(db, "a", "trend", i + 1, NOW - 10, approve=True, won=False)
    activate(db, "a", "trend")
    before = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
              for table in ("signals", "votes", "decisions", "orders")}
    journal_before = db.execute("SELECT COUNT(*) FROM journal WHERE kind IN ('promotion','demotion')").fetchone()[0]
    await observe_accuracy_drops(db, AlertQueue.create(), now=NOW)
    after = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in before}
    assert after == before
    assert db.execute("SELECT COUNT(*) FROM journal WHERE kind IN ('promotion','demotion')").fetchone()[0] == journal_before
