"""DerivClient com socket REAL local (offline): EOF normal, erro e fechamento
avisam TODOS os canais; nenhum consumidor fica pendurado em queue.get.
Cobre o bug: _read_loop terminava em fechamento normal sem notificar filas."""
import asyncio
import json

import pytest
import pytest_asyncio
import websockets

from engine.data.deriv_client import DerivClient, DerivError


@pytest_asyncio.fixture
async def server():
    state = {"conn": None, "received": []}

    async def handler(ws):
        state["conn"] = ws
        try:
            async for raw in ws:
                req = json.loads(raw)
                state["received"].append(req)
                # ACK de call(): tudo com req_id, exceto canais persistentes
                # (proposal_open_contract) e pedidos marcados no_ack.
                if "proposal_open_contract" not in req and "no_ack" not in req:
                    await ws.send(json.dumps({"req_id": req.get("req_id"), "echo": 1}))
        except websockets.ConnectionClosed:
            pass

    srv = await websockets.serve(handler, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    yield state, f"ws://127.0.0.1:{port}"
    srv.close()
    await srv.wait_closed()


@pytest.mark.asyncio
async def test_eof_normal_avisa_canal_e_nao_pendura(server):
    state, url = server
    client = DerivClient(url, 1234, None)
    await client.connect()
    req_id, queue = await client.subscribe_channel(
        {"proposal_open_contract": 1, "contract_id": 42, "subscribe": 1})
    await state["conn"].close()  # fechamento NORMAL: async for termina sem exceção
    msg = await asyncio.wait_for(queue.get(), timeout=2)
    assert msg["error"]["code"] == "Disconnect"
    await client.close()


@pytest.mark.asyncio
async def test_eof_normal_avisa_ticks_e_iterador_termina(server):
    state, url = server
    client = DerivClient(url, 1234, None)
    await client.connect()
    gen = client.subscribe_ticks("R_100").__aiter__()
    first = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0.1)
    await state["conn"].close()
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(first, timeout=2)
    await client.close()


@pytest.mark.asyncio
async def test_eof_avisa_call_pendente(server):
    state, url = server
    client = DerivClient(url, 1234, None)
    await client.connect()

    # call() cujo pedido o servidor não ACKia: pending fica aberto
    pending = asyncio.ensure_future(client.call({"no_ack": 1}))
    await asyncio.sleep(0.05)
    await state["conn"].close()
    with pytest.raises(DerivError):
        await asyncio.wait_for(pending, timeout=2)
    await client.close()


@pytest.mark.asyncio
async def test_subscribe_channel_limpa_mapa_quando_envio_falha(server):
    state, url = server
    client = DerivClient(url, 1234, None)
    await client.connect()
    await state["conn"].close()
    await asyncio.sleep(0.1)
    with pytest.raises(Exception):
        await client.subscribe_channel({"proposal_open_contract": 1, "contract_id": 1})
    assert client._sub_queues == {}  # canal órfão não fica no mapa
    await client.close()


@pytest.mark.asyncio
async def test_fila_de_canal_e_limitada(server):
    _state, url = server
    client = DerivClient(url, 1234, None)
    await client.connect()
    _req_id, queue = await client.subscribe_channel(
        {"proposal_open_contract": 1, "contract_id": 7, "subscribe": 1})
    assert queue.maxsize == 256
    await client.close()
