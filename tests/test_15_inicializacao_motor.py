from test_10_orquestrador import CANDLE_NOW
import asyncio
import json
import sys
import types

import pytest

from engine.agents.llm import FakeLlmClient
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator, run_cycle_loop
from engine.storage.db import connect


class FakeAgent:
    name = "analyst"

    async def analyze(self, candidate, context):
        return Vote(self.name, True, 0.95, "sinal consistente")


def setup_db(path):
    conn = connect(str(path))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute("INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
                     ("R_100", 60, 1_800_000_000 + index * 60, close - 0.05, close + 0.15, close - 0.1, close))
    conn.execute("INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES('R_100','trend',0,100,75)")
    conn.commit()
    return conn


@pytest.mark.asyncio
async def test_loop_runs_immediately_repeats_and_stops_before_extra_cycle():
    class Counter:
        def __init__(self):
            self.calls = 0
            self.second = asyncio.Event()

        async def run_cycle(self):
            self.calls += 1
            if self.calls == 2:
                self.second.set()

    fake = Counter()
    stop = asyncio.Event()
    task = asyncio.create_task(run_cycle_loop(fake, 0.01, stop))
    await asyncio.wait_for(fake.second.wait(), 1)
    stop.set()
    await asyncio.wait_for(task, 1)
    assert fake.calls == 2


@pytest.mark.asyncio
async def test_loop_logs_cycle_error_and_continues(tmp_path):
    conn = setup_db(tmp_path / "errors.sqlite")

    class SometimesFails:
        def __init__(self):
            self.calls = 0

        def _log(self, kind, payload):
            from engine.storage.db import log_journal
            log_journal(conn, kind, payload)

        async def run_cycle(self):
            self.calls += 1
            if self.calls == 1:
                raise ValueError("falha de teste")

    orchestrator = SometimesFails()
    stop = asyncio.Event()
    task = asyncio.create_task(run_cycle_loop(orchestrator, 0.01, stop))
    for _ in range(100):
        if orchestrator.calls >= 2:
            break
        await asyncio.sleep(0.005)
    stop.set()
    await task
    row = conn.execute("SELECT payload FROM journal WHERE kind='error'").fetchone()
    _p = json.loads(row[0]); assert isinstance(_p.pop("_mono_ns"), int)  # issue 432
    assert _p == {"step": "run_cycle", "message": "falha de teste"}
    assert orchestrator.calls >= 2
    conn.close()


@pytest.mark.asyncio
async def test_observe_cycle_persists_and_never_calls_executor(tmp_path):
    conn = setup_db(tmp_path / "cycle.sqlite")

    class NoExecutor:
        async def execute(self, decision):
            raise AssertionError("executor não deve ser chamado em OBSERVE")

        async def wait_result(self, order):
            raise AssertionError("executor não deve ser chamado em OBSERVE")

    orchestrator = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn, symbols=["R_100"], agents=[FakeAgent()],
                                executor=NoExecutor(), payout_provider=lambda symbol: 1.9)
    await orchestrator.run_cycle()
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1
    assert [row[0] for row in conn.execute("SELECT kind FROM journal WHERE kind NOT GLOB 'dl_*'")] == ["signal", "vote", "decision"]
    assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_confidence'").fetchone()[0] == 1  # T72: registro em sombra
    assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_structure'").fetchone()[0] == 1  # T73: estrutura em sombra
    conn.close()


