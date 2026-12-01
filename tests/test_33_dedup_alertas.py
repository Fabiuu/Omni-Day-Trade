import json
import sqlite3

import pytest

from engine.alerts import AlertQueue, alert_journal_event, enqueue_deduplicated, observe_accuracy_drops
from engine.storage.db import SCHEMA_PATH


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "alerts33.sqlite"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    yield conn
    conn.close()


@pytest.mark.asyncio
async def test_generic_dedup_expiry_key_isolation_and_persistence(tmp_path, db):
    queue = AlertQueue.create()
    assert await enqueue_deduplicated(db, queue, "a", alert_type="kind", target="x", window_s=10, now=100)
    assert not await enqueue_deduplicated(db, queue, "a", alert_type="kind", target="x", window_s=10, now=109.9)
    assert await enqueue_deduplicated(db, queue, "a", alert_type="kind", target="x", window_s=10, now=110)
    assert await enqueue_deduplicated(db, queue, "a", alert_type="other", target="x", window_s=10, now=100)
    assert await enqueue_deduplicated(db, queue, "a", alert_type="kind", target="y", window_s=10, now=100)
    assert await enqueue_deduplicated(db, queue, "a", alert_type="kind", target="x", window_s=20, now=100)

    path = db.execute("PRAGMA database_list").fetchone()[2]
    reopened = sqlite3.connect(path)
    reopened.row_factory = sqlite3.Row
    assert not await enqueue_deduplicated(reopened, queue, "a", alert_type="kind", target="x", window_s=10, now=111)
    reopened.close()


@pytest.mark.asyncio
async def test_journal_event_identity_deduplicates_reprocessing_only(db):
    payload = {"agent_name": "shadow:trend", "regime": "trend", "eligible": 30}
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'promotion',?)", (json.dumps(payload),))
    first_id = db.execute("SELECT id FROM journal").fetchone()[0]
    queue = AlertQueue.create()
    before_ops = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    before_journal = db.execute("SELECT id,kind,payload FROM journal").fetchall()

    assert await alert_journal_event("promotion", payload, queue, conn=db, event_id=first_id, now=1)
    assert not await alert_journal_event("promotion", payload, queue, conn=db, event_id=first_id, now=2)
    # Uma transição legítima sucessiva tem outro id e mantém o texto histórico.
    assert await alert_journal_event("demotion", payload, queue, conn=db, event_id=first_id + 1, now=2)
    assert await queue.get() == "Agente shadow:trend promovido no regime trend"
    assert await queue.get() == "Agente shadow:trend rebaixado no regime trend"
    assert queue.queue.empty()
    assert db.execute("SELECT id,kind,payload FROM journal").fetchall() == before_journal
    assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == before_ops


def _add_evidence(conn, agent, regime, contract, close):
    signal = conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',?,?, '{}')",
                          (close, regime)).lastrowid
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,1,1,'test')",
                 (signal, agent))
    decision = conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,60,1,1,'[]')",
                            (signal,)).lastrowid
    conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,1,1,60,'lost')",
                 (decision, contract))
    conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)",
                 (json.dumps({"contract_id": contract, "won": False, "epoch_close": close}),))


@pytest.mark.asyncio
async def test_accuracy_drop_persists_per_agent_regime_for_24_hours(db, monkeypatch):
    import engine.agents.scoreboard as scoreboard_module
    now = 2_000_000_000
    monkeypatch.setattr(scoreboard_module.time, "time", lambda: now)
    for i in range(15):
        _add_evidence(db, "a", "trend", i + 1, now - 100)
        _add_evidence(db, "a", "sideways", i + 101, now - 100)
    for regime in ("trend", "sideways"):
        db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'promotion',?)",
                   (json.dumps({"agent_name": "a", "regime": regime}),))
    queue = AlertQueue.create()
    before = {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
              for name in ("signals", "votes", "decisions", "orders")}
    assert await observe_accuracy_drops(db, queue, now=now) == 2
    first = [await queue.get(), await queue.get()]
    assert all("Alerta de queda de acurácia" in msg and "15 votos elegíveis" in msg for msg in first)
    assert await observe_accuracy_drops(db, queue, now=now + 86399) == 0
    assert await observe_accuracy_drops(db, queue, now=now + 86400) == 2
    second = [await queue.get(), await queue.get()]
    assert set(first) == set(second)
    assert {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in before} == before
