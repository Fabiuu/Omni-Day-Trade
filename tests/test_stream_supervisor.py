"""Supervisor do stream: 1 socket, 1 leitor, heartbeat, reconexão, latch."""
import asyncio
import json

import pytest

from engine.data.stream.core import ReconnectBudget, TickValidator
from engine.data.stream.supervisor import (StreamLatched, StreamSupervisor,
                                           TransientDisconnect)

NOW = 1_700_000_000


class FakeClock:
    def __init__(self):
        self.t = float(NOW)

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class FakeConn:
    """Socket falso: recv(timeout) com TimeoutError; fecha -> TransientDisconnect.
    Com clock, cada recv avança 1s; auto_pong responde pong a cada ping."""

    def __init__(self, script, clock=None, auto_pong=False):
        self.script = list(script)  # frames (dict/str) ou TransientDisconnect
        self.sent = []
        self.closed = False
        self.clock = clock
        self.auto_pong = auto_pong

    async def send(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        if self.auto_pong and "ping" in msg:
            self.script.insert(0, {"msg_type": "ping", "req_id": msg["req_id"],
                                   "ping": "pong"})

    async def recv(self, timeout_s):
        await asyncio.sleep(0)
        if self.clock is not None:
            self.clock.advance(1)
        if not self.script:
            if self.closed:
                raise TransientDisconnect("socket_closed")
            raise asyncio.TimeoutError()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item) if isinstance(item, dict) else item

    async def close(self):
        self.closed = True


def tick(symbol="R_100", epoch=NOW, quote=100.0, sub="sub-1", req_id=1):
    return {"msg_type": "tick", "req_id": req_id, "subscription": {"id": sub},
            "tick": {"symbol": symbol, "epoch": epoch, "quote": quote, "id": sub}}


def make_sup(conns, clock, budget=None, **kw):
    it = iter(conns)

    async def factory():
        return next(it)

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
        clock.advance(s)

    sup = StreamSupervisor(factory, clock=lambda: int(clock()), monotonic=clock,
                           sleep=fake_sleep, budget=budget, **kw)
    return sup, sleeps


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=5))


def test_um_socket_dois_simbolos_um_subscribe_cada_e_heartbeat():
    clock = FakeClock()
    conn = FakeConn([tick(epoch=NOW - 5, req_id=1),
                     tick(symbol="R_75", epoch=NOW - 5, sub="sub-2", req_id=2)],
                    clock=clock, auto_pong=True)
    ticks = []
    sup, sleeps = make_sup([conn, FakeConn([TransientDisconnect("x")])], clock,
                           budget=ReconnectBudget(max_attempts=1, window_s=600),
                           heartbeat_s=30, stale_after_s=40)
    with pytest.raises(StreamLatched):  # stale -> reconnect -> budget esgotado
        run(sup.run(["R_100", "R_75"], validator=TickValidator({"R_100", "R_75"}),
                    on_tick=ticks.append))
    subs = [s for s in conn.sent if "ticks" in s]
    assert len(subs) == 2  # um subscribe por símbolo, nunca duplicado
    assert {s["ticks"] for s in subs} == {"R_100", "R_75"}
    pings = [s for s in conn.sent if "ping" in s]
    assert pings  # heartbeat JSON na mesma fila de saída
    assert len(ticks) == 2
    assert sup.stats.get("went_live") is True  # dado válido + pong confirmado
    assert sup.readiness == "offline"  # ao cair, readiness invalidado
    assert conn.closed  # socket antigo fechado antes do novo handshake


def test_sem_dado_primeiro_timeout_degrada():
    clock = FakeClock()
    conn = FakeConn([], clock=clock)  # nunca chega dado
    sup, _ = make_sup([conn, FakeConn([TransientDisconnect("z")])], clock,
                      budget=ReconnectBudget(max_attempts=1, window_s=600),
                      first_data_timeout_s=10)
    with pytest.raises(StreamLatched):
        run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert not sup.stats.get("went_live")
    assert sup.readiness == "offline"


def test_latch_em_429_sem_retry():
    conn = FakeConn([{"error": {"code": "RateLimit", "message": "x"}}])
    clock = FakeClock()
    sup, _ = make_sup([conn], clock)
    with pytest.raises(StreamLatched) as e:
        run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert "provider_latch" in e.value.reason
    assert sup.phase == "latched" and conn.closed


def test_frame_invalido_nao_derruba_mas_conta():
    clock = FakeClock()
    conn = FakeConn([
        "{invalid json",
        tick(epoch=NOW - 5, quote=float("nan")),  # rejeitado no validator
        tick(epoch=NOW - 4, req_id=1),
    ], clock=clock, auto_pong=True)
    ticks = []
    sup, _ = make_sup([conn, FakeConn([TransientDisconnect("z")])], clock,
                      budget=ReconnectBudget(max_attempts=1, window_s=600),
                      stale_after_s=40)
    with pytest.raises(StreamLatched):
        run(sup.run(["R_100"], validator=TickValidator({"R_100"}), on_tick=ticks.append))
    assert sup.stats["rejected"] >= 2 and len(ticks) == 1
    # NaN serializado por json.dumps: o validate_frame barra não-finito


