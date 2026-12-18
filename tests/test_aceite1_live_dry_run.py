"""Dry-run offline do runner live: cadeia completa contra mock de WS (sem rede)."""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from websockets.asyncio.client import ClientConnection
from websockets.client import ClientProtocol
from websockets.server import ServerProtocol
from websockets.protocol import OPEN
from websockets.uri import parse_uri
from websockets.http11 import Response
from websockets.datastructures import Headers
from engine.data.ff_calendar import FF_CALENDAR_URL

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scripts.aceite_1_live_demo as runner
from engine.data.deriv_demo_readonly import DemoReadOnlySession


class Wire(asyncio.Transport):
    def __init__(self):
        self.sent = []
        self.closing = False

    def write(self, data):
        self.sent.append(data)

    def is_closing(self):
        return self.closing

    def set_write_buffer_limits(self, high=None, low=None):
        pass

    def get_write_buffer_size(self):
        return 0

    def get_extra_info(self, name, default=None):
        return default


def _wire_socket():
    protocol = ClientProtocol(parse_uri('ws://localhost.invalid/'), state=OPEN)
    ws = ClientConnection(protocol, ping_interval=None)
    wire = Wire()
    ws.connection_made(wire)
    wire.protocol = ws
    ws.response = Response(101, 'Switching Protocols', Headers(), None)
    return ws


class FakeHttp:
    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    def stream(self, method, url, headers):
        self.calls.append((method, url))
        if method == 'GET':
            payload = {'data': [dict(account_id='DOT_TEST', account_type='demo',
                                     currency='USD', status='active')]}
        else:
            payload = {'data': {'url': 'wss://api.derivws.com/trading/v1/options/ws/demo?otp=fixture-otp'}}
        body = json.dumps(payload).encode()

        class Res:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                pass

            async def aiter_bytes(self):
                yield body
        return Res()


def _session_factory_with(ws_holder):
    def factory(args):
        async def token():
            return 'pat_' + 'a' * 64

        def socket_factory(url):
            class Ctx:
                async def __aenter__(self):
                    ws = _wire_socket()
                    ws_holder['ws'] = ws
                    return ws

                async def __aexit__(self, *a):
                    pass
            return Ctx()
        return DemoReadOnlySession(token_provider=token, account_pin='DOT_TEST',
                                   http_factory=FakeHttp, socket_factory=socket_factory)
    return factory


async def _responder(ws_holder, stop_flag, clock, poc_erro=False,
                     profit_erro=False):
    # v22x30 (decisão registrada): acompanha a regra aprovada do settlement
    # dual-source - o responder aprende proposal_open_contract e ganha
    # modos de erro por fonte (POC principal, profit_table fallback).
    server = ServerProtocol(state=OPEN)
    state = {}
    consumed = 0
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            await asyncio.sleep(0.005)
            continue
        if ws is not state.get('ws_vivo'):
            # v22x30: a reconexao do settle troca o socket; sem o reset o
            # contador do socket MORTO engole as mensagens do NOVO.
            state['ws_vivo'] = ws
            consumed = 0
        while consumed < len(ws.transport.sent):
            server.receive_data(ws.transport.sent[consumed])
            consumed += 1
        events = server.events_received()
        for ev in events:
            if not isinstance(ev.data, (str, bytes)):
                continue
            req = json.loads(ev.data)
            rid = req.get('req_id')
            if 'proposal_open_contract' in req:
                base = state.get('buy_time', int(clock['t']) - 915)
                if poc_erro:
                    reply = dict(req_id=rid,
                                 msg_type='proposal_open_contract',
                                 echo_req=req, error=dict(code='RateLimit'))
                else:
                    reply = dict(req_id=rid, msg_type='proposal_open_contract',
                                 echo_req=req,
                                 proposal_open_contract=dict(
                                     contract_id=req['contract_id'],
                                     status='won', is_sold=1, buy_price=1,
                                     sell_price=1.9, purchase_time=base,
                                     sell_time=base + 900,
                                     transaction_ids=dict(buy=901, sell=902)))
            elif 'profit_table' in req and profit_erro:
                reply = dict(req_id=rid, msg_type='profit_table',
                             echo_req=req, error=dict(code='RateLimit'))
            elif 'portfolio' in req:
                # Issue 241: com roteamento por req_id o portfolio nao
                # consome mais o frame do POC para falhar rapido; o
                # responder devolve portfolio vazio como o broker.
                reply = dict(req_id=rid, msg_type='portfolio', echo_req=req,
                             portfolio=dict(contracts=[]))
            elif 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'proposal' in req:
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id='p1', ask_price=1, payout=1.9))
            elif 'buy' in req:
                state['buy_time'] = int(clock['t'])
                reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                             buy=dict(contract_id=804, buy_price=1))
            elif 'profit_table' in req:
                base = state.get('buy_time', int(clock['t']) - 915)
                reply = dict(req_id=rid, msg_type='profit_table',
                             profit_table=dict(count=1, transactions=[dict(
                                 contract_id=804, transaction_id=902, buy_price=1,
                                 sell_price=1.9, purchase_time=base,
                                 sell_time=base + 896)]))
            else:
                continue
            sp = ServerProtocol(state=OPEN)
            sp.send_text(json.dumps(reply).encode())
            for chunk in sp.data_to_send():
                ws.data_received(chunk)
        await asyncio.sleep(0.005)


