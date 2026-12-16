"""10 bugs de qualidade, tema corrida no WebSocket (offline, sem rede).

1. close() falho/cancelado nao marcava dirty e _require_clean ignorava
   cleanup_pending: cliente meio-fechado voltava a ser utilizavel.
2. subscribe_ticks sem finally e com fila sem teto: consumidor que sai
   deixava a fila registrada acumulando ticks para sempre.
3. Rate limit do historico publico lia-e-dormia sem reservar o slot:
   chamadas concorrentes partiam juntas, violando 1 req/intervalo.
"""
import asyncio
import json
import time

import pytest

from engine.data.deriv_client import DerivClient, PublicDerivClient


class _State:
    def __init__(self, name):
        self.name = name


class _FakeWs:
    def __init__(self):
        self.state = _State("OPEN")  # close() nao confirma CLOSED

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_close_sem_confirmacao_marca_dirty_e_bloqueia_uso():
    c = DerivClient("ws://127.0.0.1:1", 1)
    ws = _FakeWs()
    reader = asyncio.create_task(asyncio.sleep(0))
    await reader
    c._ws, c._reader = ws, reader
    c._conn_gen = 1
    c._conns[1] = (ws, reader)
    with pytest.raises(RuntimeError):
        await c.close()
    assert c._dirty is True
    assert c._cleanup_pending == {1}
    with pytest.raises(RuntimeError):
        c._require_clean()
    # retry apos o socket confirmar: limpa dirty e libera
    ws.state = _State("CLOSED")
    await c.close()
    assert c._dirty is False and c._cleanup_pending == set()
    c._require_clean()


def test_require_clean_bloqueia_cleanup_pending_mesmo_sem_dirty():
    c = DerivClient("ws://127.0.0.1:1", 1)
    c._cleanup_pending.add(7)
    with pytest.raises(RuntimeError):
        c._require_clean()


@pytest.mark.asyncio
async def test_subscribe_ticks_saida_do_consumidor_remove_fila_limitada():
    c = DerivClient("ws://127.0.0.1:1", 1)

    async def fake_call(req):
        return {"ok": 1}

    c.call = fake_call
    gen = c.subscribe_ticks("R_100")
    task = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0.05)
    assert c._tick_queues["R_100"].maxsize == 256
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await gen.aclose()
    assert "R_100" not in c._tick_queues
    assert "R_100" not in c._tick_gen


@pytest.mark.asyncio
async def test_fila_de_ticks_cheia_gera_disconnect_explicito():
    c = DerivClient("ws://127.0.0.1:1", 1)
    queue = asyncio.Queue(maxsize=1)
    queue.put_nowait({"symbol": "R_100", "epoch": 1, "quote": 1.0, "pip_size": 2})
    c._tick_queues["R_100"] = queue
    c._conn_gen = 1
    c._tick_gen["R_100"] = 1

    class FakeWs:
        def __aiter__(self):
            async def gen():
                yield json.dumps({"msg_type": "tick", "tick": {
                    "symbol": "R_100", "epoch": 2, "quote": 1.0, "pip_size": 2}})
            return gen()

    await c._read_loop(FakeWs(), 1)
    msgs = []
    while not queue.empty():
        msgs.append(queue.get_nowait())
    assert any("error" in m for m in msgs)  # Disconnect explicito, sem perda muda


@pytest.mark.asyncio
async def test_historico_publico_concorrente_respeita_intervalo():
    c = PublicDerivClient()
    starts = []

    async def fake_public(req):
        starts.append(time.monotonic())
        return {"candles": [{"epoch": 1000, "open": 1, "high": 1,
                             "low": 1, "close": 1}]}

    c._public_call = fake_public
    c._history_min_interval = 0.3
    c._history_last_call = time.monotonic()
    await asyncio.gather(c.get_ticks_history("R_100", 60, 1),
                         c.get_ticks_history("R_100", 60, 1))
    assert len(starts) == 2
    assert starts[1] - starts[0] >= 0.25


@pytest.mark.asyncio
async def test_historico_publico_paginas_respeitam_intervalo():
    c = PublicDerivClient()
    starts = []
    pages = [
        [{"epoch": 10000 - i, "open": 1, "high": 1, "low": 1, "close": 1}
         for i in range(5000)],
        [{"epoch": 4000, "open": 1, "high": 1, "low": 1, "close": 1}],
    ]

    async def fake_public(req):
        starts.append(time.monotonic())
        return {"candles": pages[len(starts) - 1]}

    c._public_call = fake_public
    c._history_min_interval = 0.25
    c._history_last_call = 0.0
    out = await c.get_ticks_history("R_100", 60, 5001)
    assert len(out) == 5001
    assert starts[1] - starts[0] >= 0.2
