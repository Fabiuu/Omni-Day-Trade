"""The offline probe must see BUY even when ClientConnection.send isn't called."""
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.client import ClientConnection

from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from tests._offline_buy_wire_probe import install_buy_frame_probe
from tests.test_deriv_demo_write_boundary import frames, socket


@pytest.mark.asyncio
async def test_probe_captures_buy_between_unknown_persistence_and_wire_write(monkeypatch):
    ws = socket()
    boundary = StopWriteBoundary()
    events = []
    raw_send = AsyncMock(side_effect=AssertionError('unexpected high-level send'))
    monkeypatch.setattr(ClientConnection, 'send', raw_send)
    transport_write = ws.transport.write

    def write(data):
        events.append('wire')
        transport_write(data)

    def persist_unknown():
        events.append('unknown')
        return True

    monkeypatch.setattr(ws.transport, 'write', write)
    install_buy_frame_probe(monkeypatch, events.append, now_ns=lambda: 42)
    # A frame without a BUY doesn't create a measurement.
    ws.protocol.send_text(b'{"time":1}')
    ws.protocol.data_to_send()
    assert not events
    text = '{"buy":"p-fixture","price":1,"req_id":1}'
    assert await boundary.write_once(
        ws=ws, text=text, final_guard=lambda: True, persist_unknown=persist_unknown,
    ) == 'written_unreconciled'
    assert events == ['unknown', 42, 'wire']
    assert [event.data for event in frames(ws)] == [text.encode()]
    raw_send.assert_not_awaited()