def test_subscription_desconhecida_rejeitada():
    conn = FakeConn([
        tick(epoch=NOW - 5, sub="sub-estranha", req_id=99),
        TransientDisconnect("fim"),
    ])
    clock = FakeClock()
    sup, _ = make_sup([conn, FakeConn([TransientDisconnect("z")])], clock,
                      budget=ReconnectBudget(max_attempts=1, window_s=600))
    with pytest.raises(StreamLatched):
        run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert sup.stats["rejected"] >= 1


def test_rss_limit_trava_sem_loop_apertado():
    clock = FakeClock()
    sup, sleeps = make_sup([FakeConn([])], clock, rss_kb=lambda: 200 * 1024)
    with pytest.raises(StreamLatched) as e:
        run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert e.value.reason == "rss_limit"
    assert sleeps == []  # sem backoff loop


def test_backoff_com_cap_e_budget_persistente():
    clock = FakeClock()
    conns = [FakeConn([TransientDisconnect("q")]) for _ in range(4)]
    state = {}
    sup, sleeps = make_sup(conns, clock,
                           budget=ReconnectBudget(max_attempts=3, window_s=600,
                                                  state=state),
                           backoff_base_s=5, backoff_max_s=30)
    with pytest.raises(StreamLatched) as e:
        run(sup.run(["R_100"], validator=TickValidator({"R_100"})))
    assert e.value.reason == "reconnect_budget_exhausted"
    assert sleeps and all(s <= 30 for s in sleeps)  # cap do backoff
    assert state["attempts"] == 3  # persistido
    assert all(c.closed for c in conns[:4] if c.sent or True)


@pytest.mark.asyncio
async def test_reconexao_reassinatura_exata_uma_vez():
    """Socket novo: TODA assinatura é refeita exatamente 1 vez (a antiga morreu
    com a conexão); consumers não crescem em reconexão. Repro dev A."""
    a, b = FakeConn([]), FakeConn([])
    conns = [a, b]

    async def factory():
        return conns.pop(0)

    mono = [0.0]
    s = StreamSupervisor(factory, clock=lambda: NOW, monotonic=lambda: mono[0])
    await s._open(["R_100", "R_75"])
    await s._safe_close()
    await s._open(["R_100", "R_75"])
    subs_a = [m for m in a.sent if "ticks" in m]
    subs_b = [m for m in b.sent if "ticks" in m]
    assert [m["ticks"] for m in subs_a] == ["R_100", "R_75"]
    assert [m["ticks"] for m in subs_b] == ["R_100", "R_75"]  # reassinatura!
    assert subs_a[0]["req_id"] != subs_b[0]["req_id"]  # req novo no socket novo
    entries = {e["key"][1]: e for e in s.registry.entries()}
    assert all(e["consumers"] == 1 for e in entries.values())


def test_queda_de_rede_e_volta_sozinha():
    """decisão registrada: rede cai (socket morre no meio) e o stream TEM que voltar
    sozinho: socket novo, reassinatura e readiness live de novo."""

    class RecoverConn(FakeConn):
        """Eco realista: ao receber a assinatura, enfileira o primeiro tick
        com o MESMO req_id (o servidor anexa a subscription no frame)."""
        async def send(self, data):
            await super().send(data)
            msg = json.loads(data)
            if "ticks" in msg:
                rid = msg["req_id"]
                self.script.insert(0, tick(epoch=NOW - 1, req_id=rid,
                                           sub=f"sub-{rid}"))

    clock = FakeClock()
    conn1 = RecoverConn([TransientDisconnect("rede_caiu")], clock=clock, auto_pong=True)
    conn2 = RecoverConn([], clock=clock, auto_pong=True)
    sup, sleeps = make_sup([conn1, conn2], clock, heartbeat_s=30,
                           first_data_timeout_s=5, stale_after_s=60)

    async def main():
        await sup.run(["R_100"], validator=TickValidator({"R_100"}),
                      should_stop=lambda: sup.stats.get("went_live") is True)
        return sup

    s = run(main())
    assert s.stats["reconnects"] == 1   # caiu e religou sozinho
    assert s.stats["frames"] >= 2       # dado voltou a fluir no socket novo
    assert s.stats["went_live"] is True  # provou a volta (readiness live)
    subs2 = [m for m in conn2.sent if "ticks" in m]
    assert [m["ticks"] for m in subs2] == ["R_100"]  # reassinou no socket novo
