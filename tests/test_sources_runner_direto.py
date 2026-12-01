"""Runner READ-ONLY de fontes (stack real do stream com transporte FAKE), harness proprio SEM Lifecycle.
Mesmas invariantes do antigo tests/test_sources_runner.py (que sai junto com o lifecycle). Offline, socket
bloqueado, sem Executor/BUY, sem Deriv. Nao e prova operacional nem de fontes prontas para producao."""
import asyncio
import math
import socket
import sqlite3
import time

import pytest

from engine.application.sources_runner import SourcesReadOnlyRunner
from engine.data.stream.supervisor import StreamLatched
from engine.data.stream.wiring import PublicStreamStack
from tests.test_stream_wiring import FakeConn, tick

NOW = 1_700_000_000


class Motor:
    """Harness proprio: le o runner como o antigo Lifecycle lia (par atomico geracao/epoch_ms/mono, TTL, parado
    observado). So leitura; nunca compra."""

    def __init__(self, runner, *, ttl=10.0, clock=time.time, mono=time.monotonic):
        self.runner, self._ttl, self._clock, self._mono = runner, ttl, clock, mono
        self._gen = None
        self._stop_seen_ms = None

    async def start(self):
        await self.runner.start()
        self._gen = self.runner.generation

    def _now_ms(self):
        return int(self._clock() * 1000)

    def heartbeat(self):
        r = self.runner
        alive, pair = r.alive(), r.last_beat_pair()
        if alive is False:
            if self._stop_seen_ms is None:
                self._stop_seen_ms = self._now_ms()
            return {"motor_ligado": False, "saude": "parado", "observed_at": self._stop_seen_ms}
        self._stop_seen_ms = None
        try:
            gen, beat, bm = pair
            valid = (alive is True and self._gen is not None and gen == self._gen and type(beat) is int
                     and 0 < beat <= self._now_ms() and not isinstance(bm, bool)
                     and isinstance(bm, (int, float)) and math.isfinite(bm))
        except Exception:
            valid = False
        if not valid:
            return {"motor_ligado": None, "saude": "indisponivel", "observed_at": None}
        if not 0 <= self._mono() - bm <= self._ttl:
            return {"motor_ligado": None, "saude": "desatualizada", "observed_at": None}
        return {"motor_ligado": True, "saude": "ok", "observed_at": beat}

    def request_stop(self):
        self.runner.request_stop()

    def observe_stop(self):
        return self.runner.stopped()

    async def close(self):
        await self.runner.stop()
        return []

@pytest.fixture(autouse=True)
def no_net(monkeypatch):
    real_connect = socket.socket.connect

    def deny(*a, **k):
        raise AssertionError("rede proibida")

    def so_loopback(self, address, *a, **k):
        # Windows: o ProactorEventLoop abre um socketpair interno via connect em
        # 127.0.0.1. Loopback passa; qualquer outro destino segue proibido.
        host = address[0] if isinstance(address, tuple) and address else None
        if host in ("127.0.0.1", "::1"):
            return real_connect(self, address, *a, **k)
        raise AssertionError("rede proibida")
    monkeypatch.setattr(socket.socket, "connect", so_loopback)
    monkeypatch.setattr(socket, "create_connection", deny)


def real_stack_factory(tmp_path, frames):
    conn = sqlite3.connect(tmp_path / "src.sqlite", check_same_thread=False)
    conn.executescript(open("engine/storage/schema.sql").read())
    fake = FakeConn(frames, auto_pong=True)
    async def tf():
        return fake
    return lambda: PublicStreamStack(conn, ["R_100"], transport_factory=tf, clock=lambda: NOW,
                                     heartbeat_s=0.05, stale_after_s=120.0), conn


def test_runner_com_stack_real_batida_por_iteracao_e_lifecycle_motor(tmp_path):
    sf, conn = real_stack_factory(tmp_path, [tick(NOW - 121, quote=99.0), tick(NOW - 61), tick(NOW - 1)])
    r = SourcesReadOnlyRunner(sf, clock=time.time)
    lc = Motor(r)
    async def go():
        await lc.start()
        for _ in range(200):
            await asyncio.sleep(0.01)
            if lc.heartbeat()["motor_ligado"] is True and r.readiness() == "live":
                break
        h = lc.heartbeat()
        assert h["motor_ligado"] is True and type(h["observed_at"]) is int and h["saude"] == "ok"
        assert r.readiness() == "live"                                   # fontes: saude separada do motor
        gen, ms, mono = r.last_beat_pair()
        assert gen == r.generation and ms > 0
        lc.request_stop()
        for _ in range(200):
            await asyncio.sleep(0.01)
            if lc.observe_stop(): break
        assert conn.execute("SELECT count(*) FROM ticks").fetchone()[0] == 3   # flush final no stop
        assert lc.observe_stop() is True and r.end_reason == "stopped" and r.stopped()
        assert lc.heartbeat()["motor_ligado"] is False
        assert await lc.close() == []
    asyncio.run(go())


