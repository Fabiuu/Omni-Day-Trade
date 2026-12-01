"""Driver v22m acceptance. Offline transports, actual runner/session/kernel/SQLite.
No live network, credentials, inference or broker orders. Do not edit after pin.
"""
import asyncio
import json
import socket
import sqlite3
from types import SimpleNamespace

import pytest
import scripts.aceite_1_live_demo as runner
from engine.deriv.reconexao import ReconnectPolicy
from engine.data.deriv_demo_readonly import DemoReadOnlyError
from test_deriv_new_demo_readonly import Harness, Socket
from test_forex_demo_dispatch_kernel import setup as kernel_setup, buy
from test_forex_decision_evidence import NOW


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    def deny(*a, **kw):
        raise AssertionError('Driver acceptance forbids network')
    monkeypatch.setattr(socket.socket, 'connect', deny)
    monkeypatch.setattr(socket.socket, 'connect_ex', deny)
    monkeypatch.setattr(socket, 'create_connection', deny)


def policy():
    return ReconnectPolicy(base_delay=1, max_delay=4,
                           max_attempts=3, jitter='none')


class BrokerHarness(Harness):
    """Only provider transport is replaced; session auth/parsing stays real."""
    def __init__(self):
        super().__init__()
        self.portfolio = []
        self.poc = {}
        self.mutation = None

    def socket(self, url):
        assert url == self.url
        owner = self
        class ReadSocket(Socket):
            async def recv(self):
                req = self.sent[-1]
                if 'portfolio' in req:
                    kind = 'portfolio'
                    value = {'contracts': owner.portfolio}
                elif 'proposal_open_contract' in req:
                    kind = 'proposal_open_contract'
                    cid = req['contract_id']
                    value = owner.poc.get(cid, {
                        'contract_id': cid, 'status': 'open', 'is_sold': 0})
                else:
                    return await super().recv()
                obj = dict(req_id=req['req_id'], msg_type=kind,
                           echo_req=req, **{kind: value})
                if owner.mutation:
                    owner.mutation(obj)
                return json.dumps(obj)
        class Context:
            async def __aenter__(self):
                owner.opened += 1
                self.ws = ReadSocket(owner)
                owner.sockets.append(self.ws)
                return self.ws
            async def __aexit__(self, *a):
                owner.closed += 1
                self.ws.state.name = 'CLOSED'
        return Context()


def requests(h, kind):
    return [r for ws in h.sockets for r in ws.sent if kind in r]


@pytest.mark.asyncio
async def test_01_real_session_reauth_renews_token_rest_otp_socket():
    h = BrokerHarness()
    s = h.adapter()
    try:
        await s.connect_and_verify()
        await s.balance()
        h.sockets[-1].state.name = 'CLOSED'
        with pytest.raises(DemoReadOnlyError):
            await s.balance()
        await runner._session_reconnect(s, policy=policy(),
                                         sleep=asyncio.sleep)
        assert (await s.balance())['balance'] == '10000'
        assert len(h.tokens) == h.opened == 2
        assert h.tokens[0] != h.tokens[1]
        assert [m for m, _ in h.rest] == ['GET', 'POST', 'GET', 'POST']
        assert h.sockets[0].state.name == 'CLOSED'
        assert not requests(h, 'buy')
    finally:
        await s.close()


