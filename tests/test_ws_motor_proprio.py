"""WS real (127.0.0.1, porta efemera) com harness proprio SEM Lifecycle: motor_ligado vem da batida observada do
runner, adapter com stopped(), parada so confirmada com parada observada. Offline, runner FAKE. Mesmas invariantes
do antigo tests/test_ws_lifecycle.py (que sai junto com o lifecycle). Nao e prova operacional."""
import asyncio
import json
import math
import sqlite3
import time

import pytest

from engine.ui.ws_adapter import WsServerAdapter
from engine.ui.ws_server import Capabilities


class FakeRunner:
    def __init__(self, log):
        self.log, self._alive, self.beat, self.beat_mono, self.generation = log, False, None, None, None

    async def start(self):
        self.log.append("runner.start")
        self.generation = "g1"
        self._alive = True

    async def stop(self):
        self.log.append("runner.stop")
        self._alive = False

    def alive(self):
        return self._alive

    def last_beat_pair(self):
        if self.beat is None and self.beat_mono is None:
            return None
        return (self.generation, self.beat, self.beat_mono)

    def request_stop(self):
        self.log.append("runner.request_stop")


class Motor:
    """Harness proprio: motor_ligado = task viva com batida fresca (TTL), False so com parada observada,
    None quando desconhecido. Registra pedido de parada e so confirma com parada observada."""

    def __init__(self, runner, *, ttl=10.0):
        self.runner, self._ttl = runner, ttl
        self._gen = None
        self.stop_requested = False
        self.stop_acked = False
        self._seen_ms = None
        self.ws = None

    async def start(self, ws_factory=None, db=None):
        if db is not None:
            c = sqlite3.connect(db)
            c.executescript(open("engine/storage/schema.sql").read())
            c.commit()
            c.close()
        await self.runner.start()
        self._gen = self.runner.generation
        if ws_factory is not None:
            self.ws = ws_factory()
            await self.ws.start()

    def motor_ligado(self):
        r = self.runner
        alive, pair = r.alive(), r.last_beat_pair()
        now_ms = int(time.time() * 1000)
        if alive is False:
            if self._seen_ms is None:
                self._seen_ms = now_ms
            return (False, self._seen_ms)
        self._seen_ms = None
        try:
            gen, beat, bm = pair
            ok = (self._gen is not None and gen == self._gen and type(beat) is int and 0 < beat <= now_ms
                  and isinstance(bm, (int, float)) and not isinstance(bm, bool) and math.isfinite(bm))
        except Exception:
            ok = False
        if not ok or not 0 <= time.monotonic() - bm <= self._ttl:
            return (None, None)
        return (True, beat)

    def request_stop(self):
        self.stop_requested = True
        self.runner.request_stop()

    def stop_state(self):
        return "confirmado" if self.stop_acked else ("solicitado" if self.stop_requested else "nenhum")

    def observe_stop(self):
        if self.stop_requested and self.runner.alive() is False:
            self.stop_acked = True
        return self.stop_acked

    async def close(self):
        if self.ws is not None:
            await self.ws.stop()
        await self.runner.stop()
        return []


def test_ws_account_motor_ligado_segue_o_heartbeat_e_close_confirma(tmp_path):
    websockets = pytest.importorskip("websockets")
    caps = Capabilities()
    r = FakeRunner([])
    holder = {}
    lc = Motor(r)
    DB = tmp_path / "t.db"
    mk_ws = lambda: holder.setdefault("ws", WsServerAdapter(
        DB, caps, origins=["http://localhost:5173"], port=0, push_interval_s=0.05,
        motor_provider=lambda: lc.motor_ligado()))
    async def account(port):
        async with websockets.connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:5173") as c:
            await c.send(json.dumps({"topic": "auth", "data": {"token": caps.read}}))
            m = json.loads(await c.recv())
            mv, obs = m["data"]["account"]["motor_ligado"], m["meta"]["account"]["observed_at"]
            assert (mv is None) == (obs is None)                       # bool sempre com observed_at, None nunca com bool
            if mv is not None:
                assert type(obs) is int and 0 < obs <= int(time.time() * 1000)   # inteiro, nao futuro
            return mv
    async def go():
        await lc.start(mk_ws, db=DB)
        ws = holder["ws"]; port = ws.port
        assert port and ws.stopped() is False
        assert await account(port) is None            # vivo sem batida: desconhecido, nunca True
        r.beat, r.beat_mono = int(time.time() * 1000), time.monotonic()
        assert await account(port) is True
        r._alive = False
        assert await account(port) is False
        assert await lc.close() == [] and ws.stopped() is True
    asyncio.run(go())


