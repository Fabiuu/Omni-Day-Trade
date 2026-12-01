"""wait_result: 1 subscribe + 1 forget por contract_id; profit 0 nunca inventado."""
import asyncio

import pytest

from engine.data.deriv_client import DerivError
from engine.execution.executor import Executor
from tests.test_09_executor import FakeClient, setup_db


def poc(**over):
    # Envelope REAL da Deriv: subscription.id no topo da mensagem,
    # NÃO dentro de proposal_open_contract.
    base = {"msg_type": "proposal_open_contract",
            "subscription": {"id": "sub-1"},
            "proposal_open_contract": {"contract_id": 77, "is_sold": 0, "status": "open"}}
    base["proposal_open_contract"].update(over)
    return base


@pytest.mark.asyncio
async def test_um_subscribe_um_forget_em_multiplos_updates(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    executor = Executor(client, conn)
    order = await executor.execute(decision)
    client.contract_replies = [
        poc(), poc(),
        poc(is_sold=1, status="won", profit=0.4, sell_time=1700000121),
    ]
    result = await executor.wait_result(order)
    assert result.won is True and result.profit == 0.4
    subscribes = [r for r in client.requests if "proposal_open_contract" in r]
    forgets = [r for r in client.requests if "forget" in r]
    assert len(subscribes) == 1 and subscribes[0]["subscribe"] == 1
    assert forgets == [{"forget": "sub-1"}]


@pytest.mark.asyncio
async def test_terminal_sem_profit_nunca_inventa_zero(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    executor = Executor(client, conn)
    order = await executor.execute(decision)
    client.contract_replies = [poc(is_sold=1, status="won", sell_time=1700000121)]
    with pytest.raises(DerivError) as exc:
        await executor.wait_result(order)
    assert exc.value.code == "MissingProfit"
    # forget aconteceu mesmo assim; resultado não foi gravado como 0
    assert any("forget" in r for r in client.requests)


@pytest.mark.asyncio
async def test_erro_do_canal_nao_reassine_nem_repete_buy(tmp_path):
    conn, decision, _ = setup_db(tmp_path)
    client = FakeClient()
    executor = Executor(client, conn)
    order = await executor.execute(decision)
    buys = len([r for r in client.requests if "buy" in r])
    client.contract_replies = []

    async def boom_feed():
        queue = asyncio.Queue()
        await queue.put({"error": {"code": "Disconnect", "message": ""}})
        return queue

    async def subscribe_channel(request):
        client.requests.append(request)
        return (9, await boom_feed())

    client.subscribe_channel = subscribe_channel
    with pytest.raises(DerivError) as exc:
        await executor.wait_result(order)
    assert exc.value.code == "Disconnect"
    assert len([r for r in client.requests if "buy" in r]) == buys  # sem buy novo
    subscribes = [r for r in client.requests if "proposal_open_contract" in r]
    assert len(subscribes) == 1  # sem reassinatura