@pytest.mark.asyncio
async def test_02_buy_frame_in_flight_kept_once_reconcile_open_keeps_exposure(tmp_path):
    con, ctx, binding, ref, ws, boundary, args, kernel = await kernel_setup(tmp_path)
    h = BrokerHarness()
    s = h.adapter()
    try:
        await kernel.dispatch_once()
        kernel.record_buy_receipt(buy(804))
        before = list(con.execute('SELECT * FROM order_intents'))
        h.portfolio = [{'contract_id': 804}]
        await s.connect_and_verify()
        h.sockets[-1].state.name = 'CLOSED'
        await runner._session_reconnect(s, policy=policy())
        diag = {}
        assert await runner._post_reconnect_gate(con, s, diag=diag) == 'ok'
        assert len(requests(h, 'portfolio')) == 1
        assert [r['contract_id'] for r in requests(h, 'proposal_open_contract')] == [804]
        assert diag['gate_in_flight'] == diag['gate_broker_open'] == 1
        assert list(con.execute('SELECT * FROM order_intents')) == before
        assert con.execute('SELECT state,contract_id FROM order_intents').fetchone() == ('bought_unrecorded', 804)
        with pytest.raises(ValueError, match='already_consumed'):
            await kernel.dispatch_once()
        assert len(ws.transport.sent) == 1
        assert not requests(h, 'buy')
    finally:
        await s.close()
        con.close()


@pytest.mark.asyncio
async def test_03_drain_cancel_unknown_cannot_be_forgotten_by_empty_portfolio(tmp_path):
    con, ctx, binding, ref, ws, boundary, args, kernel = await kernel_setup(tmp_path)
    ws.paused = True
    task = asyncio.create_task(kernel.dispatch_once())
    await asyncio.sleep(0)
    assert len(ws.transport.sent) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    h = BrokerHarness()
    s = h.adapter()
    try:
        await s.connect_and_verify()
        assert await runner._post_reconnect_gate(con, s, diag={}) == 'diverged'
        assert con.execute('SELECT state,contract_id FROM order_intents').fetchone() == ('unknown', None)
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert len(ws.transport.sent) == 1
    finally:
        await s.close()
        con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['foreign', 'missing', 'wrong_poc_id',
                                   'sold', 'contradictory', 'malformed_portfolio'])
async def test_04_broker_memory_mismatch_never_ok_or_mutates_ledger(tmp_path, change):
    con, ctx, binding, ref, ws, boundary, args, kernel = await kernel_setup(tmp_path)
    await kernel.dispatch_once()
    kernel.record_buy_receipt(buy(804))
    before = list(con.execute('SELECT * FROM order_intents'))
    h = BrokerHarness()
    h.portfolio = [{'contract_id': 804}]
    h.poc[804] = {'contract_id': 804, 'status': 'open', 'is_sold': 0}
    if change == 'foreign':
        h.portfolio.append({'contract_id': 999})
    elif change == 'missing':
        h.portfolio = []
    elif change == 'wrong_poc_id':
        h.poc[804]['contract_id'] = 999
    elif change == 'sold':
        h.poc[804].update(status='sold', is_sold=1)
    elif change == 'contradictory':
        h.poc[804].update(status='sold', is_sold=0)
    else:
        h.portfolio = [{'contract_id': 'not-an-integer'}]
    s = h.adapter()
    try:
        await s.connect_and_verify()
        assert await runner._post_reconnect_gate(con, s, diag={}) in ('diverged', 'failed')
        assert list(con.execute('SELECT * FROM order_intents')) == before
        assert len(ws.transport.sent) == 1
        assert not requests(h, 'buy')
    finally:
        await s.close()
        con.close()


@pytest.mark.asyncio
async def test_05_no_exposure_portfolio_always_poc_never_and_next_read_normal(tmp_path):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE order_intents(state TEXT,contract_id INTEGER)')
    h = BrokerHarness()
    s = h.adapter()
    try:
        await s.connect_and_verify()
        await runner._session_reconnect(s, policy=policy())
        assert await runner._post_reconnect_gate(con, s) == 'ok'
        assert len(requests(h, 'portfolio')) == 1
        assert not requests(h, 'proposal_open_contract')
        assert (await s.proposal(symbol='frxEURUSD', direction='CALL'))['can_buy'] is False
        assert not requests(h, 'buy')
    finally:
        await s.close()
        con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('wrapped', [False, True])