class FakeFeed:
    def snapshot(self, now_epoch, now_mono):
        # v22d (registro:41): candle_batch com o ultimo candle fechado;
        # Candle.epoch e ABERTURA (fecha em epoch+granularity_s) — a ancora
        # do ciclo deriva do batch, como no feed real.
        import math as _m
        bar = type('Bar', (), {})()
        bar.epoch = int(_m.floor(now_epoch / 60) * 60) - 60
        bar.granularity_s = 60
        batch = type('Batch', (), {})()
        batch.closed = [bar]
        return dict(snapshot_status='available', candle_batch=batch,
                    tick_age_s=1, candle_age_s=1)


class FakeLlm:
    async def complete(self, system, user, model):
        return '{"direction":"CALL","confidence":0.9,"rationale":"fixture"}'


def _fake_contexts(agents, feeds):
    contexts = {}
    for agent in agents:
        keys = getattr(agent, 'source_keys', None) or ()
        per = {}
        for key in keys:
            if key == 'indicators':
                per[key] = {'ema_20': 1.1, 'ema_50': 1.0, 'macd_hist': 0.01,
                            'adx_14': 30.0, 'rsi_14': 55.0}
            elif key == 'close':
                per[key] = 1.1
            elif key == 'regime':
                per[key] = 'normal'
            elif key == 'forex_news_packet':
                per[key] = ['fixture-news']
            elif key == 'specialist_votes':
                per[key] = []
            elif key == 'synthesis_vote':
                per[key] = {'agent': 'synthesis', 'status': 'available',
                            'action': 'CALL', 'confidence': 0.9, 'rationale': 'fixture'}
            elif key == 'returns':
                per[key] = [0.001] * 30
            elif key == 'granularity_s':
                per[key] = 60
            elif key == 'gross_payout':
                per[key] = 1.9
            else:
                per[key] = ['fixture-source']
        contexts[agent.name] = per
    return contexts


@pytest.mark.asyncio
async def test_dry_run_full_chain_settles(tmp_path, monkeypatch, capsys):
    await _dirige_ate_settle(tmp_path, monkeypatch, capsys,
                             fonte_esperada='poc')


async def _dirige_ate_settle(tmp_path, monkeypatch, capsys, poc_erro=False,
                             profit_erro=False, fonte_esperada='poc'):
    monkeypatch.setattr(runner, '_feed_contexts', _fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs', _make_role_inputs(clock))

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    ws_holder = {}
    stop_flag = {'stop': False}
    responder = None

    async def fake_pump(feeds, sf):
        return None

    original_run = runner.run

    async def run_with_responder(**kw):
        nonlocal responder
        responder = asyncio.ensure_future(_responder(ws_holder, stop_flag, clock,
                                                     poc_erro=poc_erro,
                                                     profit_erro=profit_erro))
        try:
            return await original_run(**kw)
        finally:
            stop_flag['stop'] = True
            responder.cancel()

    code = await run_with_responder(
        session_factory=_session_factory_with(ws_holder),
        llm_factory=lambda args: FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS},
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc', '--llm-username', 'lusr',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'), '--max-minutes', '5'])
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert out['status'] == 'settled' and out['orders_sent'] == 1
    evidence = list((tmp_path / 'work' / 'evidence').glob('evidence-*.json'))
    assert len(evidence) == 1
    data = json.loads(evidence[0].read_text())
    # v22x30 (decisão registrada): a evidencia registra a fonte REAL do
    # settlement ('poc' principal, 'profit_table' fallback).
    assert data['conta'] == 'DEMO' and 'receipt' in data
    assert fonte_esperada in data


@pytest.mark.asyncio
async def test_dry_run_settle_via_poc_quando_profit_table_falha(tmp_path, monkeypatch, capsys):
    # v22x30 (decisão registrada): REPRO do episodio 4 de 23/11 - profit_table
    # falhando sempre NUNCA mais derruba o run: a POC settle e o run sai
    # rc 0 'settled' (antes: RC 3 manual_review com contrato LIQUIDADO).
    await _dirige_ate_settle(tmp_path, monkeypatch, capsys,
                             profit_erro=True, fonte_esperada='poc')


@pytest.mark.asyncio
async def test_dry_run_settle_fallback_profit_table_quando_poc_falha(tmp_path, monkeypatch, capsys):
    # v22x30 (decisão registrada): POC falhando (erro de API) = abort +
    # dual-fail + reconexao + fallback: o profit_table settle no ciclo
    # seguinte e a evidencia registra a fonte real.
    await _dirige_ate_settle(tmp_path, monkeypatch, capsys,
                             poc_erro=True, fonte_esperada='profit_table')


def _make_role_inputs(clock):
    async def role_inputs(symbol, *, calendar_runtime, broker_status,
                          usd_context_provider, max_age_s):
        event = dict(title='fixture-event', currency='JPY', impact='Low',
                     forecast='', previous='', sourceURL=FF_CALENDAR_URL,
                     source='forex_factory', epoch=int(clock['t']))
        return dict(events=[event], broker_market_open=True, usd_context=None,
                    max_age_s=120)
    return role_inputs


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