async def _serve_with_fakes(monkeypatch, tmp_path, model):
    from engine import orchestrator as module

    settings = types.SimpleNamespace(database_path=str(tmp_path / "serve.sqlite"), symbols=["R_100"],
                                    deriv_ws_url="fake", deriv_app_id=1, deriv_api_token="",
                                    ai_provider="provider", ai_api_key="key", ai_daily_call_limit=7,
                                    ai_model_cheap=model)
    monkeypatch.setattr("engine.config.get_settings", lambda: settings)
    class Reporter:
        mode = None

        def set_ws(self, value): pass
        def touch(self): pass

    class Client:
        def __init__(self, *args): pass
        async def connect(self): pass
        async def close(self): pass
        async def subscribe_ticks(self, symbol):
            if False:
                yield None

    class Recorder:
        def __init__(self, *args): pass
        async def run_forever(self):
            await asyncio.Future()

    class Server:
        def __init__(self, config): pass
        async def serve(self):
            await asyncio.sleep(0.02)

    class Config:
        def __init__(self, *args, **kwargs): pass

    fake_uvicorn = types.SimpleNamespace(Config=Config, Server=Server)
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setattr("engine.data.deriv_client.DerivClient", Client)
    monkeypatch.setattr("engine.data.tick_recorder.TickRecorder", Recorder)
    monkeypatch.setattr("engine.health.HealthReporter", Reporter)
    monkeypatch.setattr("engine.health.build_app", lambda reporter: object())
    built = {}

    class SpyOrchestrator:
        def __init__(self, mode, **kwargs):
            built.update(mode=mode, **kwargs)
            self.conn = kwargs["conn"]

        def _log(self, kind, payload):
            from engine.storage.db import log_journal
            log_journal(self.conn, kind, payload)

        async def run_cycle(self):
            await asyncio.Future()

    monkeypatch.setattr(module, "Orchestrator", SpyOrchestrator)
    client_ref = FakeLlmClient()
    calls = []
    monkeypatch.setattr("engine.agents.llm.HttpLlmClient", lambda **kwargs: client_ref)
    monkeypatch.setattr("engine.agents.team.build_team", lambda client, model, **kwargs: calls.append((client, model, kwargs)) or [FakeAgent()])
    class Http:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):await self.aclose()
        async def aclose(self):built['http_closed']=True
        async def get(self,*args,**kwargs):
            class Response:
                content=b'<rss><channel/></rss>'
                def raise_for_status(self):pass
            return Response()
    monkeypatch.setattr('httpx.AsyncClient',lambda **kwargs:Http())
    task_started = asyncio.Event()
    original_create_task = asyncio.create_task

    def tracking_create_task(coro, **kwargs):
        task = original_create_task(coro, **kwargs)
        if getattr(coro, "cr_code", None) and coro.cr_code.co_name == "run_cycle_loop":
            task_started.set()
        return task

    monkeypatch.setattr(asyncio, "create_task", tracking_create_task)
    serve_task = original_create_task(module._serve())
    await asyncio.wait_for(task_started.wait(), 1) if model else await asyncio.sleep(0.005)
    if model:
        serve_task.cancel()
    await asyncio.gather(serve_task, return_exceptions=True)
    return built, calls


@pytest.mark.asyncio
async def test_serve_builds_observe_team_and_closes_connection(monkeypatch, tmp_path):
    built, calls = await _serve_with_fakes(monkeypatch, tmp_path, "cheap-model")
    assert built["mode"] is Mode.OBSERVE
    assert built["executor"] is None
    assert built["http_closed"] is True
    assert calls[0][1] == "cheap-model"
    assert calls[0][2] == {"debate_rounds": 2, "debate_max_calls": 8}
    # Frente D2: o time recebe o ModelAdapter envolvendo o cliente HTTP.
    from engine.agents.model_adapter import ModelAdapter
    assert isinstance(calls[0][0], ModelAdapter)
    assert calls[0][0].inner.__class__ is FakeLlmClient
    with pytest.raises(Exception):
        built["conn"].execute("SELECT 1")


@pytest.mark.asyncio
async def test_serve_without_model_logs_error_and_keeps_services_running(monkeypatch, tmp_path):
    await _serve_with_fakes(monkeypatch, tmp_path, "")
    conn = connect(str(tmp_path / "serve.sqlite"))
    row = conn.execute("SELECT payload FROM journal WHERE kind='error'").fetchone()
    _p = json.loads(row[0]); assert isinstance(_p.pop("_mono_ns"), int)  # issue 432
    assert _p == {"step": "motor_start", "message": "AI_MODEL_CHEAP não configurado"}
    conn.close()
