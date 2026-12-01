"""Wiring do stream público: supervisor + writer + agregador gravam no schema
real; readiness vira live com dado válido + heartbeat confirmado."""
import asyncio
import json
import sqlite3

import pytest

from engine.data.stream.wiring import PublicStreamStack

NOW = 1_700_000_000


class FakeConn:
    def __init__(self, script, auto_pong=False):
        self.script = list(script)
        self.sent = []
        self.auto_pong = auto_pong

    async def send(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        if self.auto_pong and "ping" in msg:
            self.script.insert(0, {"msg_type": "ping", "req_id": msg["req_id"], "ping": "pong"})

    async def recv(self, timeout_s):
        await asyncio.sleep(0)
        if not self.script:
            raise asyncio.TimeoutError()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item) if isinstance(item, dict) else item

    async def close(self):
        pass


def tick(epoch, req_id=1, symbol="R_100", quote=100.0, sub="sub-1"):
    return {"msg_type": "tick", "req_id": req_id, "subscription": {"id": sub},
            "tick": {"symbol": symbol, "epoch": epoch, "quote": quote, "id": sub}}


@pytest.mark.asyncio
async def test_stack_grava_ticks_e_velas_no_schema_real(tmp_path):
    schema = open("engine/storage/schema.sql").read()
    conn = sqlite3.connect(tmp_path / "motor.sqlite")
    conn.executescript(schema)
    # 3 buckets: a 1ª vela parcial é excluída por design; a 2ª sela.
    frames = [tick(NOW - 121, quote=99.0), tick(NOW - 61, quote=100.0),
              tick(NOW - 1, quote=101.0)]
    fake = FakeConn(frames, auto_pong=True)

    async def factory():
        return fake

    mono = [0.0]
    clock_real = __import__("time").time
    stack = PublicStreamStack(conn, ["R_100"], transport_factory=factory,
                              clock=lambda: NOW, monotonic=lambda: mono[0],
                              heartbeat_s=0.05, stale_after_s=120.0)
    stop = [False]
    saw_live = [False]

    async def run_and_stop():
        task = asyncio.create_task(stack.run(lambda: stop[0]))
        for _ in range(200):
            await asyncio.sleep(0.01)
            mono[0] += 0.05
            if stack.readiness == "live":
                saw_live[0] = True  # readiness volta a offline ao parar (correto)
                break
        stop[0] = True
        await asyncio.wait_for(task, timeout=5)

    await run_and_stop()
    assert saw_live[0]
    rows = conn.execute("SELECT symbol, epoch, quote, received_ms FROM ticks ORDER BY epoch").fetchall()
    assert [r[1] for r in rows] == [NOW - 121, NOW - 61, NOW - 1]
    assert all(r[3] is not None and r[3] > 0 for r in rows)  # received_ms real
    # tabela oficial da corretora NUNCA é tocada pelo agregado local
    official = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
    assert official == 0
    candles = conn.execute(
        "SELECT epoch, open, close, source FROM candles_local_ticks ORDER BY epoch").fetchall()
    assert candles == [(NOW - 61 - ((NOW - 61) % 60), 100.0, 100.0, "local_tick_aggregate")]


@pytest.mark.asyncio
async def test_factory_oserror_e_transitorio_e_reconecta():
    """DNS/connect falham como transitório (repro dev A): backoff e budget,
    NUNCA crash do processo; esgotado o budget, latch claro."""
    from engine.data.stream.supervisor import StreamLatched, StreamSupervisor

    async def fail():
        raise OSError("fake DNS offline")

    mono = [0.0]

    async def fake_sleep(s):
        mono[0] += s
        await asyncio.sleep(0)  # cede o loop: sem busy-spin

    sup = StreamSupervisor(fail, clock=lambda: NOW, monotonic=lambda: mono[0],
                           sleep=fake_sleep)
    with pytest.raises(StreamLatched) as exc:
        await sup.run(["R_100"], validator=stack_validator())
    assert exc.value.reason == "reconnect_budget_exhausted"
    assert sup.stats["reconnects"] >= 3  # tentou de verdade antes de latchear


def stack_validator():
    from engine.data.stream.core import TickValidator
    return TickValidator({"R_100"})


