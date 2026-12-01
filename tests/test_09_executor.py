import asyncio

import pytest

from engine.execution.executor import Executor
from engine.models import Candidate, Decision, Direction, Regime, SignalSet, Vote
from engine.storage.db import connect


class FakeClient:
    fixture_only = True  # F16: sem sessao DEMO verificada, so fixture explicita compra
    def __init__(self):
        self.requests = []
        self.contract_replies = []
        self._feed = None

    async def call(self, request):
        self.requests.append(request)
        if "proposal" in request:
            return {"proposal": {"id": "p-1", "ask_price": 0.5}}
        if "buy" in request:
            return {"buy": {"contract_id": 77, "buy_price": 0.5,
                            "purchase_time": 1700000000, "start_time": 1700000001}}
        if "portfolio" in request:
            return {"portfolio": {"contracts": [{"contract_id": 77}]}}
        if "forget" in request:
            return {"forget": 1}
        raise AssertionError(request)

    async def subscribe_channel(self, request):
        """UMA assinatura; updates do contrato alimentam a fila até o terminal."""
        self.requests.append(request)
        queue = asyncio.Queue()

        async def feed():
            while self.contract_replies:
                msg = self.contract_replies.pop(0)
                await queue.put(msg)
                c = msg.get("proposal_open_contract") or {}
                if (c.get("is_sold") == 1 or c.get("is_expired") == 1
                        or c.get("status") in {"won", "lost", "sold"}):
                    break

        self._feed = asyncio.create_task(feed())
        return (1, queue)

    def drop_channel(self, req_id):
        if self._feed is not None:
            self._feed.cancel()
            self._feed = None

    async def forget_once(self, subscription_id):
        self.requests.append({"forget": subscription_id})


def setup_db(tmp_path):
    conn = connect(str(tmp_path / "executor.sqlite"))
    from engine.execution.executor import install_intent_schema
    install_intent_schema(conn)
    conn.execute("INSERT INTO signals (symbol, epoch, regime, indicators) VALUES (?, ?, ?, ?)",
                 ("R_100", 123, "trend", "{}"))
    signal_id = conn.execute("SELECT id FROM signals").fetchone()[0]
    conn.execute("INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons)"
                 " VALUES (?, 'CALL', 0.9, 120, 1, 0.5, '[]')", (signal_id,))
    decision_id = conn.execute("SELECT id FROM decisions").fetchone()[0]
    conn.execute("INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale)"
                 " VALUES (?, 'agent-a', 1, 0.8, 'ok')", (signal_id,))
    conn.commit()
    decision = Decision(Candidate(SignalSet("R_100", 123, regime=Regime.TREND),
                                  Direction.CALL, 0.9, 120),
                       [Vote("agent-a", True, 0.8, "ok")], True, 0.5)
    return conn, decision, decision_id


@pytest.mark.asyncio
async def test_execute_persists_contract_and_exact_buy_values(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    order = await Executor(client, conn).execute(decision)
    row = conn.execute("SELECT contract_id, buy_price, epoch_open, status FROM orders").fetchone()
    assert (order.contract_id, order.buy_price, order.epoch_open) == (77, 0.5, 1700000001)
    assert tuple(row) == (77, 0.5, 1700000001, "open")
    assert client.requests[0] == {"proposal": 1, "amount": 0.5, "basis": "stake",
                                  "contract_type": "CALL", "currency": "USD",
                                  "duration": 2, "duration_unit": "m", "symbol": "R_100",
                                  "subscribe": 0}


@pytest.mark.asyncio
async def test_wait_result_marks_win_and_updates_vote_score(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    executor = Executor(client, conn)
    order = await executor.execute(decision)
    client.contract_replies = [{"proposal_open_contract": {"contract_id": 77,
        "is_sold": 1, "profit": 0.4, "sell_time": 1700000121, "status": "won"}}]
    result = await executor.wait_result(order)
    assert result.won is True
    assert result.profit == 0.4
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "won"
    assert conn.execute("SELECT wins FROM agent_scores WHERE agent_name='agent-a'").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_recover_open_orders_reconciles_portfolio_after_restart(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    await Executor(client, conn).execute(decision)
    recovered = await Executor(client, conn).recover_open_orders()
    assert len(recovered) == 1
    assert recovered[0].contract_id == 77
    assert recovered[0].decision.candidate.signal.symbol == "R_100"
