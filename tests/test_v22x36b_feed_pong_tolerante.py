"""v22x36b (decisão registrada): na regra DEMO 96, perder borda e bug.
Ausencia de pong SOZINHA nao fecha a entrada: no maximo ping/
reconexao em paralelo. O gate so bloqueia com tick velho (>10s) ou
conta nao-demo. A conexao tolerante (caminho --feed-reconnect-infinito)
implementa: pong timeout + tick fresco = segue viva pingando; tick
velho ou ausente = falha 1011 normal p/ o supervisor reconectar."""
import asyncio
import contextlib
import logging
from types import SimpleNamespace

import pytest

from scripts.aceite_1_live_demo import (
    _conta_pingpong_connection_class, _conta_tolerante_connection_class,
    _connect_contando, _connect_tolerante)


def _instancia(cls, idade_fn=None):
    c = cls.__new__(cls)
    c.ping_interval = 0.02
    c.ping_timeout = 0.01
    c.pong_ausente_tolerado = 0
    c.logger = logging.getLogger('teste-tolerante')
    falhas = []

    @contextlib.asynccontextmanager
    async def _send_ctx():
        yield

    c.send_context = _send_ctx
    c.protocol = SimpleNamespace(
        fail=lambda code, reason: falhas.append((int(code), reason)))
    c._falhas = falhas

    async def _ping_sem_pong():
        return asyncio.get_running_loop().create_future()  # nunca resolve

    c.ping = _ping_sem_pong
    return c


def test_pong_ausente_tick_fresco_nao_derruba():
    async def _vai():
        cls = _conta_tolerante_connection_class(lambda: 2.0)
        c = _instancia(cls)
        tarefa = asyncio.ensure_future(c.keepalive())
        await asyncio.sleep(0.20)  # ~6 ciclos de ping/timeout
        tarefa.cancel()
        try:
            await tarefa
        except asyncio.CancelledError:
            pass
        return c
    c = asyncio.run(_vai())
    # seguiu viva: NENHUMA falha 1011 e a tolerancia foi contada
    assert c._falhas == []
    assert c.pong_ausente_tolerado >= 3


def test_pong_ausente_tick_velho_derruba():
    async def _vai():
        cls = _conta_tolerante_connection_class(lambda: 99.0)
        c = _instancia(cls)
        await c.keepalive()
        return c
    c = asyncio.run(_vai())
    assert c._falhas == [(1011, 'keepalive ping timeout')]
    assert c.pong_ausente_tolerado == 0


def test_pong_ausente_sem_tick_derruba():
    async def _vai():
        cls = _conta_tolerante_connection_class(lambda: None)
        c = _instancia(cls)
        await c.keepalive()
        return c
    c = asyncio.run(_vai())
    assert c._falhas == [(1011, 'keepalive ping timeout')]


def test_tick_no_limite_10s_ainda_tolera():
    async def _vai():
        cls = _conta_tolerante_connection_class(lambda: 10.0)
        c = _instancia(cls)
        tarefa = asyncio.ensure_future(c.keepalive())
        await asyncio.sleep(0.08)
        tarefa.cancel()
        try:
            await tarefa
        except asyncio.CancelledError:
            pass
        return c
    c = asyncio.run(_vai())
    assert c._falhas == []
    assert c.pong_ausente_tolerado >= 1


def test_tick_acima_do_limite_derruba():
    async def _vai():
        cls = _conta_tolerante_connection_class(lambda: 10.5)
        c = _instancia(cls)
        await c.keepalive()
        return c
    c = asyncio.run(_vai())
    assert c._falhas == [(1011, 'keepalive ping timeout')]


def test_tolerante_herda_contadora_e_factory_fecha_feeds():
    feeds = {'frxEURUSD': SimpleNamespace(last_mono=90.0)}
    conn = _connect_tolerante(feeds, monotonic=lambda: 95.0)
    cls = conn.keywords['create_connection']
    # mesma familia da contadora (pino f9t): ping() contado
    assert issubclass(cls, _conta_pingpong_connection_class())
    # idade do tick calculada dos feeds: 95-90=5s (fresco)
    assert cls is not _conta_pingpong_connection_class()
    # a contadora legada segue intocada (wiring do pino f9t)
    legado = _connect_contando()
    assert (legado.keywords['create_connection']
            is _conta_pingpong_connection_class())
