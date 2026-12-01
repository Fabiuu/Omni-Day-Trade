"""Mocks only: no broker credentials, orders, external socket or host process."""
import asyncio
from datetime import datetime, timezone
import json
import sqlite3
from types import SimpleNamespace
import pytest
from engine.data.deriv_client import DerivClient, DerivError
from engine.deriv import reconexao
from engine.jobs.forex_context_demo import run_context_demo
from engine.jobs.forex_demo_host import DisabledOrders
from test_ff_calendar import runtime
from test_forex_demo_host import fixture


@pytest.mark.asyncio
async def test_news_blocks_before_agents_and_orders(tmp_path, monkeypatch):
    calendar, clock, http = runtime()
    agents, client, original = fixture()
    def packet(symbol):
        value = original(symbol)
        value['timing'] = dict(next_entry_ms=int(clock.utc*1000)+900000,
                               candle_asof_ms=int(clock.utc*1000))
        return value
    async def forbidden(*args, **kwargs):
        raise AssertionError('order path reached under news block')
    monkeypatch.setattr(DisabledOrders, 'execute', forbidden)
    result = await run_context_demo(tmp_path, agents=agents, packet_provider=packet,
        roles_enabled=True, calendar_runtime=calendar, broker_status=lambda _: True,
        usd_context_provider=lambda: None,
        clock=lambda: datetime.fromtimestamp(clock.utc, timezone.utc),
        monotonic=lambda:100., code_hash='d'*40, payout_total_config='1.75')
    assert not result['execution_allowed'] and client.calls == [] and len(http.calls)==1
    with sqlite3.connect(result['db_path']) as con:
        readings = [json.loads(p) for p, in con.execute("SELECT payload FROM journal WHERE kind='forex_context_readings'")]
        holds = [json.loads(p) for p, in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
    assert len(readings)==len(holds)==3
    assert all(p['readings']['entry_timer']['reason_code']=='high_impact_news'
               and p['readings']['entry_timer']['block_new_entries'] for p in readings)
    assert all(p['reason']=='tokei_blocked' and not p['execution_allowed'] for p in holds)


class FakeSocket:
    def __init__(self):
        self.state = SimpleNamespace(name='OPEN')
        self.sent = []
        self.closed = asyncio.Event()
    def __aiter__(self):
        return self
    async def __anext__(self):
        await self.closed.wait()
        raise StopAsyncIteration
    async def send(self, value):
        self.sent.append(json.loads(value))
    async def close(self):
        self.state.name='CLOSED'
        self.closed.set()


@pytest.mark.asyncio
async def test_reconnect_automatic_reauth_boundary(tmp_path, monkeypatch):
    sockets, attempts, sleeps = [], [], []
    async def connect(url):
        assert url.startswith('ws://offline.invalid')
        sock=FakeSocket(); sockets.append(sock); return sock
    monkeypatch.setattr('engine.data.deriv_client.websockets.connect', connect)
    async def sleep(delay):
        sleeps.append(delay)
    monkeypatch.setattr(reconexao.asyncio, 'sleep', sleep)
    client=DerivClient('ws://offline.invalid', 1234, 'fixture-not-secret')
    async def auth_response(req):
        assert set(req)=={'authorize'}
        return {'authorize':dict(is_virtual=1, loginid='VRTC_FIXTURE', currency='USD')}
    monkeypatch.setattr(client, 'call', auth_response)
    async def cycle():
        await client.connect()
        assert client.auth_state() is None and client.readiness_state()['authorized'] is False
        await client.authorize()
        assert client.auth_state() is not None
        attempts.append(client.epoch)
        if len(attempts)==1:
            await sockets[-1].close()
            raise ConnectionError('simulated disconnect')
        return 'mock_stream_recovered'
    try:
        result=await reconexao.run_with_reconnect(str(tmp_path/'reconnect.sqlite'), 'acceptance_mock', cycle,
            reconexao.ReconnectPolicy(base_delay=1, max_delay=2, max_attempts=3, jitter='none'))
        assert result=='mock_stream_recovered' and len(attempts)==2 and attempts[1]>attempts[0]
        assert sleeps==[1] and sockets[0].state.name=='CLOSED'
        assert all(socket.sent==[] for socket in sockets)
        assert reconexao.ReconnectState(str(tmp_path/'reconnect.sqlite'), 'acceptance_mock').load()['healthy']
    finally:
        await client.close()
    assert all(s.state.name=='CLOSED' for s in sockets) and not client._conns


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['fatal', 'stop', 'exhausted'])
async def test_reconnect_terminal_and_stop(tmp_path, monkeypatch, failure):
    calls, sleeps=[], []
    async def sleep(delay): sleeps.append(delay)
    monkeypatch.setattr(reconexao.asyncio, 'sleep', sleep)
    async def cycle():
        calls.append(1)
        if failure=='stop': raise asyncio.CancelledError()
        if failure=='fatal': raise DerivError('AuthorizationError', 'mock refusal')
        raise ConnectionError('mock unavailable')
    error=asyncio.CancelledError if failure=='stop' else (DerivError if failure=='fatal' else ConnectionError)
    with pytest.raises(error):
        await reconexao.run_with_reconnect(str(tmp_path/'state.sqlite'), 'mock', cycle,
            reconexao.ReconnectPolicy(base_delay=1,max_delay=2,max_attempts=2,jitter='none'))
    assert len(calls)==(2 if failure=='exhausted' else 1)
    assert sleeps==([1] if failure=='exhausted' else [])
