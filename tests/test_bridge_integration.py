import asyncio

import pytest

from engine.bridge import contract as c
from engine.bridge import integration as i
from engine.bridge.pc_cloud_bridge import BridgeReceiver, LocalQueue

KEY = b"k" * 32
NOW = 1_800_000_000


class FakeExecutor:
    def __init__(self):
        self.calls = []
        self.logs = []

    def _log(self, kind, payload):
        self.logs.append((kind, payload))

    async def execute(self, decision):
        self.calls.append("execute")
        return "order"

    async def wait_result(self, order):
        self.calls.append("wait")
        return "result"

    async def recover_open_orders(self):
        self.calls.append("recover")
        return []


OK = lambda: {"state": "CONECTADO", "allow_new_entries": True}  # noqa: E731


def run(co):
    return asyncio.run(co)


def test_entry_passes_when_connected_and_not_stopped():
    ex, latch = FakeExecutor(), c.StopLatch()
    g = i.GuardedExecutor(ex, latch, OK)
    assert run(g.execute("d")) == "order"


def test_stop_blocks_new_orders_but_not_open_contracts():
    ex, latch = FakeExecutor(), c.StopLatch()
    g = i.GuardedExecutor(ex, latch, OK)
    latch.trip()
    with pytest.raises(i.EntriesBlocked) as e:
        run(g.execute("d"))
    assert str(e.value) == i.REASON_STOPPED
    assert "execute" not in ex.calls
    assert ex.logs == [("entry_blocked", {"reason": i.REASON_STOPPED})]
    assert run(g.wait_result("o")) == "result"
    assert run(g.recover_open_orders()) == []


@pytest.mark.parametrize("link", [
    lambda: {"state": "OFFLINE", "allow_new_entries": False},
    lambda: {},
    lambda: None,
    lambda: {"allow_new_entries": "true"},
    lambda: 1 / 0,
])
def test_stale_or_broken_link_fails_closed(link):
    ex = FakeExecutor()
    g = i.GuardedExecutor(ex, c.StopLatch(), link)
    with pytest.raises(i.EntriesBlocked) as e:
        run(g.execute("d"))
    assert str(e.value) == i.REASON_STALE
    assert ex.calls == []


def test_log_failure_never_releases_the_order():
    ex = FakeExecutor()
    ex._log = lambda *a: (_ for _ in ()).throw(RuntimeError("db"))
    g = i.GuardedExecutor(ex, c.StopLatch(), lambda: {})
    with pytest.raises(i.EntriesBlocked):
        run(g.execute("d"))
    assert ex.calls == []


def test_stop_all_end_to_end_blocks_orders_until_local_rearm(tmp_path):
    ex, latch = FakeExecutor(), c.StopLatch()
    g = i.GuardedExecutor(ex, latch, OK)
    gate = c.CommandGate(KEY, owner="dono", device="pc1",
                         db_path=tmp_path / "j.db",
                         stop_callback=i.stop_ack(latch), clock=lambda: NOW,
                         latch=latch)
    cmd = c.make_command("STOP_ALL", {}, KEY, owner="dono", device="pc1",
                         expected_version=0, nonce="n", now=NOW)
    assert gate.handle(cmd)["state"] == "executed"
    with pytest.raises(i.EntriesBlocked):
        run(g.execute("d"))
    # reconectar / repetir o comando não rearma
    assert gate.handle(cmd).get("replay") is True
    with pytest.raises(i.EntriesBlocked):
        run(g.execute("d"))
    assert latch.rearm_local(True)
    assert run(g.execute("d")) == "order"


def test_stop_ack_false_when_latch_not_tripped():
    assert i.stop_ack(c.StopLatch())() is False


def test_queue_batch_roundtrip_with_receiver_and_idempotent(tmp_path):
    q = LocalQueue(tmp_path)
    b = c.build_batch(1, [{"t": 1}], KEY, event_ts=NOW, sent_ts=NOW,
                      engine_version="x", config_version=1)
    r1 = i.queue_batch(b, KEY, q, now=NOW)
    r2 = i.queue_batch(b, KEY, q, now=NOW)
    assert r1["id"] == r2["id"] and r2["queue_size"] == 1
    env = q.pending()[0]
    assert env["command"] == "push_evidence"
    rx = BridgeReceiver(KEY, tmp_path / "r.db", now=lambda: NOW)
    assert rx.receive(env)["status"] == "accepted"
    assert rx.receive(env)["status"] == "duplicate"
    assert c.verify_batch(env["payload"]["batch"], KEY, 0)["ok"] is True
    q.ack([env["id"]])
    assert q.pending() == []


def test_heartbeat_only_batch_uses_health_ping(tmp_path):
    q = LocalQueue(tmp_path)
    b = c.build_batch(2, [], KEY, event_ts=NOW, sent_ts=NOW,
                      engine_version="x", config_version=1)
    i.queue_batch(b, KEY, q, now=NOW)
    assert q.pending()[0]["command"] == "health_ping"


def test_queue_batch_rejects_forbidden_content(tmp_path):
    q = LocalQueue(tmp_path)
    with pytest.raises(ValueError):
        i.queue_batch({"events": [{"token": "x"}]}, KEY, q, now=NOW)
    assert q.pending() == []