async def test_06_pure_or_wrapped_cancel_never_retries(wrapped):
    calls = []
    async def pump(feeds, stop, **kw):
        calls.append(1)
        if wrapped:
            try:
                raise asyncio.CancelledError()
            except asyncio.CancelledError as exc:
                raise RuntimeError('offline cleanup cancellation') from exc
        raise asyncio.CancelledError()
    with pytest.raises((asyncio.CancelledError, RuntimeError)):
        await runner._feed_pump_supervised({}, {'stop': False}, pump=pump,
                                          policy=policy())
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_07_three_attempts_exhaust_original_error_two_backoffs():
    errors = [ConnectionError('offline attempt %d' % i) for i in range(3)]
    calls, delays = [], []
    async def pump(feeds, stop, **kw):
        calls.append(1)
        raise errors[len(calls)-1]
    async def sleep(delay):
        delays.append(delay)
    with pytest.raises(ConnectionError) as info:
        await runner._feed_pump_supervised({}, {'stop': False}, pump=pump,
                                          policy=policy(), sleep=sleep)
    assert info.value is errors[-1]
    assert len(calls) == 3 and delays == [1, 2]


@pytest.mark.asyncio
async def test_08_stop_during_backoff_forbids_another_connect():
    stop = {'stop': False}
    calls = []
    async def pump(feeds, sf, **kw):
        calls.append(1)
        raise ConnectionError('offline link')
    async def sleep(delay):
        stop['stop'] = True
    try:
        await runner._feed_pump_supervised({}, stop, pump=pump,
                                          policy=policy(), sleep=sleep)
    except ConnectionError:
        pass
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_09_keepalive_3_5_passed_to_actual_pump_connect():
    seen = {}
    def connect(url, **kw):
        seen.update(kw)
        raise ConnectionError('offline dial')
    with pytest.raises(ConnectionError):
        await runner._feed_pump({}, {'stop': False}, connect=connect,
                                ping_interval=runner.FEED_PING_INTERVAL_S,
                                ping_timeout=runner.FEED_PING_TIMEOUT_S)
    assert (seen['ping_interval'], seen['ping_timeout']) == (3, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize('diverged', [False, True])
async def test_10_runner_real_session_drop_reauth_gate_before_next_cycle(tmp_path, monkeypatch, capsys, diverged):
    """Actual run(), session parsing and public seams. No fake recovery logic."""
    import test_aceite1_fixes_driver as fixes
    import test_aceite1_live_dry_run as dry
    holder, clock = {}, {'t': 1000738.5}
    kw = fixes._integration_kwargs(tmp_path, monkeypatch, holder, clock, False)
    kw['monotonic'] = lambda: clock['t']
    kw['argv'] += ['--feed-reconnect', 'on', '--v20-smoke']
    base = kw['session_factory']
    events = []
    def factory(args):
        s = base(args)
        connect, proposal = s.connect_and_verify, s.proposal
        async def verify():
            events.append('reauth')
            return await connect()
        dropped = False
        async def quote(**q):
            nonlocal dropped
            if not dropped:
                dropped = True
                events.append('drop')
                holder['ws'].protocol.state = __import__('websockets.protocol', fromlist=['CLOSED']).CLOSED
                raise DemoReadOnlyError()
            events.append('next_quote')
            assert events.count('reauth') >= 2, events
            assert 'gate' in events, events
            return await proposal(**q)
        s.connect_and_verify, s.proposal = verify, quote
        return s
    kw['session_factory'] = factory
    real_gate = runner._post_reconnect_gate
    async def gate(conn, session, **opts):
        events.append('gate')
        return await real_gate(conn, session, **opts)
    monkeypatch.setattr(runner, '_post_reconnect_gate', gate)
    stop = {'stop': False}
    async def serve():
        from websockets.server import ServerProtocol
        from websockets.protocol import OPEN
        states = {}
        while not stop['stop']:
            ws = holder.get('ws')
            if ws is None:
                await asyncio.sleep(0)
                continue
            if id(ws) not in states:
                states[id(ws)] = [ServerProtocol(state=OPEN), 0]
            server, consumed = states[id(ws)]
            while consumed < len(ws.transport.sent):
                server.receive_data(ws.transport.sent[consumed])
                consumed += 1
            states[id(ws)][1] = consumed
            for ev in server.events_received():
                if not isinstance(getattr(ev, 'data', None), (str, bytes)):
                    continue
                req = json.loads(ev.data)
                if 'balance' in req:
                    kind, value = 'balance', {'balance': 10000, 'currency': 'USD'}
                elif 'proposal' in req:
                    kind, value = 'proposal', {'id': 'p1', 'ask_price': 1, 'payout': 1.9}
                elif 'portfolio' in req:
                    kind = 'portfolio'
                    value = {'contracts': [{'contract_id': 999}] if diverged else []}
                else:
                    raise AssertionError('unexpected transport request: '+str(sorted(req)))
                reply = dict(req_id=req['req_id'], msg_type=kind, echo_req=req,
                             **{kind: value})
                outbound = ServerProtocol(state=OPEN)
                outbound.send_text(json.dumps(reply).encode())
                for chunk in outbound.data_to_send():
                    ws.data_received(chunk)
            await asyncio.sleep(0)
    responder = asyncio.create_task(serve())
    try:
        await asyncio.wait_for(runner.run(**kw), 8)
    finally:
        stop['stop'] = True
        responder.cancel()
        await asyncio.gather(responder, return_exceptions=True)
    assert events.count('reauth') >= 2, events
    assert events.index('drop') < events.index('gate'), events
    output = capsys.readouterr().out
    if diverged:
        assert 'next_quote' not in events, events
        lines = [json.loads(x) for x in (tmp_path/'work'/'cycle-log.jsonl').read_text().splitlines()]
        alerts = [x for x in lines if x.get('gate_reason') == 'reconnect_diverged']
        assert alerts and all(x.get('approved') is False for x in alerts)
        assert 'manual_review' in output
    else:
        assert 'next_quote' in events, events
        assert 'v20_smoke_done' in output
    con = sqlite3.connect(tmp_path/'a.sqlite')
    try:
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 0
    finally:
        con.close()


@pytest.mark.asyncio
async def test_11_runner_exhaustion_is_exit6_not_silent_success(tmp_path, monkeypatch, capsys):
    import test_aceite1_fixes_driver as fixes
    import test_aceite1_live_dry_run as dry
    holder, clock = {}, {'t': 1000738.5}
    kw = fixes._integration_kwargs(tmp_path, monkeypatch, holder, clock, False)
    kw['monotonic'] = lambda: clock['t']
    kw['argv'] += ['--feed-reconnect', 'on', '--v20-smoke']
    attempts = []
    async def public_pump(feeds, stop, **opts):
        attempts.append(dict(opts))
        raise ConnectionError('offline persistent feed loss')
    monkeypatch.setattr(runner, '_feed_pump', public_pump)
    kw['feed_pump'] = public_pump
    # Inject only timing/policy, retaining the real supervisor body.
    supervised = runner._feed_pump_supervised
    async def bounded(feeds, stop, **opts):
        async def no_wait(delay):
            await asyncio.sleep(0)
        opts.update(policy=policy(), sleep=no_wait)
        return await supervised(feeds, stop, **opts)
    monkeypatch.setattr(runner, '_feed_pump_supervised', bounded)
    stop = {'stop': False}
    responder = asyncio.create_task(dry._responder(holder, stop, clock))
    try:
        code = await asyncio.wait_for(runner.run(**kw), 8)
    finally:
        stop['stop'] = True
        responder.cancel()
        await asyncio.gather(responder, return_exceptions=True)
    assert len(attempts) == 3
    assert all((x['ping_interval'], x['ping_timeout']) == (3, 5) for x in attempts)
    assert code == 6
    assert 'feed_pump_failed' in capsys.readouterr().out
    con = sqlite3.connect(tmp_path/'a.sqlite')
    try:
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0] == 0
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 0
    finally:
        con.close()