def test_parar_tudo_via_ws_sinaliza_lifecycle_e_so_confirma_com_parada_observada(tmp_path):
    websockets = pytest.importorskip("websockets")
    caps = Capabilities()
    r, holder = FakeRunner([]), {}
    lc = Motor(r)
    DB = tmp_path / "t.db"
    mk_ws = lambda: holder.setdefault("ws", WsServerAdapter(
        DB, caps, origins=["http://localhost:5173"], port=0, push_interval_s=0.05,
        stop_handler=lambda: lc.request_stop()))
    async def cmd(port, token, name):
        async with websockets.connect(f"ws://127.0.0.1:{port}/omni", origin="http://localhost:5173") as c:
            await c.send(json.dumps({"topic": "auth", "data": {"token": token}}))
            await c.recv()
            await c.send(json.dumps({"topic": "command", "data": {"cmd": name}}))
            while True:
                m = json.loads(await c.recv())
                if m.get("topic") == "command.result":
                    return m["data"]
    async def go():
        await lc.start(mk_ws, db=DB); port = holder["ws"].port
        d = await cmd(port, caps.read, "parar_tudo")                 # sem permissao: nao sinaliza
        assert d["ok"] is False and d["erro"] == "sem_permissao_de_escrita" and lc.stop_requested is False
        d = await cmd(port, caps.write, "parar_tudo")
        assert d["ok"] is False and d["estado"] == "pendente_nao_integrado"   # frame inalterado
        assert lc.stop_requested is True and lc.stop_state() == "solicitado"    # sinalizou o harness
        assert "runner.request_stop" in r.log                                   # e o runner
        assert lc.stop_acked is False                                           # ainda NAO confirmado
        r._alive = False
        assert lc.observe_stop() is True and lc.stop_state() == "confirmado"    # so apos parada observada
        assert await lc.close() == []
    asyncio.run(go())


def test_snapshot_motor_so_bool_com_observed_at_valido():
    import sqlite3
    from engine.ui import protocol as p
    c = sqlite3.connect(":memory:")
    now = 1_000_000
    def go(m):
        s = p.snapshot(c, now_ms=now, motor=m)
        a = s["data"].get("account")
        return (a["motor_ligado"] if a else "ausente"), s["meta"].get("account", {}).get("observed_at")
    assert go((True, 999_000)) == (True, 999_000)
    assert go((False, now)) == (False, now)
    for bad in [(True, None), (True, now + 1), (True, True), (True, 0), (True, 1.5), (1, 5), ("x", 5), (None, 5), None, True]:
        assert go(bad) == (None, None), bad


def test_heartbeat_ws_carrega_observed_e_batida_nova_gera_patch(tmp_path):
    websockets = pytest.importorskip("websockets")
    caps = Capabilities()
    r, holder = FakeRunner([]), {}
    lc = Motor(r)
    DB = tmp_path / "t.db"
    mk_ws = lambda: holder.setdefault("ws", WsServerAdapter(
        DB, caps, origins=["http://localhost:5173"], port=0, push_interval_s=0.05,
        motor_provider=lambda: lc.motor_ligado()))
    def beat(): r.beat, r.beat_mono = int(time.time() * 1000), time.monotonic()
    async def go():
        await lc.start(mk_ws, db=DB); beat()
        async with websockets.connect(f"ws://127.0.0.1:{holder['ws'].port}/omni", origin="http://localhost:5173") as c:
            await c.send(json.dumps({"topic": "auth", "data": {"token": caps.read}}))
            snap = json.loads(await c.recv())
            first = snap["meta"]["account"]["observed_at"]
            assert type(first) is int
            await asyncio.sleep(0.01); beat()                      # batida nova
            patch = None
            for _ in range(60):
                m = json.loads(await asyncio.wait_for(c.recv(), 2))
                if m["topic"] == "state.patch" and "account" in m["data"]:
                    patch = m; break
            assert patch is not None                                   # 1o patch (apos a 1a batida nova)
            p1 = patch["meta"]["account"]["observed_at"]
            assert p1 > first
            await asyncio.sleep(0.01); beat()                          # 2a batida
            patch2 = hb = None
            for _ in range(60):
                m = json.loads(await asyncio.wait_for(c.recv(), 2))
                if m["topic"] == "state.patch" and "account" in m["data"]:
                    patch2 = m
                if m["topic"] == "state.heartbeat" and patch2 is not None:
                    hb = m; break
            assert patch2 is not None and patch2["meta"]["account"]["observed_at"] > p1   # 2o patch, timestamp MAIOR
            assert hb["data"]["observed"]["account.motor_ligado"] >= patch2["meta"]["account"]["observed_at"]
            assert "account" in hb["data"]["topics"]
        await lc.close()
    asyncio.run(go())
