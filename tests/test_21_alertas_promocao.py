import json

import pytest

from engine.alerts import AlertQueue, alert_journal_event
from engine.storage.db import SCHEMA_PATH


@pytest.fixture
def db(tmp_path):
    import sqlite3

    conn = sqlite3.connect(tmp_path / "alerts.sqlite")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    yield conn
    conn.close()


@pytest.mark.parametrize(("kind", "transition"), [("promotion", "promovido"), ("demotion", "rebaixado")])
async def test_transition_event_enqueues_informational_alert(db, kind, transition):
    payload = {"agent_name": "shadow:trend", "regime": "trend", "eligible": 30,
               "correct": 20, "accuracy": 2 / 3}
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,?,?)", (kind, json.dumps(payload)))
    db.commit()
    before = db.execute("SELECT id,kind,payload FROM journal").fetchall()
    queue = AlertQueue.create()

    assert await alert_journal_event(kind, before[0]["payload"], queue)
    message = await queue.get()
    assert "shadow:trend" in message and "trend" in message and transition in message
    assert db.execute("SELECT id,kind,payload FROM journal").fetchall() == before
    assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


@pytest.mark.parametrize(("kind", "payload"), [
    ("result", '{"agent_name":"a","regime":"trend"}'),
    ("promotion", "not json"),
    ("demotion", "[]"),
    ("promotion", '{"regime":"trend"}'),
    ("demotion", '{"agent_name":"a"}'),
    ("promotion", '{"agent_name":" ","regime":"trend"}'),
])
async def test_irrelevant_or_invalid_event_is_ignored(kind, payload):
    queue = AlertQueue.create()
    assert not await alert_journal_event(kind, payload, queue)
    assert queue.queue.empty()
