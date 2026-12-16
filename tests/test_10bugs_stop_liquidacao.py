"""10 bugs de qualidade, tema STOP contra liquidacao (offline, fixture).

4. STOP vencendo durante o await da proposta nao era rechecado antes do
   buy (GuardedExecutor/orquestrador so checavam antes de execute()).
5. wait_result aceitava evidencia terminal contraditoria (status won com
   is_sold=0; profit negativo com status won) e deadline infinito/NaN.
6. Ponte STOP devolvia ack=True mesmo com persistent_kill=False/ausente.
"""
import asyncio

import pytest

from engine.application.forex_demo_owner_stop import DemoOwnerStop
from engine.application.forex_demo_stop_bridge import create_demo_stop_bridge
from engine.bridge import contract
from engine.bridge.integration import EntriesBlocked, GuardedExecutor
from engine.data.deriv_client import DerivError
from engine.execution.executor import Executor, install_intent_schema, open_intent_conn
from engine.models import Candidate, Decision, Direction, Regime, SignalSet
from engine.storage.db import connect as _connect


class FakeBroker:
    fixture_only = True

    def __init__(self, on_proposal=None):
        self.calls = []
        self.on_proposal = on_proposal
        self.msg = None

    async def call(self, req):
        self.calls.append(req)
        if "proposal" in req:
            if self.on_proposal:
                self.on_proposal()
            return {"proposal": {"id": "P1", "ask_price": 10.0}}
        if "buy" in req:
            return {"buy": {"contract_id": 777, "buy_price": 10.0,
                            "start_time": 1_800_000_000}}
        raise AssertionError(req)

    async def subscribe_channel(self, req):
        q = asyncio.Queue()
        poc = {"is_sold": 1, "profit": 5.0, "status": "won", "sell_time": 1,
               "contract_id": req["contract_id"]}
        poc.update(self.msg or {})
        q.put_nowait({"proposal_open_contract": poc})
        return 1, q

    def drop_channel(self, rid):
        pass

    async def forget_once(self, sid):
        pass

    def buys(self):
        return [c for c in self.calls if "buy" in c]


def _make(tmp_path, broker):
    path = str(tmp_path / "t.db")
    conn = _connect(path)
    install_intent_schema(conn)
    sid = conn.execute(
        "INSERT INTO signals (symbol, epoch, regime, indicators)"
        " VALUES ('R_100', 1, 'trend', '{}')").lastrowid
    conn.execute(
        "INSERT INTO decisions (signal_id, direction, payout, duration_s,"
        " approved, stake, reasons) VALUES (?, 'CALL', 0.9, 300, 1, 10, '[]')",
        (sid,))
    conn.commit()
    dec = Decision(Candidate(SignalSet("R_100", 1, {}, Regime("trend")),
                             Direction("CALL"), 0.9, 300), [], True, 10.0)
    ex = Executor(broker, conn, intent_conn=open_intent_conn(path))
    return ex, dec, conn


def _states(conn):
    return [r[0] for r in conn.execute("SELECT state FROM order_intents")]


def test_stop_durante_proposta_barra_buy_e_resolve_sem_unknown(tmp_path):
    latch = contract.StopLatch()
    broker = FakeBroker(on_proposal=lambda: latch.trip())
    ex, dec, conn = _make(tmp_path, broker)
    guarded = GuardedExecutor(ex, latch, lambda: {"allow_new_entries": True})
    with pytest.raises(EntriesBlocked):
        asyncio.run(guarded.execute(dec))
    assert broker.buys() == []
    assert _states(conn) == ["resolved_no_buy"]


def test_sem_stop_buy_segue_normal(tmp_path):
    broker = FakeBroker()
    ex, dec, conn = _make(tmp_path, broker)
    guarded = GuardedExecutor(ex, contract.StopLatch(),
                              lambda: {"allow_new_entries": True})
    order = asyncio.run(guarded.execute(dec))
    assert order.contract_id == 777 and len(broker.buys()) == 1
    assert _states(conn) == ["bought"]


@pytest.mark.parametrize("msg", [
    {"is_sold": 0, "is_expired": 0, "status": "won", "profit": 5.0},
    {"is_sold": 1, "status": "won", "profit": -3.0},
    {"is_sold": 1, "status": "lost", "profit": 3.0},
])
def test_liquidacao_contraditoria_nao_grava_nada(tmp_path, msg):
    broker = FakeBroker()
    ex, dec, conn = _make(tmp_path, broker)
    order = asyncio.run(ex.execute(dec))
    broker.msg = msg
    with pytest.raises(DerivError):
        asyncio.run(ex.wait_result(order))
    assert _states(conn) == ["bought"]  # segue ativa/bloqueada, sem liquidar
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "open"


@pytest.mark.parametrize("deadline", [float("inf"), float("nan"), 0, -5, True, "30"])
def test_wait_result_deadline_invalido_recusa_antes_de_assinar(tmp_path, deadline):
    broker = FakeBroker()
    ex, dec, conn = _make(tmp_path, broker)
    order = asyncio.run(ex.execute(dec))
    with pytest.raises(ValueError):
        asyncio.run(ex.wait_result(order, deadline_s=deadline))


@pytest.mark.parametrize("result", [
    {"stopped": True, "persistent_kill": False},
    {"stopped": True},
    {"stopped": True, "persistent_kill": 1},
])
@pytest.mark.asyncio
async def test_ponte_stop_sem_persistencia_nao_da_ack(monkeypatch, result):
    cmd = DemoOwnerStop.__new__(DemoOwnerStop)

    async def _call(self):
        return result

    monkeypatch.setattr(DemoOwnerStop, "__call__", _call)
    bridge = create_demo_stop_bridge(enabled=True, stop_command=cmd)
    r = await bridge()
    assert r["stopped"] is False and r["ack"] is False