def test_geracao_nova_por_start_e_iteracao_antiga_nao_vale(tmp_path):
    sf, _ = real_stack_factory(tmp_path, [])
    r = SourcesReadOnlyRunner(sf)
    async def go():
        await r.start(); g1 = r.generation
        for _ in range(50):
            await asyncio.sleep(0.01)
            if r.last_beat_pair(): break
        assert r.last_beat_pair()[0] == g1
        old_hook = r.stack.iteration_hook
        await r.stop()
        with pytest.raises(RuntimeError):
            await r.start()                                              # um start por instancia
        r2 = SourcesReadOnlyRunner(sf)
        await r2.start()
        assert r2.generation != g1 and len(r2.generation) == 16
        r._on_iteration("outra")                                         # geracao errada: ignorada
        await r2.stop()
    asyncio.run(go())


class _Boom:
    """stack falso: levanta erro/latch dentro da task do runner."""
    readiness = "offline"
    def __init__(self, exc): self.exc, self.iteration_hook = exc, None
    async def run(self, should_stop):
        self.iteration_hook()
        raise self.exc


def test_erro_e_latch_da_task_viram_parado_observado_sem_valores(tmp_path):
    for exc, want in [(RuntimeError("SEGREDO-123"), "task_error:RuntimeError"), (StreamLatched("provider_latch:429"), "latched:provider_latch:429")]:
        r = SourcesReadOnlyRunner(lambda e=exc: _Boom(e))
        lc = Motor(r)
        async def go():
            await lc.start()
            for _ in range(100):
                await asyncio.sleep(0.01)
                if not r.alive(): break
            assert r.end_reason.startswith(want) and "SEGREDO" not in r.end_reason
            h = lc.heartbeat()
            assert h["motor_ligado"] is False and h["saude"] == "parado"      # task morta nunca parece viva
            assert await lc.close() == []
        asyncio.run(go())


def test_stop_cancela_task_presa_e_aguarda_o_fim(tmp_path):
    class Hang(_Boom):
        async def run(self, should_stop):
            await asyncio.sleep(60)
    r = SourcesReadOnlyRunner(lambda: Hang(None), stop_timeout_s=0.1)
    async def go():
        await r.start(); assert r.alive()
        await r.stop()
        assert r.stopped() and not r.alive() and r.end_reason == "cancelled"
    asyncio.run(go())


def test_modulo_sem_executor_e_sem_compra():
    import ast
    import engine.application.sources_runner as m
    mods = set()
    for n in ast.walk(ast.parse(open(m.__file__).read())):
        if isinstance(n, ast.Import):
            mods |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add(n.module or "")
    assert mods == {"__future__", "asyncio", "math", "secrets", "time", "engine.data.stream.supervisor"}, mods


def test_end_reason_allowlist_nao_copia_valor_do_provedor_nem_retorno(tmp_path):
    from engine.application.sources_runner import safe_latch_reason
    assert safe_latch_reason("token=SECRET-SYNTHETIC") == "latched_unknown"
    assert safe_latch_reason("provider_latch:token=SECRET-SYNTHETIC") == "latched:provider_latch_unknown"
    assert safe_latch_reason("provider_latch:RateLimit") == "latched:provider_latch:RateLimit"
    assert safe_latch_reason("provider_latch:403") == "latched:provider_latch:403"
    assert safe_latch_reason("provider_latch:12345") == "latched:provider_latch_unknown"
    assert safe_latch_reason("writer_failed") == "latched:writer_failed"
    assert safe_latch_reason(None) == "latched_unknown" and safe_latch_reason(b"x") == "latched_unknown"
    class Ret(_Boom):
        async def run(self, should_stop): return "token=SECRET-SYNTHETIC"
    class Lat(_Boom):
        async def run(self, should_stop): raise StreamLatched("provider_latch:token=SECRET-SYNTHETIC")
    class Lat2(_Boom):
        async def run(self, should_stop): raise StreamLatched("token=SECRET-SYNTHETIC")
    for cls, want in [(Ret, "ended_unknown"), (Lat, "latched:provider_latch_unknown"), (Lat2, "latched_unknown")]:
        r = SourcesReadOnlyRunner(lambda c=cls: c(None))
        async def go():
            await r.start()
            for _ in range(50):
                await asyncio.sleep(0.01)
                if not r.alive(): break
            assert r.end_reason == want and "SECRET" not in r.end_reason
        asyncio.run(go())


