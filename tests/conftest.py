"""Servidor falso da Deriv para os testes. Completo: as tarefas NÃO alteram este arquivo.

Imita o protocolo oficial (ver references/deriv-api.md):
- {"ticks": S, "subscribe": 1}  -> primeiro tick + assinatura, depois mais 4 ticks
- {"ticks_history": S, "style": "candles", ...} -> lista de candles
- {"authorize": TOKEN}          -> resposta com is_virtual = 1 (conta demo)
- {"ping": 1}                   -> {"ping": "pong"}
Toda resposta carrega echo_req, msg_type e req_id, como a API real.
"""
from __future__ import annotations

import asyncio
import json

import pytest
import websockets


def _reply(request: dict, msg_type: str, payload: dict) -> str:
    resp = {"echo_req": request, "msg_type": msg_type, **payload}
    if "req_id" in request:
        resp["req_id"] = request["req_id"]
    return json.dumps(resp)


def _tick(symbol: str, epoch: int, quote: float) -> dict:
    return {
        "ask": quote + 0.001,
        "bid": quote - 0.001,
        "epoch": epoch,
        "id": "fake-subscription-id",
        "pip_size": 0.001,
        "quote": quote,
        "symbol": symbol,
    }


async def _handler(websocket) -> None:
    tick_counts: dict[str, int] = {}
    async for raw in websocket:
        request = json.loads(raw)
        if "ping" in request:
            await websocket.send(_reply(request, "ping", {"ping": "pong"}))
        elif "authorize" in request:
            await websocket.send(_reply(request, "authorize", {
                "authorize": {
                    "balance": 10000.0,
                    "currency": "USD",
                    "is_virtual": 1,
                    "loginid": "VRTC0000000",
                }
            }))
        elif "ticks" in request:
            symbol = request["ticks"]
            tick_counts[symbol] = 0
            for i in range(5):
                await websocket.send(_reply(
                    {**request, "req_id": request.get("req_id", 1)},
                    "tick",
                    {"tick": _tick(symbol, 1_760_000_000 + i, 100.0 + i * 0.01)},
                ))
                tick_counts[symbol] += 1
                await asyncio.sleep(0.01)
        elif "ticks_history" in request:
            count = int(request.get("count", 3))
            gran = int(request.get("granularity", 300))
            candles = [
                {
                    "open": 100.0 + i,
                    "high": 100.5 + i,
                    "low": 99.5 + i,
                    "close": 100.2 + i,
                    "epoch": 1_760_000_000 - (count - i) * gran,
                }
                for i in range(count)
            ]
            await websocket.send(_reply(request, "candles", {"candles": candles}))
        else:
            await websocket.send(_reply(request, "error", {
                "error": {"code": "InputValidationFailed", "message": "chamada desconhecida no servidor falso"}
            }))


@pytest.fixture
async def fake_deriv_url():
    """Sobe o servidor falso e devolve a URL base (ws://127.0.0.1:PORTA/websockets/v3)."""
    async with websockets.serve(_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield f"ws://127.0.0.1:{port}/websockets/v3"


# v22l (decisão registrada): bloqueio de socket EXTERNO opt-in para a
# suite — ativado so com PYTEST_BLOCK_EXTERNAL_SOCKET=1 no ambiente.
# Qualquer connect TCP para fora de loopback falha na hora
# (BlockedExternalSocket); loopback (127.0.0.1/::1/localhost) e
# AF_UNIX seguem livres (servidor falso de websocket da conftest).
# Default OFF: sem a env, comportamento byte-identico ao legado.
import os as _os
import socket as _socket

import pytest as _pytest


class BlockedExternalSocket(RuntimeError):
    pass


@_pytest.fixture(autouse=True)
def _block_external_sockets(monkeypatch):
    if _os.environ.get('PYTEST_BLOCK_EXTERNAL_SOCKET') != '1':
        return
    real_connect = _socket.socket.connect
    real_connect_ex = _socket.socket.connect_ex

    def _host_de(address):
        if isinstance(address, tuple) and address:
            return str(address[0])
        return None  # AF_UNIX (path str): livre

    def _checar(address):
        host = _host_de(address)
        if host is None:
            return
        if host in ('127.0.0.1', '::1', 'localhost'):
            return
        raise BlockedExternalSocket(
            'socket externo bloqueado na suite (host: %s)' % host)

    def connect(self, address):
        _checar(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        _checar(address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(_socket.socket, 'connect', connect)
    monkeypatch.setattr(_socket.socket, 'connect_ex', connect_ex)