@pytest.mark.asyncio
async def test_writer_preserva_lote_na_falha(tmp_path):
    """Falha de escrita NÃO perde o batch: buffer preservado p/ próxima tentativa."""
    import sqlite3 as sql
    from engine.data.stream.data import TickWriter
    conn = sql.connect(tmp_path / "m.sqlite")
    conn.executescript(open("engine/storage/schema.sql").read())
    w = TickWriter(conn, max_batch=2, clock=lambda: 1.7)
    w.add("R_100", NOW, 100.0)
    conn.execute("DROP TABLE ticks")  # força falha no próximo flush
    with pytest.raises(Exception):
        w.add("R_100", NOW + 1, 101.0)
    assert len(w._buf) == 2  # nada perdido


@pytest.mark.asyncio
async def test_writer_morto_derruba_stack_fail_closed(tmp_path):
    import sqlite3 as sql
    conn = sql.connect(tmp_path / "m.sqlite")
    conn.executescript(open("engine/storage/schema.sql").read())
    conn.execute("DROP TABLE ticks")  # writer vai falhar no primeiro flush

    fake = FakeConn([tick(NOW - 1, quote=100.0)], auto_pong=True)

    async def factory():
        return fake

    mono = [0.0]

    async def fake_sleep(s):
        mono[0] += s
        await asyncio.sleep(0)  # cede o loop: sem busy-spin

    from engine.data.stream.supervisor import StreamLatched
    stack = PublicStreamStack(conn, ["R_100"], transport_factory=factory,
                              clock=lambda: NOW, monotonic=lambda: mono[0],
                              sleep=fake_sleep, budget_state={})
    stack.writer.max_batch = 1
    with pytest.raises(StreamLatched) as exc:
        await stack.run(lambda: False)
    assert exc.value.reason == "writer_failed"
    assert stack.readiness == "offline"


def test_budget_persistente_sobrevive_reinicio(tmp_path):
    import sqlite3 as sql
    conn = sql.connect(tmp_path / "m.sqlite")
    conn.executescript(open("engine/storage/schema.sql").read())
    s1 = PublicStreamStack(conn, ["R_100"], transport_factory=None, clock=lambda: NOW)
    assert s1.supervisor.budget.allow(NOW) is True
    s2 = PublicStreamStack(conn, ["R_100"], transport_factory=None, clock=lambda: NOW)
    assert s2.supervisor.budget.state["attempts"] == 1  # estado veio do banco


def test_handshake_403_vira_latch_sem_retry():
    """Repro dev A: InvalidStatus 403 no handshake NÃO é OSError; vira
    StreamLatched sem retry (antes propagava cru e a factory não classificava)."""
    import asyncio
    from types import SimpleNamespace
    import websockets
    from websockets.exceptions import InvalidStatus
    from engine.data.stream.supervisor import StreamLatched
    from engine.data.stream.wiring import public_ws_factory

    async def main():
        old = websockets.connect
        async def fake_connect(*a, **kw):
            raise InvalidStatus(SimpleNamespace(status_code=403, reason_phrase='Forbidden'))
        websockets.connect = fake_connect
        try:
            await public_ws_factory('wss://unused.invalid', 1)()
        finally:
            websockets.connect = old
    try:
        asyncio.run(main())
        raise AssertionError('esperava StreamLatched')
    except StreamLatched as exc:
        assert '403' in str(exc)


def test_boot_memory_ceiling_medido_e_fallback(tmp_path):
    """Teto de RSS vem da medição do cgroup no boot; sem cgroup, fallback
    conservador documentado (nunca a constante crua como claim)."""
    from engine.data.stream.wiring import boot_memory_ceiling_kb
    v2 = tmp_path / 'memory.max'
    v2.write_text(str(1024 * 1024 * 1024))  # 1GiB
    got = boot_memory_ceiling_kb(cgroup_v2=str(v2), cgroup_v1=str(tmp_path / 'none'))
    assert got == int(1024 * 1024 * 1024 * 0.8) // 1024
    v2.write_text('max')
    v1 = tmp_path / 'memory.limit_in_bytes'
    v1.write_text(str(2 * 1024 * 1024 * 1024))
    got = boot_memory_ceiling_kb(cgroup_v2=str(v2), cgroup_v1=str(v1))
    assert got == int(2 * 1024 * 1024 * 1024 * 0.8) // 1024
    got = boot_memory_ceiling_kb(cgroup_v2=str(tmp_path / 'x'), cgroup_v1=str(tmp_path / 'y'))
    assert got == 128 * 1024  # fallback conservador documentado