def test_stop_timeout_validado_e_cancel_ignorado_nao_declara_parado():
    for bad in (0, -1, float("nan"), float("inf"), True, "1", None):
        with pytest.raises(ValueError):
            SourcesReadOnlyRunner(lambda: None, stop_timeout_s=bad)
    quit_ = [False]
    class Stubborn(_Boom):
        async def run(self, should_stop):
            while not quit_[0]:
                try:
                    await asyncio.sleep(0.01)
                except asyncio.CancelledError:
                    pass                                  # ignora cancel
    r = SourcesReadOnlyRunner(lambda: Stubborn(None), stop_timeout_s=0.05)
    async def go():
        await r.start()
        with pytest.raises(RuntimeError, match="runner_stop_unconfirmed"):
            await r.stop()
        assert r.alive() is True and r.stopped() is False          # nunca parado so por pedido
        quit_[0] = True                                            # libera a task teimosa para o teardown
        await asyncio.sleep(0.05)
        assert r.stopped() is True
    asyncio.run(go())


def test_generation_somente_leitura_e_ciclo_unico_com_fabrica_que_falha():
    r = SourcesReadOnlyRunner(lambda: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(AttributeError):
        r.generation = "forjada"
    async def go():
        with pytest.raises(OSError):
            await r.start()
        assert r.stopped() is True and r.alive() is False
        with pytest.raises(RuntimeError, match="runner_already_started"):
            await r.start()
        await r.stop()                                            # seguro
    asyncio.run(go())


class TrackedConn(FakeConn):
    closed = False
    async def close(self):
        self.closed = True


def test_reconexao_backoff_batida_para_ttl_none_e_retomada(tmp_path):
    from engine.data.stream.supervisor import TransientDisconnect
    conn = sqlite3.connect(tmp_path / "rc.sqlite", check_same_thread=False)
    conn.executescript(open("engine/storage/schema.sql").read())
    c1 = TrackedConn([TransientDisconnect("conn_drop")])
    c2 = TrackedConn([], auto_pong=True)
    conns = [c1, c2]
    gate = asyncio.Event
    m = [1000.0]
    holder = {}
    async def tf():
        return conns.pop(0)
    async def gated_sleep(s):
        await holder["gate"].wait()
        await asyncio.sleep(0)
    def sf():
        return PublicStreamStack(conn, ["R_100"], transport_factory=tf, clock=lambda: NOW, sleep=gated_sleep,
                                 budget_state={}, heartbeat_s=0.05, stale_after_s=120.0)
    r = SourcesReadOnlyRunner(sf, clock=lambda: 1.7e9 + m[0], mono=lambda: m[0])
    lc = Motor(r, clock=lambda: 1.7e9 + m[0], mono=lambda: m[0])
    async def go():
        holder["gate"] = asyncio.Event()
        await lc.start()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if r.last_beat_pair() and c1.closed: break
        assert c1.closed                                          # conexao caida foi fechada antes do backoff
        pair = r.last_beat_pair()
        assert lc.heartbeat()["motor_ligado"] is True
        await asyncio.sleep(0.1)
        assert r.last_beat_pair() == pair                          # em backoff: SEM batida nova
        m[0] += 11                                                 # passa o TTL de 10s
        h = lc.heartbeat()
        assert h["motor_ligado"] is None and h["observed_at"] is None and h["saude"] == "desatualizada"
        assert r.alive() is True                                   # task viva, mas sem prova de progresso
        holder["gate"].set()                                       # fim do backoff: reconecta
        for _ in range(200):
            await asyncio.sleep(0.01)
            if r.last_beat_pair() != pair: break
        assert lc.heartbeat()["motor_ligado"] is True              # retomada
        lc.request_stop()
        for _ in range(200):
            await asyncio.sleep(0.01)
            if lc.observe_stop(): break
        assert await lc.close() == []
        assert c2.closed and conns == []
        assert [t for t in asyncio.all_tasks() if t is not asyncio.current_task()] == []   # nada remanescente
    asyncio.run(go())


def test_writer_falha_vira_latch_com_flush_e_sem_task_remanescente(tmp_path):
    conn = sqlite3.connect(tmp_path / "wf.sqlite", check_same_thread=False)
    conn.executescript(open("engine/storage/schema.sql").read())
    conn.execute("DROP TABLE ticks")
    fake = TrackedConn([tick(NOW - 1)], auto_pong=True)
    async def tf():
        return fake
    r = SourcesReadOnlyRunner(lambda: PublicStreamStack(conn, ["R_100"], transport_factory=tf, clock=lambda: NOW,
                                                        budget_state={}, heartbeat_s=0.05))
    lc = Motor(r)
    async def go():
        await lc.start()
        for _ in range(300):
            await asyncio.sleep(0.01)
            if not r.alive(): break
        assert r.end_reason == "latched:writer_failed" and r.readiness() == "offline"
        assert lc.heartbeat()["motor_ligado"] is False
        assert fake.closed
        assert await lc.close() == []
        assert [t for t in asyncio.all_tasks() if t is not asyncio.current_task()] == []
    asyncio.run(go())
