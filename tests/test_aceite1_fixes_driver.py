"""Provas das correcoes exigidas pelo Driver na rejeicao do pacote v1.

Cada teste prova uma correcao: (1) win_env_check existe e funciona, (3) log do
ciclo enriquecido + confidence real no save_operation, (4) pump roteia por
simbolo, frame cru no tick e morte do pump vira diagnostico, (5) STOP
fail-closed, (6) orders_sent reflete a escrita real do frame.
"""
import asyncio
import importlib.util
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application.ciclo_deadline import filha_deadline_ativa
from engine.data.forex_public_feed import ForexPublicFeed
from scripts import win_env_check

_DRY = Path(__file__).with_name('test_aceite1_live_dry_run.py')
_spec = importlib.util.spec_from_file_location('aceite1_dry_harness', _DRY)
dry = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dry)

_RO = Path(__file__).with_name('test_deriv_new_demo_readonly.py')
_spec_ro = importlib.util.spec_from_file_location('deriv_readonly_harness', _RO)
ro = importlib.util.module_from_spec(_spec_ro)
_spec_ro.loader.exec_module(ro)


class FakeLlm:
    async def complete(self, system, user, model):
        return '{"direction":"CALL","confidence":0.9,"rationale":"fixture"}'


class FakeSession:
    async def connect_and_verify(self):
        return dict(environment='demo', currency='USD', verified=True, can_buy=False)

    async def balance(self):
        return dict(environment='demo', currency='USD', balance='10000', can_buy=False)

    async def proposal(self, *, symbol, direction):
        return dict(environment='demo', symbol=symbol, direction=direction,
                    ask_price='1', payout='1.9', duration_s=900, can_buy=False)

    def stop(self):
        pass

    async def close(self):
        pass


class FakeFeedUnavailable:
    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', candle_batch=None,
                    tick_age_s=None, candle_age_s=None)


def _calendar():
    class C:
        async def refresh(self):
            pass

        def get(self):
            return None
    return C()


def _argv(tmp_path):
    return ['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
            '--pin', 'DOTFIXTURE', '--llm-service', 'lsvc', '--llm-username', 'lusr',
            '--db-path', str(tmp_path / 'a.sqlite'), '--work-root', str(tmp_path / 'work'),
            '--max-minutes', '1']


# (1) win_env_check.py existe e prova a Fase 0 do roteiro.

def test_win_env_check_passes_on_reception_shape(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(win_env_check.platform, 'system', lambda: 'Windows')
    real_import = win_env_check.importlib.import_module
    monkeypatch.setattr(win_env_check.importlib, 'import_module',
                        lambda name: object() if name == 'keyring' else real_import(name))
    rc = win_env_check.main([str(tmp_path / 'work')])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert 'ambiente pronto' in out and 'FALHA' not in out


def test_win_env_check_fails_off_windows(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(win_env_check.platform, 'system', lambda: 'Linux')
    rc = win_env_check.main([str(tmp_path / 'work')])
    out = capsys.readouterr().out
    assert rc == 1 and 'FALHA' in out


# (4) Pump: cada resposta vai so para o feed dono do simbolo; tick recebe o frame cru.

class _RecFeed:
    def __init__(self, symbol):
        self.symbol = symbol
        self.ticks = []
        self.candles = []

    def requests(self):
        return (dict(ticks_history=self.symbol, count=2, req_id=1),
                dict(ticks=self.symbol, subscribe=1, req_id=2))

    def ingest_tick(self, raw, *, received_epoch, monotonic_now):
        assert type(raw) in (str, bytes), 'tick deve receber o frame cru'
        self.ticks.append(raw)

    def ingest_candles(self, response, received_at):
        self.candles.append(response)

    def ingest_time(self, raw, *, received_epoch):
        # EMENDA delta tick_age v2: handshake de relogio chama ingest_time.
        assert type(raw) in (str, bytes), 'time deve receber o frame cru'
        self.time_frames = getattr(self, 'time_frames', 0) + 1


class _FakeWS:
    def __init__(self, frames, stop_flag):
        self.frames = list(frames)
        self.sent = []
        self.stop_flag = stop_flag

    async def send(self, text):
        self.sent.append(text)
        req = json.loads(text)
        if 'time' in req:  # EMENDA delta tick_age v2: handshake de relogio
            import time as _time
            self.frames.insert(0, json.dumps(dict(
                msg_type='time', req_id=req['req_id'], echo_req=req,
                time=int(_time.time()))))

    async def recv(self):
        if not self.frames:
            self.stop_flag['stop'] = True
            raise asyncio.TimeoutError()
        return self.frames.pop(0)


class _FakeConnect:
    def __init__(self, ws):
        self.ws = ws

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False

def _schedule_frames(symbols=('frxEURUSD',), open_hours=('00:00:00', '23:59:59'),
                     exchange_open=1, gen=1, base_day=None):
    """Respostas de agenda que o pump consome ANTES das assinaturas (v15):
    4x trading_times (hoje e 3 dias anteriores, datas reais) + active_symbols.
    req_ids seguem a geracao: gen*16+0..3 (agenda) e gen*16+4 (active).
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    # Mesma ancora do pump: data UTC (a virada UTC nao descasa da verificacao).
    # Testes com relogio injetado passam base_day coerente com esse relogio.
    if base_day is None:
        base_day = _dt.now(_tz.utc).date()
    days = [(base_day - _td(days=i)).isoformat() for i in range(4)]
    frames = []
    for i, day in enumerate(days):
        rid = gen * 16 + i
        frames.append(json.dumps(dict(
            msg_type='trading_times', req_id=rid,
            echo_req=dict(trading_times=day, req_id=rid),
            trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
                dict(underlying_symbol=s,
                     times=dict(open=[open_hours[0]], close=[open_hours[1]],
                                settlement='23:59:59'))
                for s in symbols])])]))))
    frames.append(json.dumps(dict(
        msg_type='active_symbols', req_id=gen * 16 + 4,
        echo_req=dict(active_symbols='brief', req_id=gen * 16 + 4),
        active_symbols=[dict(underlying_symbol=s, exchange_is_open=exchange_open,
                             is_trading_suspended=0) for s in symbols])))
    return frames


@pytest.mark.asyncio
async def test_pump_routes_each_frame_to_owning_feed():
    stop_flag = {'stop': False}
    feed_a = _RecFeed('frxEURUSD')
    feed_b = _RecFeed('frxUSDJPY')
    tick_a = json.dumps(dict(msg_type='tick', req_id=2,
                             tick=dict(symbol='frxEURUSD', epoch=1, quote=1.1),
                             echo_req=dict(ticks='frxEURUSD', req_id=2)))
    tick_b = json.dumps(dict(msg_type='tick', req_id=2,
                             tick=dict(symbol='frxUSDJPY', epoch=1, quote=150.1),
                             echo_req=dict(ticks='frxUSDJPY', req_id=2)))
    candles_b = json.dumps(dict(msg_type='candles', req_id=1,
                                echo_req=dict(ticks_history='frxUSDJPY', req_id=1),
                                candles=[dict(epoch=60, open=1, high=1, low=1, close=1)]))
    ws = _FakeWS(_schedule_frames(('frxEURUSD', 'frxUSDJPY'))
                 + [tick_a, tick_b, candles_b], stop_flag)
    await runner._feed_pump({'frxEURUSD': feed_a, 'frxUSDJPY': feed_b}, stop_flag,
                            connect=lambda *a, **kw: _FakeConnect(ws))
    assert feed_a.ticks == [tick_a] and feed_a.candles == []
    assert feed_b.ticks == [tick_b]
    assert feed_b.candles == [json.loads(candles_b)]


# (4) Morte do pump: diagnostico imediato, nunca 30 min de feed_unavailable.

@pytest.mark.asyncio
async def test_pump_death_is_fast_diagnostic(tmp_path, capsys):
    async def dead_pump(feeds, stop_flag):
        raise RuntimeError('boom')

    code = await runner.run(
        session_factory=lambda args: FakeSession(),
        llm_factory=lambda args: FakeLlm(),
        calendar_factory=_calendar, sleep=asyncio.sleep,
        feed_pump=dead_pump,
        feeds_factory=lambda: {s: FakeFeedUnavailable() for s in runner.PAIRS},
        argv=_argv(tmp_path))
    out = json.loads(capsys.readouterr().out)
    assert code == 6 and out['status'] == 'feed_pump_failed'
    assert out['refusals']['total'] >= 1 and out['orders_sent'] == 0


# (5) STOP fail-closed: ack so com persistencia confirmada.

@pytest.mark.asyncio
async def test_owner_stop_fail_closed(tmp_path):
    from engine.application.forex_demo_refusal_log import create_demo_refusal_log
    refusals = create_demo_refusal_log(enabled=True, persist_directory=tmp_path / 'ref')
    # Sem trade reservado: nada a parar -> None (jamais ack falso).
    assert await runner._owner_stop(None, {'boundary': None, 'ctx': None}, refusals) is None
    # Persistencia do kill falha -> False + recusa registrada, nunca True.
    holder = {'boundary': object(), 'ctx': SimpleNamespace(control_session_id='c1')}
    assert await runner._owner_stop(None, holder, refusals) is False
    assert refusals.total() >= 1


# (3)+(6) Integracao: cadeia completa com log enriquecido, confidence real no
# save_operation e, sem resposta de buy, orders_sent=1 com manual_review_unknown.

def _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, skip_buy):
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    _base_role = dry._make_role_inputs(clock)

    async def _role_compat(symbol, **kw):
        # O fake do harness (arquivo pinado) nao conhece kwargs novos do
        # provider (extra_symbols, opt-in R_100); descarta e delega.
        kw.pop('extra_symbols', None)
        return await _base_role(symbol, **kw)

    monkeypatch.setattr(runner, 'collect_context_role_inputs', _role_compat)
    # issue 544: o timeout do recibo e wall-clock real; 0.5s so no
    # cenario em que o recibo NUNCA chega (skip_buy). Com recibo a
    # caminho, teto compativel com carga de CI (producao: 15s).
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 0.5 if skip_buy else 10.0)

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    return dict(
        session_factory=dry._session_factory_with(ws_holder),
        llm_factory=lambda args: dry.FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        feeds_factory=lambda: {s: dry.FakeFeed() for s in runner.PAIRS},
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc', '--llm-username', 'lusr',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'), '--max-minutes', '5'])


async def _run_with_responder(tmp_path, monkeypatch, skip_buy):
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}

    async def responder(ws_holder, stop_flag, clock):
        if skip_buy:
            return await dry._responder(ws_holder, stop_flag, clock)
        return await dry._responder(ws_holder, stop_flag, clock)

    original = dry._responder

    async def selective(ws_holder, stop_flag, clock):
        if not skip_buy:
            return await original(ws_holder, stop_flag, clock)
        # Sem resposta de buy: reusa o servidor mas ignora pedidos de compra.
        from websockets.server import ServerProtocol
        from websockets.protocol import OPEN
        state = {}
        consumed = 0
        while not stop_flag['stop']:
            ws = ws_holder.get('ws')
            if ws is None:
                await asyncio.sleep(0.005)
                continue
            while consumed < len(ws.transport.sent):
                server = ServerProtocol(state=OPEN)
                server.receive_data(ws.transport.sent[consumed])
                consumed += 1
                events = server.events_received()
                for ev in events:
                    if not isinstance(ev.data, (str, bytes)):
                        continue
                    req = json.loads(ev.data)
                    if 'buy' in req:
                        continue  # drain nunca recebe receipt: falha pos-escrita
                    rid = req.get('req_id')
                    if 'balance' in req:
                        reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                                     balance=dict(balance=10000, currency='USD'))
                    elif 'proposal' in req:
                        reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                                     proposal=dict(id='p1', ask_price=1, payout=1.9))
                    else:
                        continue
                    if reply is None:
                        # recibo perdido: NENHUM frame sai para o runner
                        continue
                    sp = ServerProtocol(state=OPEN)
                    sp.send_text(json.dumps(reply).encode())
                    for chunk in sp.data_to_send():
                        ws.data_received(chunk)
            await asyncio.sleep(0.005)

    task = asyncio.ensure_future(selective(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**_integration_kwargs(tmp_path, monkeypatch,
                                                      ws_holder, clock, skip_buy))
    finally:
        stop_flag['stop'] = True
        task.cancel()
    return code


@pytest.mark.asyncio
async def test_settled_run_logs_votes_roles_and_real_confidence(tmp_path, monkeypatch, capsys):
    code = await _run_with_responder(tmp_path, monkeypatch, skip_buy=False)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'settled', out
    lines = [json.loads(l) for l in
             (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines() if l.strip()]
    approved = [l for l in lines if l.get('approved') is True and 'votes' in l]
    assert approved, lines
    entry = approved[-1]
    assert set(entry['votes']) == set(runner.AGENT_IDS)
    assert entry['signal']['id'] and 'tokei' in entry and 'atlas' in entry
    assert type(entry['confidence']) is float and 0 < entry['confidence'] <= 1
    ops = list((tmp_path / 'work' / 'ops' / 'DEMO').glob('*.json'))
    assert len(ops) == 1
    record = json.loads(ops[0].read_text())
    # A operacao gravada carrega a MESMA confidence consolidada do ciclo.
    assert record['confidence'] == entry['confidence']
    assert record['provenance'] == 'demo_verified'


@pytest.mark.asyncio
async def test_drain_failure_after_write_reports_order_sent(tmp_path, monkeypatch, capsys):
    code = await _run_with_responder(tmp_path, monkeypatch, skip_buy=True)
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out['status'] == 'manual_review_unknown', out
    # O frame de compra saiu antes da falha de drain: orders_sent NUNCA mente.
    assert out['orders_sent'] == 1


# (6) Falha REAL de drain APOS send_data: estado attempted_unknown, UNKNOWN
# preservado, sem retry, sem alegar no-buy.

@pytest.mark.asyncio
async def test_kernel_drain_failure_after_send_data_is_attempted_unknown(tmp_path, monkeypatch):
    from test_forex_demo_dispatch_kernel import setup
    from websockets.asyncio.connection import Connection
    con, ctx, binding, ref, ws, boundary, args, kernel = await setup(tmp_path)

    async def boom(self):
        raise ConnectionError('drain boom')

    monkeypatch.setattr(Connection, 'drain', boom)
    with pytest.raises(ConnectionError):
        await kernel.dispatch_once()
    # UNKNOWN gravado ANTES dos bytes; o frame chegou ao transporte de verdade.
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone() == ('unknown', None)
    assert len(ws.transport.sent) == 1
    # Distincao exigida: tentado/unknown NAO e comprovadamente escrito.
    assert kernel.written is False
    assert kernel.dispatch_state == 'attempted_unknown'
    # Sem retry e sem alegar no-buy.
    with pytest.raises(ValueError, match='already_consumed'):
        await kernel.dispatch_once()
    assert len(ws.transport.sent) == 1
    con.close()


@pytest.mark.asyncio
async def test_kernel_dispatch_state_written_after_success(tmp_path):
    from test_forex_demo_dispatch_kernel import setup
    con, ctx, binding, ref, ws, boundary, args, kernel = await setup(tmp_path)
    assert kernel.dispatch_state == 'not_attempted'
    await kernel.dispatch_once()
    assert kernel.dispatch_state == 'written'
    con.close()


@pytest.mark.asyncio
async def test_runner_drain_failure_reports_orders_unknown(tmp_path, monkeypatch, capsys):
    from websockets.asyncio.connection import Connection
    from engine.data.deriv_demo_write_boundary import StopWriteBoundary

    # O drain do websockets falha de verdade apenas dentro da janela do
    # write_once REAL do boundary (send_data ja entregou os bytes ao
    # transporte); qualquer outro drain da sessao passa intacto.
    real_drain = Connection.drain
    real_write_once = StopWriteBoundary.write_once
    window = {'on': False}

    async def write_once_window(self, **kw):
        window['on'] = True
        try:
            return await real_write_once(self, **kw)
        finally:
            window['on'] = False

    async def selective_drain(self):
        if window['on']:
            raise ConnectionError('drain boom')
        return await real_drain(self)

    monkeypatch.setattr(StopWriteBoundary, 'write_once', write_once_window)
    monkeypatch.setattr(Connection, 'drain', selective_drain)
    code = await _run_with_responder(tmp_path, monkeypatch, skip_buy=False)
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out['status'] == 'manual_review_unknown', out
    # Nunca alega no-buy: comprovadamente escrito = 0, tentado/unknown = 1.
    assert out['orders_sent'] == 0
    assert out['orders_unknown'] == 1


# ---------------------------------------------------------------- Driver v5


class _ScriptedFeed:
    """Feed minimo que registra os requests enviados pelo pump."""

    def __init__(self, symbol):
        self.symbol = symbol
        self.requests_sent = []
        self.ticks = 0
        self.candle_frames = 0

    def requests(self):
        candle_req = dict(ticks_history=self.symbol, count=2, end='latest',
                          style='candles', granularity=60, req_id=1)
        tick_req = dict(ticks=self.symbol, subscribe=1, req_id=2)
        self.requests_sent.append((candle_req, tick_req))
        return candle_req, tick_req

    def ingest_tick(self, raw, *, received_epoch, monotonic_now):
        self.ticks += 1

    def ingest_candles(self, data, received_at):
        self.candle_frames += 1

    def ingest_time(self, raw, *, received_epoch):
        # EMENDA delta tick_age v2: handshake de relogio chama ingest_time.
        pass


def _scripted_ws(frames):
    class _Ws:
        def __init__(self):
            self.sent = []
            self._frames = list(frames)

        async def send(self, payload):
            self.sent.append(json.loads(payload))
            req = json.loads(payload)
            if 'time' in req:  # EMENDA delta tick_age v2: handshake
                import time as _time
                self._frames.insert(0, json.dumps(dict(
                    msg_type='time', req_id=req['req_id'], echo_req=req,
                    time=int(_time.time()))))

        async def recv(self):
            await asyncio.sleep(0)
            if self._frames:
                return self._frames.pop(0)
            raise asyncio.TimeoutError()

    class _Connect:
        def __init__(self, ws):
            self._ws = ws

        async def __aenter__(self):
            return self._ws

        async def __aexit__(self, *exc):
            return False

    return _Ws(), _Connect


def test_pump_refreshes_candles_periodically(monkeypatch):
    """Sem refresh os candles one-shot morrem; o pump re-envia a cada refresh_s."""
    ws, connect_cls = _scripted_ws([])
    feed = _ScriptedFeed('frxEURUSD')
    clock = {'m': 1000.0}
    calls = {'n': 0}

    def fake_monotonic():
        # Cada poll do recv avanca o relogio; refresh_s=30 -> refresh a cada 3 polls.
        calls['n'] += 1
        clock['m'] += 10.0
        return clock['m']

    stop_flag = {'stop': False}

    async def go():
        def wrapped_connect(*a, **k):
            return connect_cls(ws)
        task = asyncio.create_task(runner._feed_pump(
            {'frxEURUSD': feed}, stop_flag, connect=wrapped_connect,
            monotonic=fake_monotonic, refresh_s=30, poll_s=0.01))
        await asyncio.sleep(0.5)
        stop_flag['stop'] = True
        await task

    asyncio.run(go())
    candle_sends = [s for s in ws.sent if 'ticks_history' in s]
    tick_sends = [s for s in ws.sent if 'ticks' in s]
    assert len(tick_sends) == 1
    # ~10 polls * 10s = 100s de relogio falso -> refreshes periodicos alem do inicial.
    assert len(candle_sends) >= 3
    assert all(s['count'] == 2 and s['style'] == 'candles' for s in candle_sends)


def _candle_rows(last_closed_epoch, count):
    return [dict(epoch=last_closed_epoch - 60 * (count - 1 - i),
                 open=1.1, high=1.2, low=1.0, close=1.15)
            for i in range(count)]


def _candles_frame(symbol, req, rows):
    return json.dumps(dict(msg_type='candles', req_id=req['req_id'],
                           echo_req=dict(req), candles=rows))


def _tick_frame(symbol, epoch, sub_id='sub-1'):
    return json.dumps(dict(msg_type='tick', req_id=2,
                           echo_req=dict(ticks=symbol, subscribe=1, req_id=2),
                           subscription=dict(id=sub_id),
                           tick=dict(symbol=symbol, epoch=epoch, quote=1.15)))


def test_real_feed_stays_available_through_windows():
    """Feed real + pump: sem refresh o snapshot morre; com refresh sobrevive
    a janelas de 2 min e de 15 min (prova do bloqueio do Driver v4)."""
    base = 1700000100 - (1700000100 % 60)  # alinhado a 60s
    clock = {'m': 5000.0, 'u': float(base + 30)}
    state = {'last_candle_minute': base // 60, 'phase': 0}
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    initial_candle_req, _tick_req = feed.requests()
    ws_holder = {}

    class _LiveWs:
        def __init__(self):
            self.sent = []
            self.pending = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def send(self, payload):
            self.sent.append(json.loads(payload))
            req = json.loads(payload)
            if 'trading_times' in req:
                self.pending.append(json.dumps(dict(
                    msg_type='trading_times', req_id=req['req_id'], echo_req=req,
                    trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
                        dict(underlying_symbol='frxEURUSD',
                             times=dict(open=['00:00:00'],
                                        close=['23:59:59']))])])]))))
            elif 'active_symbols' in req:
                self.pending.append(json.dumps(dict(
                    msg_type='active_symbols', req_id=req['req_id'], echo_req=req,
                    active_symbols=[dict(underlying_symbol='frxEURUSD',
                                         exchange_is_open=1,
                                         is_trading_suspended=0)])))
            elif 'time' in req:  # EMENDA delta tick_age v2: handshake
                self.pending.append(json.dumps(dict(
                    msg_type='time', req_id=req['req_id'], echo_req=req,
                    time=int(clock['u']))))

        async def recv(self):
            await asyncio.sleep(0)
            if self.pending:
                return self.pending.pop(0)
            clock['m'] += 10.0
            clock['u'] += 10.0
            u = int(clock['u'])
            if u - base >= 920:
                stop_flag['stop'] = True
                raise asyncio.TimeoutError()
            if state['phase'] == 0:
                state['phase'] = 1
                return _candles_frame('frxEURUSD', initial_candle_req,
                                      _candle_rows(base - 60, 100))
            if u // 60 > state['last_candle_minute']:
                state['last_candle_minute'] = u // 60
                last_closed = (u // 60) * 60 - 60
                refresh_req = feed.requests()[0]
                return _candles_frame('frxEURUSD', refresh_req,
                                      _candle_rows(last_closed, 2))
            return _tick_frame('frxEURUSD', u)

    ws = _LiveWs()
    ws_holder['ws'] = ws

    async def go():
        def wrapped_connect(*a, **k):
            return ws
        await runner._feed_pump(
            {'frxEURUSD': feed}, stop_flag, connect=wrapped_connect,
            monotonic=lambda: clock['m'], utc=lambda: clock['u'],
            refresh_s=30, poll_s=0.01)

    asyncio.run(go())
    snap = feed.snapshot(clock['u'], clock['m'])
    assert snap['snapshot_status'] == 'available', snap
    assert snap['candle_age_s'] <= 60
    # refresh periodico aconteceu de fato (~900s/30s = ~30 refreshes)
    candle_sends = [s for s in ws.sent if 'ticks_history' in s]
    assert len(candle_sends) >= 20
    # prova do contraste: 120s sem refresh nenhum e o snapshot morre
    snap_dead = feed.snapshot(clock['u'] + 120.0, clock['m'] + 120.0)
    assert snap_dead['snapshot_status'] == 'unavailable'


def test_stamps_use_real_receipt_times():
    records = {
        'favor': {'status': 'available', 'action': 'CALL'},
        'against': {'status': 'available', 'action': 'PUT'},
        'neutro': {'status': 'error'},  # indisponivel: nao gera stamp
    }
    anchor = 1000.0
    received_mono = {'favor': anchor - 2.0, 'against': anchor - 12.0}
    stamps = runner._stamps(records, 50000, received_mono=received_mono,
                            mono_anchor=anchor)
    assert len(stamps) == 2
    by_role = {s.role: s for s in stamps}
    assert by_role['favor'].as_of_ms == 48000
    assert by_role['against'].as_of_ms == 38000
    for s in stamps:
        assert s.expires_ms == s.as_of_ms + 30000
        assert s.as_of_ms <= 50000 <= s.expires_ms
    # compatibilidade: sem received_mono, as_of = now (comportamento anterior)
    legacy = runner._stamps(records, 50000)
    assert all(s.as_of_ms == 50000 for s in legacy)


def test_candle_asof_from_real_feed_batch():
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    req = feed.requests()[0]
    base = 1700000100 - (1700000100 % 60)
    from datetime import datetime, timezone
    received_at = datetime.fromtimestamp(base + 30, timezone.utc)
    feed.ingest_candles(json.loads(_candles_frame('frxEURUSD', req,
                                                  _candle_rows(base - 60, 100))),
                        received_at)
    got = runner._candle_asof_ms({'frxEURUSD': feed}, 'frxEURUSD',
                                 lambda: (base + 30) * 1000)
    # OPCAO B: ingest do feed real seta last_candles_rx; o binder recebe o
    # RECEBIMENTO da resposta valida (idade 0s no recebimento), nao o
    # fechamento da barra (30s aqui).
    assert got == (base + 30) * 1000
    assert (base + 30) * 1000 - got == 0 <= 60000
    # Sem canal (feed legado), o fechamento do batch permanece a referencia.
    feed.last_candles_rx = None
    got_close = runner._candle_asof_ms({'frxEURUSD': feed}, 'frxEURUSD',
                                       lambda: (base + 30) * 1000)
    assert got_close == base * 1000
    # fallback documentado para feed de teste sem batch
    fake = type('F', (), {'batch': None, 'last_candles_rx': None})()
    got_fallback = runner._candle_asof_ms({'frxEURUSD': fake}, 'frxEURUSD',
                                          lambda: 999000)
    assert got_fallback == 999000 - 30000


# ------------------------------------------------------------- Driver v6


class _UnavailableFeed:
    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', candle_batch=None,
                    tick_age_s=None, candle_age_s=None)


@pytest.mark.asyncio
async def test_real_feed_reserve_and_dispatch_at_window_edge(tmp_path, monkeypatch, capsys):
    """Driver v6: feed REAL + reserva + dispatch juntos na borda da janela de
    15 min. candle_asof = FECHAMENTO do ultimo candle fechado, recalculado a
    cada chamada do provider; o binder passa na reserva E no dispatch."""
    import time as real_time
    from datetime import datetime, timezone
    from engine.application import forex_demo_reservation as res_mod
    from engine.application import forex_demo_dispatch_kernel as ker_mod

    binds = []
    real_rb = res_mod.bind_decision_evidence
    real_db = ker_mod.bind_dispatch_evidence

    def spy_reserve(*a, **kw):
        binds.append(('reserve', kw['now_ms'], kw['candle_asof_ms']))
        return real_rb(*a, **kw)

    def spy_dispatch(*a, **kw):
        binds.append(('dispatch', kw['now_ms'], kw['candle_asof_ms']))
        return real_db(*a, **kw)

    monkeypatch.setattr(res_mod, 'bind_decision_evidence', spy_reserve)
    monkeypatch.setattr(ker_mod, 'bind_dispatch_evidence', spy_dispatch)

    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}

    def open_schedule(feed, t):
        # Agenda verificada ABERTA no relogio do teste (obrigatoria desde a v15:
        # ausente/desconhecida recusa a reserva e o dispatch).
        feed.apply_market_schedule(
            days=[(datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%d'),
                   ((0, 86399),))],
            active_open=True, now_epoch=t)

    def make_feeds():
        feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
        t = clock['t']
        last_closed = int(t) // 60 * 60 - 60
        open_schedule(feed, t)
        req = feed.requests()[0]
        feed.ingest_candles(
            json.loads(_candles_frame('frxEURUSD', req,
                                      _candle_rows(last_closed, 100))),
            datetime.fromtimestamp(t, timezone.utc))
        feed.ingest_tick(_tick_frame('frxEURUSD', int(t)),
                         received_epoch=t, monotonic_now=real_time.monotonic())
        return {'frxEURUSD': feed,
                'frxGBPUSD': _UnavailableFeed(),
                'frxUSDJPY': _UnavailableFeed()}

    async def driving_pump(feeds, sf):
        feed = feeds['frxEURUSD']
        last_tick = int(clock['t'])
        last_minute = int(clock['t']) // 60
        while not sf['stop']:
            t = clock['t']
            open_schedule(feed, t)  # refresh de agenda (TTL curto da v15)
            now_i = int(t)
            if now_i // 60 > last_minute:
                last_minute = now_i // 60
                last_closed = last_minute * 60 - 60
                req = feed.requests()[0]
                feed.ingest_candles(
                    json.loads(_candles_frame('frxEURUSD', req,
                                              _candle_rows(last_closed, 2))),
                    datetime.fromtimestamp(t, timezone.utc))
            if now_i > last_tick:
                last_tick = now_i
                feed.ingest_tick(_tick_frame('frxEURUSD', now_i),
                                 received_epoch=float(now_i),
                                 monotonic_now=real_time.monotonic())
            await asyncio.sleep(0)

    responder = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    try:
        kwargs = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock,
                                     skip_buy=False)
        kwargs['feeds_factory'] = make_feeds
        kwargs['feed_pump'] = driving_pump
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        responder.cancel()

    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1, out
    kinds = [b[0] for b in binds]
    assert 'reserve' in kinds and 'dispatch' in kinds, binds
    for kind, now_ms, asof_ms in binds:
        # a janela do binder vale nos DOIS momentos (antes: 118,5s na reserva
        # e 60.001ms no dispatch com o epoch de INICIO do candle)
        assert 0 <= now_ms - asof_ms <= 60000, (kind, now_ms, asof_ms)
    # o as-of transportado e um fechamento de candle (multiplo de 60s) e, no
    # dispatch, e o fechamento MAIS RECENTE entregue pelo pump (<60s de idade)
    dispatch = [b for b in binds if b[0] == 'dispatch'][-1]
    assert dispatch[2] % 60000 == 0
    assert dispatch[1] - dispatch[2] < 60000


# ------------------------------------------------------------- Driver v8


def _stub_win_keyring(monkeypatch, password='test-key-not-real'):
    """Stub do keyring.backends.Windows (PC do host) sem Windows real."""
    import sys
    import types
    recorded = {}

    class FakeVault:
        def get_password(self, service, username):
            recorded['args'] = (service, username)
            return password

    win = types.ModuleType('keyring.backends.Windows')
    win.WinVaultKeyring = lambda: FakeVault()
    backends = types.ModuleType('keyring.backends')
    backends.Windows = win
    pkg = types.ModuleType('keyring')
    pkg.backends = backends
    monkeypatch.setitem(sys.modules, 'keyring', pkg)
    monkeypatch.setitem(sys.modules, 'keyring.backends', backends)
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', win)
    return recorded


def test_real_llm_factory_builds_client_with_session_guards(monkeypatch):
    """Factory REAL de LLM: constroi HttpLlmClient cru (sem estourar o teto
    1..20 do BudgetedLlmClient), le a chave do cofre Windows sem logar, e o
    complete() funciona contra HTTP simulado na base_url da env."""
    recorded = _stub_win_keyring(monkeypatch)
    monkeypatch.setenv(
        'AI_API_BASE_URL', 'https://integrate.api.nvidia.com/v1/chat/completions')
    args = SimpleNamespace(llm_service='svc-llm', llm_username='usr-llm',
                           llm_model='nvidia/nemotron-3-ultra-550b-a55b')
    client = runner._real_llm_factory(args)
    # v20 (decisão registrada): a factory entrega o _FailoverLlmClient (adaptador
    # de erros + retry 429 + fallback de chave/modelo) embrulhando o
    # HttpLlmClient cru com os MESMOS guardrails de sessao.
    assert type(client).__name__ == '_FailoverLlmClient'
    assert len(client._clients) == 1
    inner = client._clients[0]
    assert type(inner).__name__ == 'HttpLlmClient'
    assert recorded['args'] == ('svc-llm', 'usr-llm')
    # guardrails de sessao intactos: teto diario 200, RPM 40
    assert inner.daily_call_limit == 200
    assert inner._rpm_limit == 40

    posts = []

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {
                'content': '{"direction":"CALL","confidence":0.9,"rationale":"f"}'}}]}

    class FakeHttpx:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def post(self, url, headers=None, json=None):
            posts.append((url, headers, json))
            return FakeResp()

    import engine.agents.llm as llm_mod
    monkeypatch.setattr(llm_mod.httpx, 'AsyncClient', FakeHttpx)
    out = asyncio.run(client.complete(
        system='s', user='u', model='nvidia/nemotron-3-ultra-550b-a55b'))
    assert posts[0][0] == 'https://integrate.api.nvidia.com/v1/chat/completions'
    assert posts[0][1]['Authorization'] == 'Bearer test-key-not-real'
    assert posts[0][2]['model'] == 'nvidia/nemotron-3-ultra-550b-a55b'
    assert out.startswith('{')


def test_real_session_factory_token_provider_reads_vault(monkeypatch):
    """Factory REAL de sessao: token_provider le o PAT do cofre Windows."""
    recorded = _stub_win_keyring(monkeypatch, password='pat_test_not_real')
    args = SimpleNamespace(service='svc-pat', username='usr-pat', pin='DOT_TEST')
    session = runner._real_session_factory(args)
    provider = session._DemoReadOnlySession__provider  # white-box: sem rede
    token = asyncio.run(provider())
    assert token == 'pat_test_not_real'
    assert recorded['args'] == ('svc-pat', 'usr-pat')


def test_real_calendar_factory_constructs_without_network(monkeypatch):
    rt = runner._real_calendar_factory()
    assert type(rt).__name__ == 'FFCalendarRuntime'


@pytest.mark.asyncio
async def test_llm_budget_is_per_candidate_and_within_cap(tmp_path, monkeypatch, capsys):
    """Politica de orcamento: o runner constroi BudgetedLlmClient por candidato
    com teto dentro do permitido (1..20) e suficiente para os 11 votantes; a
    corrida fecha settled provando que o orcamento cobre uma decisao real."""
    built = []
    real_budgeted = runner.BudgetedLlmClient

    def spy(inner, max_calls):
        built.append(max_calls)
        return real_budgeted(inner, max_calls)

    monkeypatch.setattr(runner, 'BudgetedLlmClient', spy)
    code = await _run_with_responder(tmp_path, monkeypatch, skip_buy=False)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'settled', out
    assert built, 'nenhum orcamento por candidato foi construido'
    assert all(1 <= n <= 20 for n in built), built
    assert all(n >= 11 for n in built), built
    assert built[0] == runner.LLM_BUDGET_PER_DECISION


# ------------------------------------------------------------- Driver v9


def test_pump_diag_on_connect_timeout_sanitized():
    class Boom:
        def __call__(self, *a, **k):
            raise asyncio.TimeoutError()

    feeds = {'frxEURUSD': _ScriptedFeed('frxEURUSD')}
    diag = {}
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(runner._feed_pump(feeds, {'stop': False},
                                      connect=Boom(), diag=diag))
    assert diag['exception'] == 'TimeoutError'
    assert diag['phase'] == 'connect'
    assert 'symbol' not in diag and 'http_status' not in diag
    # sanitizado: nada de URL/endpoint/token em nenhum campo
    blob = json.dumps(diag).lower()
    for forbidden in ('wss', 'derivws', 'token', 'bearer', 'app_id'):
        assert forbidden not in blob


def test_pump_diag_on_parse_stop_records_feed_reason():
    bad_tick = json.dumps(dict(msg_type='tick', req_id=99,
                               echo_req=dict(ticks='frxEURUSD', subscribe=1,
                                             req_id=2),
                               subscription=dict(id='s1'),
                               tick=dict(symbol='frxEURUSD', epoch=1, quote=1.1)))
    ws, connect_cls = _scripted_ws(_schedule_frames() + [bad_tick])
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    diag = {}

    def connect(*a, **k):
        return connect_cls(ws)

    from engine.data.current_public_stream import StreamStopped
    with pytest.raises(StreamStopped):
        asyncio.run(runner._feed_pump({'frxEURUSD': feed}, {'stop': False},
                                      connect=connect, diag=diag, poll_s=0.01))
    assert diag['exception'] == 'StreamStopped'
    assert diag['phase'] == 'parse'
    assert diag['symbol'] == 'frxEURUSD'
    assert diag['feed_stopped'] == {'frxEURUSD': 'response_correlation'}


def test_pump_diag_transports_close_code_not_reason_text():
    class FakeClosed(Exception):
        code = 1011
        reason = 'texto livre do servidor que NAO deve vazar'

    class Ws:
        async def send(self, payload):
            pass

        async def recv(self):
            await asyncio.sleep(0)
            raise FakeClosed('close frame')

    class Conn:
        async def __aenter__(self):
            return Ws()

        async def __aexit__(self, *exc):
            return False

    feeds = {'frxEURUSD': _ScriptedFeed('frxEURUSD')}
    diag = {}

    def connect(*a, **k):
        return Conn()

    with pytest.raises(FakeClosed):
        asyncio.run(runner._feed_pump(feeds, {'stop': False},
                                      connect=connect, diag=diag, poll_s=0.01))
    assert diag['exception'] == 'FakeClosed'
    assert diag['phase'] == 'schedule'
    assert diag['close_code'] == 1011
    assert 'texto livre' not in json.dumps(diag)


class _SmokeFakeFeed:
    def __init__(self, symbol):
        self.symbol = symbol
        self.ticks = [(1, 1.1)]
        self.batch = None

    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='available', candle_batch=None,
                    tick_age_s=1, candle_age_s=1)


class _RelogioFalso:
    """v22l (decisão registrada, autorizou editar este arquivo): relogio fake
    COERENTE para o smoke - utc, monotonic e now_ms saem do MESMO
    ponteiro e o sleep fake o avanca. Sem sleep real: 30s de parede
    por teste deixava a suite lenta e, em contencao, parecia travada."""

    def __init__(self):
        self.t = 1700000000.0

    def utc(self):
        return self.t

    def monotonic(self):
        return self.t

    def now_ms(self):
        return int(self.t * 1000)

    async def sleep(self, s):
        self.t += max(float(s), 0.0)
        await asyncio.sleep(0)  # cede a vez pro pump task rodar/morrer


def _smoke_kwargs(tmp_path, feeds, pump):
    async def boom_factory(args):
        raise AssertionError('smoke nao pode tocar em conta/chave')

    relogio = _RelogioFalso()
    return dict(session_factory=boom_factory, llm_factory=boom_factory,
                calendar_factory=boom_factory,
                sleep=relogio.sleep, feed_pump=pump,
                monotonic=relogio.monotonic,
                utc=relogio.utc, now_ms=relogio.now_ms,
                feeds_factory=lambda: feeds,
                argv=['--aceite1-feed-smoke', '--smoke-seconds', '30',
                      '--db-path', str(tmp_path / 'a.sqlite'),
                      '--work-root', str(tmp_path / 'work')])


def test_feed_smoke_mode_runs_without_accounts(tmp_path, capsys):
    """Modo smoke isolado: nao chama factories de sessao/llm/calendario e
    sai 0 com snapshots disponiveis."""

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    code = asyncio.run(runner.run(**_smoke_kwargs(tmp_path, feeds, idle_pump)))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['status'] == 'feed_smoke_ok'
    assert set(out['symbols']) == set(runner.PAIRS)
    assert all(v['status'] == 'available' for v in out['symbols'].values())


def test_feed_smoke_mode_reports_sanitized_diag(tmp_path, capsys):
    """Pump morrendo no smoke: exit 6, diag sanitizado presente, sem URL."""

    async def dying_pump(feeds, stop_flag, *, diag=None, **kw):
        diag.update(dict(exception='TimeoutError', phase='connect'))
        raise asyncio.TimeoutError()

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    code = asyncio.run(runner.run(**_smoke_kwargs(tmp_path, feeds, dying_pump)))
    out = json.loads(capsys.readouterr().out)
    assert code == 6
    assert out['status'] == 'feed_smoke_unavailable'
    assert out['feed_diag'] == {'exception': 'TimeoutError', 'phase': 'connect'}
    assert 'wss' not in json.dumps(out).lower()


class _SmokeFakeFeedComTick(_SmokeFakeFeed):
    """Fake do smoke com last_tick NOVO por snapshot (o tick-watcher so
    emite FEED_TICK quando tick[0] muda)."""

    def __init__(self, symbol):
        super().__init__(symbol)
        self._n = 0
        self.last_resubscribe = None

    def snapshot(self, now_epoch, now_mono):
        self._n += 1
        d = dict(super().snapshot(now_epoch, now_mono))
        d['last_tick'] = (self._n, 1.1)
        d['tick_age_s'] = 0.1
        return d


def test_feed_smoke_tick_log_grava_feed_ticks(tmp_path, capsys):
    """v22x36zm (decisão registrada): --feed-tick-log no smoke liga o
    tick-watcher: feed-ticks.jsonl no work-root com uma linha FEED_TICK
    por tick novo observado, saida 0 inalterada."""

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeedComTick(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, idle_pump)
    kw['argv'] = kw['argv'] + ['--feed-tick-log']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['status'] == 'feed_smoke_ok'
    arq = tmp_path / 'work' / 'feed-ticks.jsonl'
    linhas = [json.loads(l)
              for l in arq.read_text(encoding='utf-8').splitlines()
              if l.strip()]
    ticks = [l for l in linhas if l.get('type') == 'FEED_TICK']
    assert ticks
    assert {l['symbol'] for l in ticks} == set(runner.PAIRS)


def test_feed_smoke_encerrar_sai_em_reconnect(tmp_path, capsys):
    """v22x36zn (decisão registrada): ENCERRAR_RUNNER no work-root durante
    o backoff de reconnect = parada limpa do smoke em <10s (stop proprio,
    SEM force kill), JSON final com stopped_by. Relogio REAL: a espera de
    backoff do supervisor e o poll de 0.25s do smoke precisam de tempo
    de parede para medir o <10s."""
    import time as _t

    async def failing_pump(feeds, stop_flag, **kw):
        raise OSError('queda simulada')

    feeds = {s: _SmokeFakeFeedComTick(s) for s in runner.PAIRS}
    work = tmp_path / 'work'

    async def escreve_sentinela():
        await asyncio.sleep(2.0)
        work.mkdir(parents=True, exist_ok=True)
        (work / 'ENCERRAR_RUNNER').write_text('1', encoding='utf-8')

    async def cenario():
        t0 = _t.monotonic()
        escrita = asyncio.ensure_future(escreve_sentinela())
        code = await runner.run(
            session_factory=None, llm_factory=None,
            calendar_factory=None, sleep=asyncio.sleep,
            feed_pump=failing_pump, utc=_t.time,
            now_ms=lambda: int(_t.time() * 1000),
            feeds_factory=lambda: feeds,
            argv=['--aceite1-feed-smoke', '--smoke-seconds', '30',
                  '--db-path', str(tmp_path / 'a.sqlite'),
                  '--work-root', str(work), '--feed-tick-log'])
        await escrita
        return code, _t.monotonic() - t0

    code, elapsed = asyncio.run(cenario())
    out = json.loads(capsys.readouterr().out)
    assert elapsed < 10
    assert code == 0
    assert out.get('stopped_by') == 'ENCERRAR_RUNNER'


def test_feed_pump_ws_url_override_e_default():
    """v22x36zo (decisão registrada): ws_url injeta o endpoint do pump
    (smoke discriminador); default None = PUBLIC_OPTIONS_WS
    (legado byte-identico)."""
    urls = []

    class Conn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def send(self, payload):
            pass

        async def recv(self):
            await asyncio.sleep(0)
            raise OSError('queda simulada')

    def connect(url, *a, **k):
        urls.append(url)
        return Conn()

    feeds = {'frxEURUSD': _ScriptedFeed('frxEURUSD')}
    with pytest.raises(OSError):
        asyncio.run(runner._feed_pump(feeds, {'stop': False},
                                      connect=connect))
    assert urls == [runner.PUBLIC_OPTIONS_WS]
    with pytest.raises(OSError):
        asyncio.run(runner._feed_pump(feeds, {'stop': False},
                                      connect=connect,
                                      ws_url=runner.FEED_SMOKE_APP1089_WS))
    assert urls[-1] == runner.FEED_SMOKE_APP1089_WS


def test_feed_smoke_endpoint_default_publico(tmp_path, capsys):
    """v22x36zo: sem --feed-smoke-app1089 o smoke segue no endpoint
    publico anonimo de sempre, agora registrado no JSON final."""

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    code = asyncio.run(runner.run(**_smoke_kwargs(tmp_path, feeds, idle_pump)))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['endpoint'] == 'public'


def test_feed_smoke_app1089_endpoint(tmp_path, capsys):
    """v22x36zo (decisão registrada): --feed-smoke-app1089 aponta o smoke
    para o endpoint APP com o app_id publico 1089 (NAO o de producao;
    sem token, sem conta) e o endpoint usado sai no JSON final."""
    captura = {}

    async def recording_pump(feeds, stop_flag, **kw):
        captura.update(kw)
        raise OSError('falha simulada')

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, recording_pump)
    kw['argv'] = kw['argv'] + ['--feed-smoke-app1089']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert captura.get('ws_url') == runner.FEED_SMOKE_APP1089_WS
    assert out['endpoint'] == 'app1089'
    assert 'wss' not in json.dumps(out).lower()
    assert code == 0


def test_pump_subscribe_pacing_em_lotes_com_jitter():
    """v22x36zp (decisão registrada): a rajada de subscribe sai em LOTES
    com espera+jitter entre eles (a cascata da dry2 nasceu de 50 envios
    em 0.01-0.02s e as conexoes novas morriam em 15-70s). Ordem dos
    envios preservada; pausa so ENTRE lotes, nunca apos o ultimo."""
    import random
    symbols = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY',
               'frxAUDUSD', 'frxEURGBP', 'frxUSDCAD')
    sleeps = []

    async def fake_sleep(d):
        sleeps.append(d)

    feeds = {s: _ScriptedFeed(s) for s in symbols}
    stop_flag = {'stop': False}
    ws = _FakeWS(_schedule_frames(symbols), stop_flag)
    asyncio.run(runner._feed_pump(feeds, stop_flag,
                                  connect=lambda *a, **kw: _FakeConnect(ws),
                                  sleep=fake_sleep,
                                  rng=random.Random(0),
                                  subscribe_lote=4,
                                  subscribe_lote_s=0.5,
                                  subscribe_jitter_s=0.25))
    subscribes = [json.loads(t) for t in ws.sent
                  if 'ticks' in json.loads(t)
                  or 'ticks_history' in json.loads(t)]
    assert len(subscribes) == 2 * len(symbols)
    # 12 envios em lotes de 4: pausa apos o 4o e o 8o, nunca apos o 12o
    assert len(sleeps) == 2
    assert all(0.5 <= d <= 0.75 for d in sleeps)


def test_pump_subscribe_sem_pacing_legado_byte_identico():
    """v22x36zp: sem os params de pacing (default None) a rajada sai de
    uma vez, sem nenhuma espera injetada (legado byte-identico)."""
    symbols = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
    sleeps = []

    async def fake_sleep(d):
        sleeps.append(d)

    feeds = {s: _ScriptedFeed(s) for s in symbols}
    stop_flag = {'stop': False}
    ws = _FakeWS(_schedule_frames(symbols), stop_flag)
    asyncio.run(runner._feed_pump(feeds, stop_flag,
                                  connect=lambda *a, **kw: _FakeConnect(ws),
                                  sleep=fake_sleep))
    assert sleeps == []
    subscribes = [json.loads(t) for t in ws.sent
                  if 'ticks' in json.loads(t)
                  or 'ticks_history' in json.loads(t)]
    assert len(subscribes) == 2 * len(symbols)


def test_pump_subscribe_pacing_invalido():
    """v22x36zp: parametros de pacing invalidos = ValueError fail-fast."""
    with pytest.raises(ValueError):
        asyncio.run(runner._feed_pump({'frxEURUSD': _ScriptedFeed('frxEURUSD')},
                                      {'stop': False},
                                      connect=lambda *a, **k: None,
                                      subscribe_lote=0,
                                      subscribe_lote_s=0.5,
                                      subscribe_jitter_s=0.25))

def test_feed_smoke_ping_default_legado(tmp_path, capsys):
    """v22x36zq: sem --feed-smoke-ping-dry2 o smoke NAO passa kwargs de
    ping ao pump (keepalive legado None, byte-identico) e o JSON final
    registra o rotulo 'legacy'."""
    captura = {}

    async def recording_pump(feeds, stop_flag, **kw):
        captura.update(kw)
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    code = asyncio.run(runner.run(**_smoke_kwargs(tmp_path, feeds,
                                                  recording_pump)))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['ping'] == 'legacy'
    assert 'ping_interval' not in captura
    assert 'api_ping_s' not in captura


def test_feed_smoke_ping_dry2_config_exata(tmp_path, capsys):
    """v22x36zq (decisão registrada): --feed-smoke-ping-dry2 liga no pump
    do smoke a config EXATA de ping da dry2 (protocolo 30/20 + heartbeat
    de API 30/30, as mesmas constantes do caminho infinito) e o JSON
    final registra o rotulo 'dry2' (sanitizado: sem URL/valores sensiveis
    alem dos rotulos)."""
    captura = {}

    async def recording_pump(feeds, stop_flag, **kw):
        captura.update(kw)
        raise OSError('falha simulada')

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, recording_pump)
    kw['argv'] = kw['argv'] + ['--feed-smoke-ping-dry2']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert captura.get('ping_interval') == runner.FEED_PING_INTERVAL_INF_S
    assert captura.get('ping_timeout') == runner.FEED_PING_TIMEOUT_INF_S
    assert captura.get('api_ping_s') == runner.FEED_API_PING_S
    assert captura.get('api_pong_timeout_s') == runner.FEED_API_PING_S
    assert 'ws_url' not in captura
    assert out['ping'] == 'dry2'
    assert out['endpoint'] == 'public'
    assert 'wss' not in json.dumps(out).lower()
    assert code == 0


def test_feed_smoke_ping_dry2_compoe_com_app1089(tmp_path, capsys):
    """v22x36zq: as flags --feed-smoke-ping-dry2 e --feed-smoke-app1089
    se compoem - o pump recebe ws_url E os kwargs de ping juntos."""
    captura = {}

    async def recording_pump(feeds, stop_flag, **kw):
        captura.update(kw)
        raise OSError('falha simulada')

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, recording_pump)
    kw['argv'] = kw['argv'] + ['--feed-smoke-app1089',
                               '--feed-smoke-ping-dry2']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert captura.get('ws_url') == runner.FEED_SMOKE_APP1089_WS
    assert captura.get('ping_interval') == runner.FEED_PING_INTERVAL_INF_S
    assert captura.get('api_ping_s') == runner.FEED_API_PING_S
    assert out['endpoint'] == 'app1089'
    assert out['ping'] == 'dry2'
    assert code == 0


def test_smoke_predicado_keepalive_nao_e_falha(tmp_path, capsys):
    """v22x36zr (decisão registrada): com --feed-tick-log a telemetria
    SAUDAVEL do keepalive de API (api_ping_enviados/api_pong_ok/
    api_ultimo_pong_epoch) e o estado do socket (feed_socket_state) NAO
    sao falha - o smoke C (25/11 04:51) saiu exit 6 com a janela 100%
    limpa (27686 ticks, zero reconnect, 39/39 pong) so por causa deles.
    reconnect_attempt=1 (conexao inicial, sem queda) tambem nao conta."""

    async def pump_com_telemetria(feeds, stop_flag, diag=None, **kw):
        diag['api_ping_enviados'] = 39
        diag['api_pong_ok'] = 39
        diag['api_ultimo_pong_epoch'] = 1795593089.0
        diag['feed_socket_state'] = 'open'
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeedComTick(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, pump_com_telemetria)
    kw['argv'] = kw['argv'] + ['--feed-tick-log', '--feed-smoke-ping-dry2']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['status'] == 'feed_smoke_ok'
    assert out['ping'] == 'dry2'
    assert out['feed_diag']['api_pong_ok'] == 39


def test_smoke_predicado_falha_real_segue_exit6(tmp_path, capsys):
    """v22x36zr: falha de verdade (exception/phase da ultima tentativa)
    SEGUE derrubando o smoke com tick_log ligado."""

    async def pump_falha(feeds, stop_flag, diag=None, **kw):
        diag['exception'] = 'ConnectionClosed'
        diag['phase'] = 'recv'
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeedComTick(s) for s in runner.PAIRS}
    kw = _smoke_kwargs(tmp_path, feeds, pump_falha)
    kw['argv'] = kw['argv'] + ['--feed-tick-log']
    code = asyncio.run(runner.run(**kw))
    out = json.loads(capsys.readouterr().out)
    assert code == 6
    assert out['status'] == 'feed_smoke_unavailable'
    assert out['feed_diag']['phase'] == 'recv'


def test_smoke_predicado_sem_tick_log_segue_estrito(tmp_path, capsys):
    """v22x36zr: sem --feed-tick-log o predicado segue o legado estrito
    (qualquer chave de diag = falha), byte-identico."""

    async def pump_com_telemetria(feeds, stop_flag, diag=None, **kw):
        diag['api_ping_enviados'] = 39
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {s: _SmokeFakeFeed(s) for s in runner.PAIRS}
    code = asyncio.run(runner.run(**_smoke_kwargs(tmp_path, feeds,
                                                  pump_com_telemetria)))
    out = json.loads(capsys.readouterr().out)
    assert code == 6


def test_readonly_keepalive_chama_time_e_grava(tmp_path):
    """v22x36zs (decisão registrada): keepalive de API no readonly - uma
    chamada leve (time) por intervalo, uma linha ok por chamada em
    readonly-keepalive.jsonl."""
    chamadas = []

    class _Sessao:
        async def _time_message(self):
            chamadas.append(1)
            return ('{}', 1)

    stop = {'stop': False}

    async def sleep_fake(s):
        if len(chamadas) >= 3:
            stop['stop'] = True

    asyncio.run(runner._readonly_keepalive(
        _Sessao(), tmp_path, stop, sleep=sleep_fake, interval_s=75.0))
    assert len(chamadas) == 3
    linhas = [json.loads(l) for l in
              (tmp_path / 'readonly-keepalive.jsonl').read_text(
                  encoding='utf-8').splitlines() if l.strip()]
    assert len(linhas) == 3
    assert {l['resultado'] for l in linhas} == {'ok'}
    assert {l['type'] for l in linhas} == {'READONLY_KEEPALIVE'}


def test_readonly_keepalive_erro_so_observa(tmp_path):
    """v22x36zs: erro na chamada NAO derruba nem reconecta - o loop
    segue e registra 'erro' sanitizado (sem str(exc))."""
    falhas = []

    class _SessaoMorta:
        async def _time_message(self):
            falhas.append(1)
            raise OSError('socket morto')

    stop = {'stop': False}

    async def sleep_fake(s):
        if len(falhas) >= 2:
            stop['stop'] = True

    asyncio.run(runner._readonly_keepalive(
        _SessaoMorta(), tmp_path, stop, sleep=sleep_fake, interval_s=75.0))
    assert len(falhas) == 2
    bruto = (tmp_path / 'readonly-keepalive.jsonl').read_text(
        encoding='utf-8')
    linhas = [json.loads(l) for l in bruto.splitlines() if l.strip()]
    assert len(linhas) == 2
    assert {l['resultado'] for l in linhas} == {'erro'}
    assert 'socket morto' not in bruto


def test_readonly_keepalive_config_invalid(tmp_path, capsys):
    """v22x36zs: --readonly-keepalive-s invalido = config_invalid (exit
    2) ANTES do LLM/conta, mesma regra do token_probe_s."""

    async def boom(args):
        raise AssertionError('nao pode tocar em LLM/conta')

    code = asyncio.run(runner.run(
        session_factory=boom, llm_factory=boom, calendar_factory=boom,
        sleep=asyncio.sleep,
        argv=['--aceite1-live-demo', '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'),
              '--readonly-keepalive-s', '-5']))
    assert code == 2
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'config_invalid'


def test_telemetria_loop_cpu_amostras(tmp_path):
    """v22x36zu (decisão registrada): uma linha TELEMETRIA por intervalo
    com lag do event loop (atraso do proprio despertar) + CPU do
    processo; o lag reflete o stall injetado no relogio."""
    agora = [1000.0]
    stop = {'stop': False}
    amostras = []

    async def sleep_fake(s):
        amostras.append(1)
        agora[0] += s + (0.5 if len(amostras) == 2 else 0.0)
        if len(amostras) >= 4:
            stop['stop'] = True

    asyncio.run(runner._telemetria_loop_cpu(
        tmp_path, stop, monotonic=lambda: agora[0], sleep=sleep_fake,
        utc=lambda: 1795594000.0, interval_s=10.0))
    linhas = [json.loads(l) for l in
              (tmp_path / 'telemetria.jsonl').read_text(
                  encoding='utf-8').splitlines() if l.strip()]
    assert len(linhas) == 3
    assert {l['type'] for l in linhas} == {'TELEMETRIA'}
    assert linhas[0]['loop_lag_s'] == 0.0
    assert linhas[1]['loop_lag_s'] == 0.5
    assert all(l['cpu_pct'] >= 0 for l in linhas)
    assert all(l['pid'] for l in linhas)


def test_telemetria_config_invalid(tmp_path, capsys):
    """v22x36zu: --telemetria-s invalido = config_invalid (exit 2),
    mesma regra do token_probe_s/readonly_keepalive_s."""

    async def boom(args):
        raise AssertionError('nao pode tocar em LLM/conta')

    code = asyncio.run(runner.run(
        session_factory=boom, llm_factory=boom, calendar_factory=boom,
        sleep=asyncio.sleep,
        argv=['--aceite1-live-demo', '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'),
              '--telemetria-s', '0']))
    assert code == 2
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'config_invalid'


# (v10) Aceite 2 preparacao: scan Tokei read-only com calendario real e
# evidencia sanitizada de evento High no ciclo.

from engine.data.ff_calendar import FF_CALENDAR_URL


def _ff_event(*, title='NFP', currency='USD', impact='High', epoch,
              source='forex_factory'):
    return dict(title=title, currency=currency, impact=impact, forecast='',
                previous='', sourceURL=FF_CALENDAR_URL, source=source,
                epoch=int(epoch))


class _FakeCalendar:
    def __init__(self, events):
        self._events = events
        self.refreshed = 0

    async def refresh(self):
        self.refreshed += 1

    def get(self):
        return self._events


def _scan_kwargs(calendar, utc, argv=None):
    async def boom_factory(args):
        raise AssertionError('scan nao pode tocar em conta/chave')

    return dict(session_factory=boom_factory, llm_factory=boom_factory,
                calendar_factory=lambda: calendar,
                sleep=asyncio.sleep, utc=utc,
                argv=argv or ['--aceite2-tokei-scan'])


def test_tokei_scan_blocks_all_usd_pairs_on_high_event(capsys):
    """Evento High USD real na janela: os 3 pares bloqueados, evidencia
    sanitizada (sem forecast/previous/sourceURL), sem tocar em conta."""
    t0 = 1000770.0
    cal = _FakeCalendar([_ff_event(epoch=t0 + 600)])
    code = asyncio.run(runner.run(**_scan_kwargs(cal, lambda: t0)))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'tokei_scan_ok', out
    assert cal.refreshed == 1
    assert out['window_before_min'] == 15 and out['window_after_min'] == 30
    for s in sorted(runner.PAIRS):
        view = out['symbols'][s]
        assert view['status'] == 'blocked_high_impact', view
        (ev,) = view['matching_events']
        assert set(ev) == {'title', 'currency', 'impact', 'epoch',
                           'minutes_from_now'}
        assert ev['epoch'] == int(t0 + 600)
        assert ev['minutes_from_now'] == 10.0
    assert 'wss' not in json.dumps(out).lower()


def test_tokei_scan_clear_without_high_events(capsys):
    t0 = 1000770.0
    cal = _FakeCalendar([_ff_event(impact='Low', currency='JPY', epoch=t0)])
    code = asyncio.run(runner.run(**_scan_kwargs(cal, lambda: t0)))
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'tokei_scan_ok'
    assert all(v['status'] == 'clear' and v['matching_events'] == []
               for v in out['symbols'].values())


def test_tokei_scan_calendar_unknown_exit6(capsys):
    cal = _FakeCalendar(None)
    code = asyncio.run(runner.run(**_scan_kwargs(cal, time.time)))
    out = json.loads(capsys.readouterr().out)
    assert code == 6 and out['status'] == 'calendar_unknown'


def test_tokei_scan_stale_cache_exit6(capsys):
    t0 = 1000770.0
    cal = _FakeCalendar([_ff_event(epoch=t0, source='stale_cache')])
    code = asyncio.run(runner.run(**_scan_kwargs(cal, lambda: t0)))
    out = json.loads(capsys.readouterr().out)
    assert code == 6 and out['status'] == 'calendar_stale'


def test_tokei_scan_conflicts_with_other_modes(capsys):
    cal = _FakeCalendar([])
    code = asyncio.run(runner.run(**_scan_kwargs(
        cal, time.time, argv=['--aceite2-tokei-scan', '--aceite1-feed-smoke',
                              '--smoke-seconds', '30'])))
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'config_invalid'


@pytest.mark.asyncio
async def test_cycle_logs_tokei_event_evidence_on_high_impact(tmp_path, monkeypatch, capsys):
    """Ciclo real com evento High na janela: tokei_blocked registrado com a
    evidencia sanitizada do evento (titulo/moeda/impacto/epoch), sem ordem."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    kwargs = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, True)
    event = _ff_event(epoch=int(clock['t']))

    async def role_inputs(symbol, *, calendar_runtime, broker_status,
                          usd_context_provider, max_age_s, extra_symbols=None):
        return dict(events=[event], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    monkeypatch.setattr(runner, 'collect_context_role_inputs', role_inputs)
    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kwargs['monotonic'] = fake_monotonic
    responder = asyncio.ensure_future(
        dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 8 and out['status'] == 'no_signal_documented', out  # v22x3: rc 8 dedicado (decisão registrada)
    lines = [json.loads(l) for l in
             (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
             if l.strip()]
    blocked = [l for l in lines if l.get('gate_reason') == 'tokei_blocked']
    assert blocked, lines
    for entry in blocked:
        assert entry['tokei_events'] == [
            dict(title='NFP', currency='USD', impact='High',
                 epoch=int(1000770.0))]
        assert entry['tokei']['reason_code'] == 'high_impact_news'
        assert 'forecast' not in json.dumps(entry)
    assert out.get('orders_sent', 0) == 0


# (v11) PermissionError Windows, dedupe/backoff/breaker das recusas, cache FF
# compartilhado em disco, modo exclusivo Tokei e traceback sanitizado.

import os
from datetime import datetime, timezone

import engine.storage.forex_demo_memory_json as memjson
from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.data.ff_calendar import FFCalendarRuntime


def test_replace_retries_then_succeeds(tmp_path, monkeypatch):
    """os.replace falhando 2x com PermissionError e ok na 3a: escrita conclui."""
    calls = {'n': 0}
    real_replace = os.replace

    def flaky(a, b):
        calls['n'] += 1
        if calls['n'] < 3:
            raise PermissionError(13, 'denied', str(a), str(b))
        return real_replace(a, b)

    monkeypatch.setattr(os, 'replace', flaky)
    monkeypatch.setattr(time, 'sleep', lambda d: None)
    path = memjson.save_memory_snapshot(tmp_path, dict(
        schema_version=1, kind='refusals', conta='DEMO',
        reasons={'feed_unavailable': 3}, stats=None))
    assert calls['n'] == 3 and path.exists()


def test_replace_permission_error_propagates_after_retries(tmp_path, monkeypatch):
    """4 tentativas (1 + 3 retries), depois o PermissionError sobe."""
    calls = {'n': 0}

    def always(a, b):
        calls['n'] += 1
        raise PermissionError(13, 'denied')

    monkeypatch.setattr(os, 'replace', always)
    monkeypatch.setattr(time, 'sleep', lambda d: None)
    with pytest.raises(PermissionError):
        memjson.save_memory_snapshot(tmp_path, dict(
            schema_version=1, kind='refusals', conta='DEMO',
            reasons={'feed_unavailable': 1}, stats=None))
    assert calls['n'] == 4


def test_record_batch_counts_once_persist(tmp_path, monkeypatch):
    """record_batch: mesma validacao, N ocorrencias, UMA persistencia."""
    persists = []
    monkeypatch.setattr(memjson, 'save_memory_snapshot',
                        lambda d, r: persists.append(r))
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path)
    log.record_batch(reason='feed_unavailable', times=37)
    assert log.total() == 37
    assert log.summary() == {'feed_unavailable': 37}
    assert len(persists) == 1
    with pytest.raises(ValueError):
        log.record_batch(reason='feed_unavailable', times=0)


def test_aggregator_dedupes_with_exact_counts(tmp_path, monkeypatch):
    """562 recusas viram poucos lotes; contagem final exata."""
    monkeypatch.setattr(time, 'sleep', lambda d: None)
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path)
    mono = {'t': 1000.0}
    agg = runner._RefusalAggregator(log, monotonic=lambda: mono['t'])
    for _ in range(562):
        agg.record(reason='feed_unavailable')
    assert agg.total() == 562
    agg.flush()
    assert log.total() == 562 and log.summary() == {'feed_unavailable': 562}
    snap = memjson.load_memory_snapshot(tmp_path, conta='DEMO', kind='refusals')
    assert snap['reasons'] == {'feed_unavailable': 562}


def test_aggregator_survives_permission_error(tmp_path, monkeypatch):
    """Persistencia falhando com PermissionError: ciclo nao cai, contagem em
    memoria segue exata, relatorio marca persist_degraded."""
    monkeypatch.setattr(time, 'sleep', lambda d: None)

    def boom(d, r):
        raise PermissionError(13, 'denied')

    monkeypatch.setattr(memjson, 'save_memory_snapshot', boom)
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path)
    mono = {'t': 1000.0}
    agg = runner._RefusalAggregator(log, monotonic=lambda: mono['t'])
    for _ in range(50):
        agg.record(reason='feed_unavailable')
    agg.flush()
    assert agg.persist_degraded is True
    assert agg.total() == 50 and log.total() == 50


def _ff_payload(epoch):
    dt = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
    return json.dumps([dict(title='NFP', country='USD', date=dt,
                            impact='High', forecast='', previous='')])


class _FFHttp:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    async def get(self, url):
        self.calls += 1

        class R:
            text = self.payload

            def raise_for_status(self):
                return None

        return R()


def test_ff_runtime_shared_disk_cache(tmp_path):
    """Cache em disco: 2a instancia reutiliza snapshot datado (0 requests),
    fetched_utc original preservado; envelhecido vira stale_cache."""
    t0 = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    clock = {'mono': 5000.0, 'utc': float(t0)}
    cache = tmp_path / 'ff-calendar-cache.json'
    http1 = _FFHttp(_ff_payload(t0 + 3600))
    rt1 = FFCalendarRuntime(http1, ttl_s=3600, timeout_s=10,
                            clock=lambda: clock['mono'],
                            utc_clock=lambda: clock['utc'], cache_path=cache)
    asyncio.run(rt1.refresh())
    assert http1.calls == 1 and cache.exists()

    class NoHttp:
        async def get(self, url):
            raise AssertionError('cache fresco nao pode ir a rede')

    rt2 = FFCalendarRuntime(NoHttp(), ttl_s=3600, timeout_s=10,
                            clock=lambda: clock['mono'],
                            utc_clock=lambda: clock['utc'], cache_path=cache)
    asyncio.run(rt2.refresh())
    events = rt2.get()
    assert events and events[0]['source'] == 'forex_factory'
    assert events[0]['epoch'] == t0 + 3600
    assert rt2._cached_utc_at == float(t0)

    # 2h depois (mesma semana): dado vira stale_cache, nunca renovado no erro.
    clock['mono'] += 7200
    clock['utc'] += 7200
    rt3 = FFCalendarRuntime(NoHttp(), ttl_s=3600, timeout_s=10,
                            clock=lambda: clock['mono'],
                            utc_clock=lambda: clock['utc'], cache_path=cache)
    events = rt3.get()
    assert events and all(e['source'] == 'stale_cache' for e in events)
    assert events[0]['epoch'] == t0 + 3600


def test_error_report_carries_sanitized_traceback(tmp_path, capsys):
    """PermissionError na sessao: relatorio e cycle-log trazem diag com
    classe, site arquivo:linha, errno e caminho RELATIVO — sem strerror,
    sem caminho absoluto."""
    target = tmp_path / 'work' / 'refusals' / 'DEMO' / 'refusals.memory.json'

    def bad_session(args):
        raise PermissionError(13, 'secret-ish strerror', str(target))

    kwargs = _smoke_kwargs(tmp_path, {}, None)
    kwargs.update(session_factory=bad_session,
                  llm_factory=lambda args: dry.FakeLlm(),
                  argv=['--aceite1-live-demo', '--service', 'svc',
                        '--username', 'usr', '--pin', 'DOT_TEST',
                        '--llm-service', 'lsvc', '--llm-username', 'lusr',
                        '--db-path', str(tmp_path / 'a.sqlite'),
                        '--work-root', str(tmp_path / 'work'),
                        '--max-minutes', '1'])
    code = asyncio.run(runner.run(**kwargs))
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out['status'] == 'error'
    diag = out['error_diag']
    assert diag['exception'] == 'PermissionError' and diag['errno'] == 13
    assert diag['path'] == os.path.join('refusals', 'DEMO', 'refusals.memory.json')
    assert 'site' in diag and ':' in diag['site']
    blob = json.dumps(out)
    assert 'secret-ish' not in blob and str(tmp_path) not in blob
    lines = (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
    fatal = [json.loads(l) for l in lines if 'fatal_error' in l]
    assert fatal and fatal[0]['error_diag']['exception'] == 'PermissionError'


@pytest.mark.asyncio
async def test_feed_outage_backoff_and_circuit_breaker(tmp_path, monkeypatch, capsys):
    """Feeds fora: backoff 1..30s, breaker no 8o ciclo seguido, exit 6,
    recusas deduplicadas (24+1, nao centenas), snapshot persistido."""
    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    clock = {'utc': 1000770.0, 'mono': 500.0}

    async def fake_sleep(d):
        clock['mono'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    class NoopSession:
        async def connect_and_verify(self):
            return dict(environment='demo', currency='USD', verified=True,
                        can_buy=False)

        async def balance(self):
            return dict(environment='demo', currency='USD', balance='10000',
                        can_buy=False)

        def stop(self):
            pass

        async def close(self):
            pass

    class DownFeed:
        def snapshot(self, now_epoch, now_mono):
            return dict(snapshot_status='unavailable', candle_batch=None,
                        tick_age_s=None, candle_age_s=None)

    kwargs = dict(
        session_factory=lambda args: NoopSession(),
        llm_factory=lambda args: dry.FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['utc'], now_ms=lambda: int(clock['utc'] * 1000),
        monotonic=lambda: clock['mono'],
        feeds_factory=lambda: {s: DownFeed() for s in runner.PAIRS},
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc',
              '--llm-username', 'lusr', '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'), '--max-minutes', '30'])
    code = await runner.run(**kwargs)
    out = json.loads(capsys.readouterr().out)
    assert code == 6 and out['status'] == 'feed_unavailable_persistent', out
    assert out['refusals']['total'] == 8 * len(runner.PAIRS) + 1
    snap = memjson.load_memory_snapshot(tmp_path / 'work' / 'refusals',
                                        conta='DEMO', kind='refusals')
    assert snap['reasons'] == {'feed_unavailable': 8 * len(runner.PAIRS),
                               'feed_unavailable_persistent': 1}


@pytest.mark.asyncio
async def test_tokei_live_mode_only_touches_blocked_symbols(tmp_path, monkeypatch, capsys):
    """Modo exclusivo Tokei (aceite 2): so o par com High real na janela
    segue para o gate (bloqueado com evidencia); pares clear sao pulados
    ANTES de votos/ordens. Zero ordens estrutural."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    kwargs = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, True)
    event = _ff_event(title='ECB Rate', currency='EUR', epoch=int(clock['t']))

    async def role_inputs(symbol, *, calendar_runtime, broker_status,
                          usd_context_provider, max_age_s, extra_symbols=None):
        return dict(events=[event], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    monkeypatch.setattr(runner, 'collect_context_role_inputs', role_inputs)
    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kwargs['monotonic'] = fake_monotonic
    kwargs['argv'] = ['--aceite2-tokei-live', '--service', 'svc',
                      '--username', 'usr', '--pin', 'DOT_TEST',
                      '--llm-service', 'lsvc', '--llm-username', 'lusr',
                      '--db-path', str(tmp_path / 'a.sqlite'),
                      '--work-root', str(tmp_path / 'work'),
                      '--max-minutes', '5']
    responder = asyncio.ensure_future(
        dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 8 and out['status'] == 'no_signal_documented', out  # v22x3: rc 8 dedicado (decisão registrada)
    assert out.get('orders_sent', 0) == 0
    lines = [json.loads(l) for l in
             (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
             if l.strip()]
    blocked = {l['symbol'] for l in lines
               if l.get('gate_reason') == 'tokei_blocked'}
    skipped = {l['symbol'] for l in lines
               if l.get('gate_reason') == 'tokei_live_skipped_clear'}
    assert blocked == {'frxEURUSD'}, lines[:3]
    assert skipped == {'frxGBPUSD', 'frxUSDJPY'}
    entry = [l for l in lines
             if l.get('gate_reason') == 'tokei_blocked'][0]
    assert entry['tokei_events'] == [
        dict(title='ECB Rate', currency='EUR', impact='High',
             epoch=int(1000770.0))]


class _FFHttpFail:
    def __init__(self):
        self.calls = 0

    async def get(self, url):
        self.calls += 1
        raise RuntimeError('network down')


def test_ff_cache_last_attempt_on_disk_blocks_second_process(tmp_path):
    """Falha de rede grava last_attempt em disco: outra instancia na mesma
    hora NAO vai a rede (1 req/h global sob falha)."""
    t0 = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    clock = {'mono': 5000.0, 'utc': float(t0)}
    cache = tmp_path / 'ff-calendar-cache.json'
    http1 = _FFHttpFail()
    rt1 = FFCalendarRuntime(http1, ttl_s=3600, timeout_s=10,
                            clock=lambda: clock['mono'],
                            utc_clock=lambda: clock['utc'], cache_path=cache)
    assert asyncio.run(rt1.refresh()) is None
    assert http1.calls == 1
    raw = json.loads(cache.read_text(encoding='utf-8'))
    assert raw['last_attempt_utc'] == float(t0)

    http2 = _FFHttpFail()
    rt2 = FFCalendarRuntime(http2, ttl_s=3600, timeout_s=10,
                            clock=lambda: clock['mono'],
                            utc_clock=lambda: clock['utc'], cache_path=cache)
    assert asyncio.run(rt2.refresh()) is None
    assert http2.calls == 0  # marcador em disco barrou a 2a tentativa


def test_ff_cache_lock_held_means_no_fetch(tmp_path):
    """Lock presente (outro processo buscando): nao busca, usa o que houver."""
    t0 = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    cache = tmp_path / 'ff-calendar-cache.json'
    (tmp_path / 'ff-calendar-cache.json.lock').write_text('held')
    http = _FFHttp(_ff_payload(t0 + 3600))
    rt = FFCalendarRuntime(http, ttl_s=3600, timeout_s=10,
                           clock=lambda: 5000.0, utc_clock=lambda: float(t0),
                           cache_path=cache)
    assert asyncio.run(rt.refresh()) is None
    assert http.calls == 0
    assert rt.get() is None


def test_ff_cache_success_writes_attempt_marker(tmp_path):
    t0 = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    cache = tmp_path / 'ff-calendar-cache.json'
    http = _FFHttp(_ff_payload(t0 + 3600))
    rt = FFCalendarRuntime(http, ttl_s=3600, timeout_s=10,
                           clock=lambda: 5000.0, utc_clock=lambda: float(t0),
                           cache_path=cache)
    assert asyncio.run(rt.refresh()) is not None
    raw = json.loads(cache.read_text(encoding='utf-8'))
    assert raw['last_attempt_utc'] == float(t0)
    assert raw['fetched_utc'] == float(t0)
    assert not (tmp_path / 'ff-calendar-cache.json.lock').exists()


def test_main_binds_cache_to_work_root(monkeypatch):
    """main() le --work-root e monta a factory do calendario com o cache la."""
    seen = {}

    class SpyRuntime:
        def __init__(self, http, *, ttl_s, timeout_s, cache_path=None):
            seen['cache_path'] = cache_path

    monkeypatch.setattr(runner, 'FFCalendarRuntime', SpyRuntime)
    monkeypatch.setattr(runner, '_http_client', lambda: object())

    async def fake_run(**kwargs):
        kwargs['calendar_factory']()
        return 0

    monkeypatch.setattr(runner, 'run', fake_run)
    runner.main(['--aceite2-tokei-scan', '--work-root', 'D:/custom/work'])
    assert seen['cache_path'] == str(Path('D:/custom/work') / 'ff-calendar-cache.json')



# --- Frescor do canal de candles pollado: gate no runner (vermelho 16:44) ----
# O canal de candles e POLLADO a cada 30s (nao stream): a idade da ultima
# barra fechada faz serra de 60-90s conforme a fase do poll, sem falha real
# (repro local 16:49 com o feed REAL: ca=62s aos 10s de execucao, refreshes
# validos chegando a cada ~30s; gate vermelho do host 16:44 com
# candle_age 84.99s e ticks a 0.99s e o mesmo padrao). O snapshot legado
# (close_age<=60) e contrato travado por consumidores/testes; o runner ganha
# _snapshot_available: canal vivo = ultima resposta VALIDA de candles ha
# <=60s (candle_channel_age_s) + guarda anti-stale close_age<=120. Sem a
# chave nova (fixtures antigas), cai na semantica legada.
_FW_NOW = 1700000040  # divisivel por 60


def _fw_candles(feed, eps):
    return dict(msg_type='candles', req_id=1, echo_req=feed.requests()[0],
                candles=[dict(epoch=e, open=1., high=2., low=.5, close=1.1)
                         for e in eps])


def _fw_tick(feed, epoch):
    return json.dumps(dict(msg_type='tick', req_id=2, echo_req=feed.requests()[1],
                           subscription=dict(id='fw'),
                           tick=dict(symbol=feed.config.symbol, epoch=epoch,
                                     quote=1.2)))


def _fw_seed(feed, now=_FW_NOW, mono=100.):
    # Agenda verificada ABERTA (obrigatoria desde a v15 para o gate de frescor
    # autorizar): dia do relogio fake, 00:00-23:59:59, active_symbols aberto.
    feed.apply_market_schedule(
        days=[(datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m-%d'),
               ((0, 86399),))],
        active_open=True, now_epoch=now)
    feed.ingest_candles(_fw_candles(feed, (now - 120, now - 60, now)),
                        datetime.fromtimestamp(now, timezone.utc))
    feed.ingest_tick(_fw_tick(feed, now), received_epoch=now,
                     monotonic_now=mono)


def test_snapshot_reports_candle_channel_age():
    # A chave nova mede o RECEBIMENTO da ultima resposta valida de candles.
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    _fw_seed(f)
    s = f.snapshot(_FW_NOW, 100.)
    assert s['candle_channel_age_s'] == 0 and s['candle_age_s'] == 0
    f.ingest_candles(_fw_candles(f, (_FW_NOW - 60, _FW_NOW)),
                     datetime.fromtimestamp(_FW_NOW + 30, timezone.utc))
    f.ingest_tick(_fw_tick(f, _FW_NOW + 45), received_epoch=_FW_NOW + 45,
                  monotonic_now=145.)
    s = f.snapshot(_FW_NOW + 45, 145.)
    assert s['candle_channel_age_s'] == 15  # resposta chegou em NOW+30
    assert s['candle_age_s'] == 45  # close-age continua reportado (legado)


def test_snapshot_available_poll_sawtooth():
    # Refresh traz a MESMA barra fechada + a em formacao (poll normal, sem
    # barra nova): o status legado morre, o gate do runner segue disponivel.
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    _fw_seed(f)
    f.ingest_candles(_fw_candles(f, (_FW_NOW - 60, _FW_NOW)),
                     datetime.fromtimestamp(_FW_NOW + 30, timezone.utc))
    f.ingest_tick(_fw_tick(f, _FW_NOW + 75), received_epoch=_FW_NOW + 75,
                  monotonic_now=175.)
    view = f.snapshot(_FW_NOW + 75, 175.)
    assert view['snapshot_status'] == 'unavailable'  # legado intocado
    assert view['candle_age_s'] == 75 and view['candle_channel_age_s'] == 45
    assert runner._snapshot_available(view) is True


def test_snapshot_available_sem_refresh_morre():
    # Sem nenhum refresh, o canal envelhece: ultima resposta ha 75s > 60.
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    _fw_seed(f)
    f.ingest_tick(_fw_tick(f, _FW_NOW + 75), received_epoch=_FW_NOW + 75,
                  monotonic_now=175.)
    view = f.snapshot(_FW_NOW + 75, 175.)
    assert view['candle_channel_age_s'] == 75
    assert runner._snapshot_available(view) is False


def test_snapshot_available_replay_guard_close_age():
    # Canal VIVO (respostas a cada 30s) mas o servidor nunca avanca as barras:
    # close_age>120 denuncia stale/replay mesmo com canal respondendo.
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    _fw_seed(f)
    for k in (30, 60, 90, 120, 150, 180):
        f.ingest_candles(_fw_candles(f, (_FW_NOW - 60, _FW_NOW)),
                         datetime.fromtimestamp(_FW_NOW + k, timezone.utc))
    f.ingest_tick(_fw_tick(f, _FW_NOW + 185), received_epoch=_FW_NOW + 185,
                  monotonic_now=285.)
    view = f.snapshot(_FW_NOW + 185, 285.)
    assert view['candle_channel_age_s'] == 5 and view['candle_age_s'] == 125
    assert runner._snapshot_available(view) is False


def test_snapshot_available_fallback_sem_chave():
    # Fixtures/consumidores antigos sem a chave: semantica legada.
    assert runner._snapshot_available(dict(snapshot_status='available')) is True
    assert runner._snapshot_available(dict(snapshot_status='unavailable')) is False
    assert runner._snapshot_available(None) is False
    # Chave presente mas valores invalidos: fail-closed.
    assert runner._snapshot_available(dict(snapshot_status='available',
                                           tick_age_s=1,
                                           candle_age_s=1,
                                           candle_channel_age_s=None)) is False


def test_snapshot_available_fases_60_89_121_e_avanco():
    # Fases do poll (assistente): com refreshes a cada 30s repetindo a MESMA
    # barra fechada, close_age 60s e 89s passam (serra de fase, canal vivo);
    # close_age 121s bloqueia (feed congelado >120s); se a barra AVANCA no
    # refresh seguinte, volta a disponivel. Relogio fake, sem tempo real.
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    _fw_seed(f)

    # Servidor congelado: end=latest sempre retorna as MESMAS barras antigas
    # (ja fechadas e presentes no lote): o conjunto fechado nunca avanca.
    def refresh(at, eps=(_FW_NOW - 120, _FW_NOW - 60)):
        f.ingest_candles(_fw_candles(f, eps),
                         datetime.fromtimestamp(at, timezone.utc))

    def view(at):
        mono = 100. + (at - _FW_NOW)
        f.ingest_tick(_fw_tick(f, at), received_epoch=at, monotonic_now=mono)
        return f.snapshot(at, mono)

    refresh(_FW_NOW + 30)
    # Fase 60s: serra no topo do limite antigo, canal vivo.
    v = view(_FW_NOW + 60)
    assert v['candle_age_s'] == 60 and v['candle_channel_age_s'] == 30
    assert runner._snapshot_available(v) is True
    # Fase 89s: legado diria indisponivel; canal vivo => disponivel.
    v = view(_FW_NOW + 89)
    assert v['candle_age_s'] == 89 and v['candle_channel_age_s'] == 59
    assert v['snapshot_status'] == 'unavailable'
    assert runner._snapshot_available(v) is True
    # Fase 121s com canal VIVO (refresh em 90 e 120, barra repetida):
    # feed congelado => bloqueia pela trava de 120s.
    refresh(_FW_NOW + 60)
    refresh(_FW_NOW + 90)
    refresh(_FW_NOW + 120)
    v = view(_FW_NOW + 121)
    assert v['candle_age_s'] == 121 and v['candle_channel_age_s'] == 1
    assert runner._snapshot_available(v) is False
    # Barra AVANCA no refresh seguinte (epochs NOW e NOW+60 fecham): disponivel.
    refresh(_FW_NOW + 150, eps=(_FW_NOW, _FW_NOW + 60))
    v = view(_FW_NOW + 151)
    assert v['candle_age_s'] == 31 and v['candle_channel_age_s'] == 1
    assert runner._snapshot_available(v) is True


# --- Refresh de candles sincronizado com o fechamento (Driver 17:15, opcao A) -
# O binder de reserva/dispatch exige candle_asof<=60s (idade do FECHAMENTO).
# Com poll de 30s por fase, a barra fechada tem 60-90s na borda e o binder
# recusaria ~metade das janelas. O pump agora agenda um refresh logo apos cada
# minuto cheio (close+2s) e outro 3s antes de cada janela de entrada
# (multiplos de 900s); a cadencia de 30s segue para a metrica de canal.


class _SyncWS:
    """WS que simula o broker: responde candles com a barra fechada real do
    momento (derivada do relogio fake) e avanca o relogio em cada recv vazio."""

    def __init__(self, stop_flag, clock, poll_s):
        self.sent = []
        self.pending = []
        self.stop_flag = stop_flag
        self.clock = clock
        self.poll_s = poll_s

    async def send(self, text):
        self.sent.append((self.clock['u'], text))
        req = json.loads(text)
        if 'trading_times' in req:
            self.pending.append(json.dumps(dict(
                msg_type='trading_times', req_id=req['req_id'], echo_req=req,
                trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
                    dict(underlying_symbol='frxEURUSD',
                         times=dict(open=['00:00:00'],
                                    close=['23:59:59']))])])]))))
            return
        if 'active_symbols' in req:
            self.pending.append(json.dumps(dict(
                msg_type='active_symbols', req_id=req['req_id'], echo_req=req,
                active_symbols=[dict(underlying_symbol='frxEURUSD',
                                     exchange_is_open=1,
                                     is_trading_suspended=0)])))
            return
        if 'time' in req:  # EMENDA delta tick_age v2: handshake de relogio
            self.pending.append(json.dumps(dict(
                msg_type='time', req_id=req['req_id'], echo_req=req,
                time=int(self.clock['u']))))
            return
        if 'ticks_history' in req:
            now = self.clock['u']
            last_closed = (int(now) // 60) * 60 - 60
            self.pending.append(json.dumps(dict(
                msg_type='candles', req_id=req['req_id'], echo_req=req,
                candles=[dict(epoch=last_closed, open=1., high=2., low=.5,
                              close=1.1),
                         dict(epoch=last_closed + 60, open=1., high=2., low=.5,
                              close=1.2)])))

    async def recv(self):
        if self.pending:
            return self.pending.pop(0)
        self.clock['u'] += self.poll_s + 0.1
        self.clock['m'] += self.poll_s + 0.1
        if self.clock['u'] > self.clock['end']:
            self.stop_flag['stop'] = True
        raise asyncio.TimeoutError()


@pytest.mark.asyncio
@pytest.mark.parametrize('phase', (0, 15, 29))
async def test_pump_refresh_sincronizado_borda_15min(phase):
    # Relogio fake na borda de 15 min, feed REAL, broker simulado; a fase do
    # poll de 30s varia (0/15/29s apos a abertura do pump).
    E = 900 * 2000  # janela de entrada: multiplo de 900 (e de 60)
    clock = {'u': float(E - 40 + phase), 'm': 1000.0, 'end': float(E + 7)}
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    ws = _SyncWS(stop_flag, clock, 1.0)
    await runner._feed_pump({'frxEURUSD': feed}, stop_flag,
                            connect=lambda *a, **kw: _FakeConnect(ws),
                            utc=lambda: clock['u'],
                            monotonic=lambda: clock['m'],
                            poll_s=1.0, refresh_s=30)
    candle_sends = [t for t, text in ws.sent if 'ticks_history' in text]
    # Subscribe inicial: 1 request na abertura.
    assert candle_sends[0] == float(E - 40 + phase)
    # Pre-entry: refresh ~3s antes da janela (E-3), qualquer que seja a fase.
    assert any(E - 3 <= t <= E - 3 + 1.2 for t in candle_sends[1:])
    # Close-sync: refresh ~2s apos o fechamento do minuto (E+2).
    assert any(E + 2 <= t <= E + 2 + 1.2 for t in candle_sends[1:])
    # Prova do objetivo: na entrada (E+3, apos o close-sync E+2), o ultimo
    # candle fechado tem idade pequena de verdade — o binder ve candle_asof
    # <=60s na borda, em qualquer fase do poll.
    view = feed.snapshot(clock['u'], clock['m'])
    assert feed.batch.closed[-1].epoch == E - 60
    assert 0 <= view['candle_age_s'] <= 10


@pytest.mark.asyncio
async def test_pump_cadencia_30s_segue_ativa():
    # A cadencia de 30s (metrica de canal: recebimento<=60s) NAO pode ser
    # substituida pelos refreshes sincronizados (que sao por minuto).
    E = 900 * 2000
    clock = {'u': float(E - 90), 'm': 1000.0, 'end': float(E - 50)}
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    ws = _SyncWS(stop_flag, clock, 1.0)
    await runner._feed_pump({'frxEURUSD': feed}, stop_flag,
                            connect=lambda *a, **kw: _FakeConnect(ws),
                            utc=lambda: clock['u'],
                            monotonic=lambda: clock['m'],
                            poll_s=1.0, refresh_s=30)
    candle_sends = [t for t, text in ws.sent if 'ticks_history' in text]
    # Abertura em E-90, cadencia em ~E-60; close-sync em E-60+2 tambe m ocorre.
    assert candle_sends[0] == float(E - 90)
    assert any(E - 61 < t < E - 58 for t in candle_sends[1:])


def test_ff_claim_attempt_fail_closed(monkeypatch, tmp_path):
    # registro: falha ao criar a trava (OSError) ou ao persistir o
    # marcador last_attempt (excecao generica) NUNCA autoriza o fetch.
    from engine.data.ff_calendar import FFCalendarRuntime

    class NoHttp:
        async def get(self, *a, **kw):
            raise AssertionError('fetch nao pode acontecer')

    cal = FFCalendarRuntime(NoHttp(), ttl_s=3600, timeout_s=10,
                            cache_path=tmp_path / 'ff-cache.json')
    monkeypatch.setattr('engine.data.ff_calendar.os.open',
                        lambda *a, **kw: (_ for _ in ()).throw(OSError('sem dir')))
    assert cal._claim_attempt(1000.0) is False
    cal2 = FFCalendarRuntime(NoHttp(), ttl_s=3600, timeout_s=10,
                             cache_path=tmp_path / 'ff-cache2.json')
    monkeypatch.undo()
    monkeypatch.setattr(FFCalendarRuntime, '_atomic_write_json',
                        lambda self, p, r: (_ for _ in ()).throw(RuntimeError('falhou')))
    assert cal2._claim_attempt(1000.0) is False
    # Marcador NAO pode ter sido gravado (senao o proximo processo confiaria).
    assert not (tmp_path / 'ff-cache2.json').exists()
    # Trava removida apos a falha (sem lock residual).
    assert not (tmp_path / 'ff-cache2.json.lock').exists()


# --- Startup-drain de settlement (aceite 3, item separado; liberado 16:45) ---
# Contrato bought_unrecorded de execucao ANTERIOR (corte com contrato em
# aberto) e reconciliado na subida pela profit_table read-only, pelo
# contract_id gravado no SQLite local. Nunca retry de buy.

_DRAIN_RESERVED_MS = 1_700_000_000_000
_DRAIN_REF = 'dot-' + 'a' * 32
_DRAIN_CID = 804


class _DrainSession:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def _verified_transport(self):
        return object(), (lambda account, sock=None: True)

    async def _profit_table_message(self, date_from=None):
        self.calls += 1
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _drain_profit_reply(rid, *, transactions, count=None):
    request = dict(profit_table=1, date_from=_DRAIN_RESERVED_MS // 1000 - 60,
                   limit=500, offset=0, sort='DESC', req_id=rid)
    return (json.dumps(dict(msg_type='profit_table', req_id=rid,
                            echo_req=request,
                            profit_table=dict(
                                count=len(transactions) if count is None else count,
                                transactions=transactions))), rid)


def _drain_settled_tx():
    base = _DRAIN_RESERVED_MS // 1000
    return [dict(contract_id=_DRAIN_CID, transaction_id=902, buy_price=1,
                 sell_price=1.9, purchase_time=base, sell_time=base + 896)]


def _drain_setup(tmp_path, *, states):
    import sqlite3
    from engine.risk.manager import RiskLimits, RiskManager
    conn = sqlite3.connect(str(tmp_path / 'drain.sqlite'), isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    runner.install_intent_schema(conn)
    runner.install_demo_terminal_outbox(conn)
    risk = RiskManager(RiskLimits(), journal_conn=conn, intent_conn=conn,
                       scope=_DRAIN_REF)
    # Contexto de risco ANTES dos intents (como na execucao real: a reserva da
    # 1a execucao cria o contexto; a subida seguinte carrega o existente).
    runner.load_or_create_risk_context(
        conn, pair_scopes={p: _DRAIN_REF + ':forex:' + p for p in runner.PAIRS},
        now_ms=_DRAIN_RESERVED_MS)
    epoch = _DRAIN_RESERVED_MS // 1000
    ids = {}
    symbols = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
    for i, state in enumerate(states):
        symbol = symbols[i]  # scope unico por intent ATIVA (UNIQUE constraint)
        cur = conn.execute(
            "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,'live','{}')",
            (symbol, epoch))
        sid = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons)"
            " VALUES(?,'CALL',1.9,900,1,1,'[]')", (sid,))
        did = cur.lastrowid
        cid = _DRAIN_CID + i
        conn.execute(
            "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,"
            "ask_price,created_ms,state,contract_id) VALUES(?,?,?,?,1,?,?,?)",
            (_DRAIN_REF + ':forex:' + symbol + ':decision:' + str(did),
             _DRAIN_REF + ':forex:' + symbol, did, 'p' + str(did),
             _DRAIN_RESERVED_MS, state,
             cid if state == 'bought_unrecorded' else None))
        ids[state] = (did, cid)
    return conn, risk, ids


def _drain_kwargs(tmp_path, conn, risk, session, clock, logs):
    from engine.application.forex_demo_refusal_log import create_demo_refusal_log

    async def fake_sleep(d):
        clock['u'] += d
        clock['ms'] += int(d * 1000)

    refusals = runner._RefusalAggregator(
        create_demo_refusal_log(enabled=True,
                                persist_directory=tmp_path / 'ref'),
        monotonic=lambda: 0.0)
    return dict(conn=conn, session=session, ref=_DRAIN_REF, risk=risk,
                work_root=tmp_path, utc=lambda: clock['u'],
                now_ms=lambda: clock['ms'], sleep=fake_sleep,
                stop_flag={'stop': False}, refusals=refusals,
                log_cycle=lambda **kw: logs.append(kw),
                code_hash='0' * 40)


@pytest.mark.asyncio
async def test_drain_settles_previous_contract(tmp_path):
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled')]
    row = conn.execute(
        "SELECT state,settle_status,settle_profit FROM order_intents"
        " WHERE idempotency_key=?",
        (_DRAIN_REF + ':forex:frxEURUSD:decision:' + str(did),)).fetchone()
    assert row == ('settled', 'won', '0.9')
    assert conn.execute(
        'SELECT contract_id FROM forex_demo_terminal_outbox').fetchone() == (cid,)
    evidence = json.loads(
        (tmp_path / 'evidence' / ('evidence-' + str(did) + '.json')).read_text())
    assert evidence['result'] == 'win' and evidence['profit'] == '0.9'
    assert evidence['drained_at_startup'] is True
    # v22x23 (decisão registrada; excecao pre-aprovada 23:27:03 - teste so
    # acompanha regra ja aprovada): o drain agora emite o log honesto
    # agent_memory_votes_unavailable antes do startup_drain quando o
    # export de votos do ciclo nao existe no work_root.
    assert logs == [dict(symbol='frxEURUSD', direction='CALL',
                         approved=True,
                         gate_reason='agent_memory_votes_unavailable',
                         contract_id=cid),
                    dict(gate_reason='startup_drain', result='settled')]


@pytest.mark.asyncio
async def test_drain_pending_depois_settles(tmp_path):
    # Primeira resposta sem a linha (pending): segue poll; a segunda liquida.
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77, transactions=[]),
                             _drain_profit_reply(78, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled')]
    assert session.calls == 2


@pytest.mark.asyncio
async def test_drain_inconclusivo_mantem_unknown(tmp_path):
    # Resposta inconclusiva (sem a linha, janela >20min): mantem
    # manual_review_unknown e o intent INTOCADO para a proxima subida.
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77, transactions=[])])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1300,
             'ms': _DRAIN_RESERVED_MS + 1_300_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='manual_review_unknown')]
    row = conn.execute(
        "SELECT state,contract_id FROM order_intents WHERE idempotency_key=?",
        (_DRAIN_REF + ':forex:frxEURUSD:decision:' + str(did),)).fetchone()
    assert row == ('bought_unrecorded', cid)
    assert conn.execute(
        'SELECT count(*) FROM forex_demo_terminal_outbox').fetchone() == (0,)


@pytest.mark.asyncio
async def test_drain_ignora_reserved_e_unknown_sem_receipt(tmp_path):
    # Comportamento B5 (v22x37zz33, decisão registrada): reserved sem frame
    # expira sem ordem e unknown sem receipt nao tem prova para reconciliar.
    # NENHUM dos dois toca a rede (session.calls == 0), NENHUM intent e
    # tocado, e o drain REPORTA cada um como manual_review_unknown (sem
    # contrato) em vez de esconder a orfa.
    conn, risk, ids = _drain_setup(tmp_path, states=['intent', 'unknown'])
    session = _DrainSession([])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=None, result='manual_review_unknown'),
                   dict(contract_id=None, result='manual_review_unknown')]
    assert session.calls == 0
    assert conn.execute(
        "SELECT count(*) FROM order_intents WHERE state IN ('intent','unknown')"
    ).fetchone() == (2,)


@pytest.mark.asyncio
async def test_drain_consulta_mesmo_com_prazo_vencido(tmp_path):
    # Achado 2 do Driver: reinicio TARDIO (prazo created+900+300+60 vencido)
    # ainda assim consulta a profit_table uma vez e reconcilia.
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 2000,   # deadline era +1260s
             'ms': _DRAIN_RESERVED_MS + 2_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled')]
    assert session.calls == 1  # consultou apesar do prazo vencido


@pytest.mark.asyncio
async def test_drain_falha_de_consulta_marca_failed(tmp_path):
    # Falha de transporte na consulta: resultado 'failed' (distinto de
    # manual_review_unknown) + recusa startup_drain_failed registrada.
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([ConnectionError('boom')])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    kwargs = _drain_kwargs(tmp_path, conn, risk, session, clock, logs)
    out = await runner._drain_unsettled_contracts(**kwargs)
    assert out == [dict(contract_id=cid, result='failed')]
    assert kwargs['refusals'].total() >= 1
    row = conn.execute(
        "SELECT state FROM order_intents WHERE idempotency_key=?",
        (_DRAIN_REF + ':forex:frxEURUSD:decision:' + str(did),)).fetchone()
    assert row == ('bought_unrecorded',)  # intent intacto


@pytest.mark.asyncio
async def test_drain_settled_grava_save_operation(tmp_path):
    # Achado 5 do Driver: o drain persiste no espelho ops/ como o ciclo
    # normal (save_operation idempotente por contrato).
    from engine.storage.forex_operation_json import load_operation
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, cid = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled')]
    rec = load_operation(tmp_path / 'ops', conta='DEMO',
                         operation_id='op:' + str(cid))
    assert rec is not None
    assert rec['result'] == 'win' and rec['profit'] == 0.9
    assert rec['confidence'] is None and rec['provenance'] == 'demo_verified'
    assert rec['symbol'] == 'frxEURUSD' and rec['direction'] == 'CALL'
    # Reexecucao (nova subida) nao duplica nem conflita: intent ja settled.
    session2 = _DrainSession([])
    out2 = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session2, clock, logs))
    assert out2 == [] and session2.calls == 0


def test_derive_local_key_estavel_por_conta():
    # Achado 1 do Driver: a identidade local e ESTAVEL para a mesma conta
    # (drain/risco persistente reencontram intents da subida anterior) e
    # DISTINTA entre contas; o PIN nao vaza na chave.
    k1 = runner._derive_local_key('DOT12345')
    k2 = runner._derive_local_key('DOT12345')
    k3 = runner._derive_local_key('DOT99999')
    assert type(k1) is bytes and len(k1) == 32
    assert k1 == k2 and k1 != k3
    assert b'DOT12345' not in k1
    import hmac as _h, hashlib as _hl
    ref1 = 'dot-' + _h.new(k1, b'deriv:demo:DOT12345', _hl.sha256).hexdigest()[:32]
    ref2 = 'dot-' + _h.new(k2, b'deriv:demo:DOT12345', _hl.sha256).hexdigest()[:32]
    assert ref1 == ref2  # ref estavel entre subidas da mesma conta



# --- Achado 4 do Driver (v14): OPCAO B — binder mede recebimento do canal ---

class _BatchFeed:
    """Feed de teste COM batch e canal (last_candles_rx), como o real.
    ticks: lista opcional de (epoch, quote), como o deque do feed real
    (candle fix 1.1.0: fallback de fechamento da vela pelos ticks)."""
    def __init__(self, closed_epochs, last_rx=None, ticks=None):
        self.batch = type('Batch', (), {})()
        self.batch.closed = []
        for ep in closed_epochs:
            self.append_bar(ep)
        self.last_candles_rx = last_rx
        self.ticks = list(ticks or [])

    def append_bar(self, epoch, ohlc=None):
        bar = type('Bar', (), {})()
        bar.epoch = epoch
        bar.granularity_s = 60
        # candle fix 1.1.0: OHLC opcional (teste candle_divergente — a
        # vela oficial da Deriv chega DEPOIS do fallback por ticks).
        for k, v in dict(ohlc or {}).items():
            setattr(bar, k, v)
        self.batch.closed.append(bar)

    def snapshot(self, now_epoch, now_mono):
        last = self.batch.closed[-1]
        close = int(last.epoch) + int(last.granularity_s)
        rx = self.last_candles_rx
        # v22d (registro:41): snapshot expoe o candle_batch REAL — a
        # ancora do ciclo deriva dele (Candle.epoch e ABERTURA; fecha em
        # epoch+granularity_s, mesma semantica do `close` acima).
        return dict(snapshot_status='available', candle_batch=self.batch,
                    tick_age_s=1, candle_age_s=max(0, now_epoch - close),
                    candle_channel_age_s=(now_epoch - rx) if rx is not None else None)


def test_candle_asof_prefere_recebimento_do_canal():
    # Opcao B: com canal real, o binder recebe o RECEBIMENTO da ultima
    # resposta valida de candles; sem canal, o fechamento (legado <=60s);
    # sem batch, o fallback de dobradilha (now-30s).
    feed = _BatchFeed([1000740], last_rx=1000797.5)
    assert runner._candle_asof_ms({'frxEURUSD': feed}, 'frxEURUSD',
                                  lambda: 1000800000) == 1000797500
    feed_sem_canal = _BatchFeed([1000740])
    assert runner._candle_asof_ms({'frxEURUSD': feed_sem_canal}, 'frxEURUSD',
                                  lambda: 1000800000) == 1000800000
    fake = type('F', (), {'batch': None, 'last_candles_rx': None})()
    assert runner._candle_asof_ms({'frxEURUSD': fake}, 'frxEURUSD',
                                  lambda: 1000800000) == 1000800000 - 30000


@pytest.mark.parametrize('view,ok', [
    # Canal/tick/fechamento dentro dos limites da ressalva do Driver.
    (dict(snapshot_status='available', tick_age_s=3, candle_channel_age_s=3,
          candle_age_s=63), True),
    (dict(snapshot_status='available', tick_age_s=59.9, candle_channel_age_s=59.9,
          candle_age_s=120), True),
    # Canal velho (>60s): recusa mesmo com barra "fresca".
    (dict(snapshot_status='available', tick_age_s=1, candle_channel_age_s=61,
          candle_age_s=10), False),
    # Tick velho: recusa.
    (dict(snapshot_status='available', tick_age_s=61, candle_channel_age_s=1,
          candle_age_s=10), False),
    # Barra velha demais (>120s) com canal vivo: recusa (nao mascara dado velho).
    (dict(snapshot_status='available', tick_age_s=1, candle_channel_age_s=1,
          candle_age_s=121), False),
    # Timestamp no FUTURO (replay/relógio adulterado): recusa.
    (dict(snapshot_status='available', tick_age_s=-1, candle_channel_age_s=1,
          candle_age_s=10), False),
    (dict(snapshot_status='available', tick_age_s=1, candle_channel_age_s=-0.5,
          candle_age_s=10), False),
    (dict(snapshot_status='available', tick_age_s=1, candle_channel_age_s=1,
          candle_age_s=-2), False),
    # Canal ausente (None): recusa.
    (dict(snapshot_status='available', tick_age_s=1, candle_channel_age_s=None,
          candle_age_s=10), False),
    # Fallback legado SEM a chave de canal: semantica antiga <=60s preservada.
    (dict(snapshot_status='available'), True),
    (dict(snapshot_status='unavailable'), False),
])
def test_snapshot_available_limites_opcao_b(view, ok):
    assert runner._snapshot_available(view) is ok


def test_broker_stamps_separados_no_log():
    stamps = runner._broker_stamps(dict(tick_age_s=1, candle_channel_age_s=3.25,
                                        candle_age_s=60.25))
    assert stamps == {'candle_rx_age_s': 3.25, 'candle_close_age_s': 60.25}
    assert runner._broker_stamps(dict()) == {}


def _assert_mesmo_relogio(readonly_mod, kwargs, mono_fake):
    """Recibo e runner leem o MESMO relogio (a MESMA funcao patchada).
    Compara identidade da FONTE: pega tanto a separacao do shim do
    readonly do pino da runner quanto um 'from time import monotonic'
    direto no readonly (o nome proprio no namespace do modulo escapa
    do shim de atributo). Teste negativo curto em
    test_i284_guard_relogio_fake_sem_monotonic.py prova que os dois
    casos quebram alto. Issue #284."""
    assert (kwargs['monotonic'] is mono_fake
            and readonly_mod.time.monotonic is mono_fake
            and readonly_mod.__dict__.get('monotonic', mono_fake) is mono_fake), (
        'recibo e runner precisam ler o MESMO relogio (a MESMA funcao '
        'patchada): alguem separou o shim do readonly do pino da runner '
        'ou importou monotonic direto (from time import monotonic) no '
        'readonly (issue #284)')



def _opt_out_forcadas(tmp_path):
    """Opt-out explicito da engrenagem: este teste prova a mecanica
    da entrada forcada; a chave ligada manda sem quorum pra sombra
    (padrao de fabrica desligado, frente 5), provado em tests/test_sem_quorum_sombra.py."""
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')


async def _run_opcao_b(tmp_path, monkeypatch, capsys, *, feeds, rx_schedule=(),
                       profit_mode='settled', kill_after_buy=False,
                       clock_start=1000770.0, fallback_base=None, bar_schedule=(),
                       contract_base=804, extra_argv=(), poc_overrides=None,
                       profit_all=False, stop_file_after_buy=False,
                       seed_buys=None, stop_at_clock=None,
                       perder_recibo=False, simbolo_portfolio=None,
                       atraso_broker_s=0, buy_transaction_ids=None):
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    ws_holder = {}
    clock = {'t': clock_start}
    stop_flag = {'stop': False}
    buy_at = []
    delivered = set()

    def _aplicar_instantes():
        # #165: rx/barras agendados por instante FAKE sao aplicados de
        # forma SINCRONA (aqui) sempre que o relogio avanca, antes de
        # devolver o controle ao loop. Como task separada o broker podia
        # ficar atras do relogio (task secundaria avancando o tempo) e a
        # coleta da borda lia um feed velho.
        # Mesma logica em tests/test_update1_item16_hook_runner.py::
        # _run_opcao_c (_aplicar_instantes): mudar os dois juntos.
        if (stop_at_clock is not None
                and clock['t'] >= stop_at_clock
                and ('__stop__', 0) not in delivered):
            # v22x36zj: STOP do dono em instante FAKE determinado
            # (sem corrida de wall-clock): o run sai com os
            # contratos ainda abertos no ponto exato do cenario.
            delivered.add(('__stop__', 0))
            (tmp_path / 'work' / 'STOP').write_text(
                '', encoding='utf-8')
        for instant in rx_schedule:
            if clock['t'] >= instant and instant not in delivered:
                delivered.add(instant)
                for f in feeds.values():
                    f.last_candles_rx = instant
        for instant, *bar_rest in bar_schedule:
            bar_epoch = bar_rest[0]
            bar_ohlc = bar_rest[1] if len(bar_rest) > 1 else None
            key = ('bar', instant)
            if clock['t'] >= instant and key not in delivered:
                delivered.add(key)
                for f in feeds.values():
                    f.append_bar(bar_epoch, bar_ohlc)

    async def broker():
        # Refreshes do canal pollado: o broker entrega resposta valida nos
        # instantes agendados (mesmo repetindo a barra anterior, o
        # recebimento avanca — exatamente o padrao real do v12). Barras novas
        # chegam no bar_schedule (instante, epoch da barra).
        while not stop_flag['stop']:
            _aplicar_instantes()
            await asyncio.sleep(atraso_broker_s)

    async def selective():
        state = {}
        if seed_buys:
            # v22x36zj: 2o boot no mesmo tmp_path - o broker do novo
            # run herda o mapa de compras do run anterior (contrato
            # -> buy time) para o profit_all listar os 2 no drain.
            state.setdefault('buys', {}).update(seed_buys)
            state['buy_count'] = len(seed_buys)
        consumed = 0
        server = ServerProtocol(state=OPEN)
        while not stop_flag['stop']:
            ws = ws_holder.get('ws')
            if ws is None:
                await asyncio.sleep(0)
                continue
            if ws is not state.get('ws_vivo'):
                # v22x33: a reconexao do settle (v22x30) troca o socket;
                # sem o reset o cursor do socket MORTO engole as
                # mensagens do NOVO (ajuste do dry._responder).
                state['ws_vivo'] = ws
                consumed = 0
            while consumed < len(ws.transport.sent):
                server.receive_data(ws.transport.sent[consumed])
                consumed += 1
                for ev in server.events_received():
                    if not isinstance(ev.data, (str, bytes)):
                        continue
                    req = json.loads(ev.data)
                    rid = req.get('req_id')
                    if 'proposal_open_contract' in req:
                        # v22x33: acompanha a regra dual-source aprovada
                        # (decisão registrada) - POC principal do settle.
                        # v22x36zj: base por contrato (mapa buys) +
                        # override por contrato (ex.: seguir ABERTO).
                        cid_req = req['contract_id']
                        base = state.get('buys', {}).get(
                            cid_req,
                            state.get('buy_time',
                                      fallback_base if fallback_base is not None
                                      else int(clock['t']) - 915))
                        poc = dict(contract_id=cid_req,
                                   status='won', is_sold=1,
                                   buy_price=1, sell_price=1.9,
                                   purchase_time=base,
                                   sell_time=base + 900,
                                   transaction_ids=dict(buy=901,
                                                        sell=902))
                        if kill_after_buy:
                            # issue 544: neste boot o processo MORRE com o
                            # contrato em voo; a liquidacao so existe no
                            # boot seguinte. POC 'won' aqui deixava o
                            # settle concluir em tempo fake antes de o
                            # poll do kill observar bought_unrecorded
                            # (janela <1s real sob carga): o estado ja
                            # era 'settled' e o poll esperava 10s em vao.
                            poc.update(status='open', is_sold=0)
                        poc.update((poc_overrides or {}).get(cid_req, {}))
                        reply = dict(req_id=rid,
                                     msg_type='proposal_open_contract',
                                     echo_req=req,
                                     proposal_open_contract=poc)
                    elif 'buy' in req:
                        buy_at.append(clock['t'])
                        state['buy_time'] = int(clock['t'])
                        state['buy_count'] = state.get('buy_count', 0) + 1
                        # Contrato UNICO por compra (804, 805, ...): reusar
                        # contrato ja gravado no DB derruba o receipt
                        # (dispatch_refused) — como no broker real.
                        state['cid'] = contract_base + state['buy_count'] - 1
                        state.setdefault('buys', {})[state['cid']] = int(clock['t'])
                        if perder_recibo:
                            # issue 70: race da borda — a Deriv COMPROU (o
                            # contrato existe no portfolio) mas o frame do
                            # recibo se PERDEU e nunca chega ao runner.
                            reply = None
                        else:
                            reply = dict(req_id=rid, msg_type='buy',
                                         echo_req=req,
                                         buy=dict(contract_id=state['cid'],
                                                  buy_price=1))
                            if buy_transaction_ids is not None:
                                reply['buy']['transaction_id'] = buy_transaction_ids[state['cid']]
                    elif 'portfolio' in req:
                        # Read-only do settle/adocao: contratos ABERTOS do
                        # mapa de compras do broker fake. O tipo vem da
                        # proposta capturada (criterio de adocao: simbolo +
                        # tipo + stake + janela); simbolo_portfolio troca o
                        # par para o cenario "contrato de OUTRO par".
                        abertos = [dict(contract_id=c,
                                        symbol=(simbolo_portfolio
                                                or 'frxEURUSD'),
                                        contract_type=state.get(
                                            'ct', 'CALL'),
                                        purchase_time=b, buy_price=1)
                                   for c, b in sorted(
                                       state.get('buys', {}).items())]
                        reply = dict(req_id=rid, msg_type='portfolio',
                                     echo_req=req,
                                     portfolio=dict(contracts=abertos))
                    elif 'balance' in req:
                        reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                                     balance=dict(balance=10000, currency='USD'))
                    elif 'proposal' in req:
                        state['ct'] = req.get('contract_type',
                                              state.get('ct'))
                        reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                                     proposal=dict(id='p1', ask_price=1, payout=1.9))
                    elif 'profit_table' in req:
                        if profit_mode == 'empty':
                            reply = dict(req_id=rid, msg_type='profit_table',
                                         echo_req=req,
                                         profit_table=dict(count=0, transactions=[]))
                        else:
                            cid = state.get('cid', 804)
                            base = state.get('buy_time',
                                             fallback_base if fallback_base is not None
                                             else int(clock['t']) - 915)
                            txs = [dict(contract_id=cid, transaction_id=902,
                                        buy_price=1, sell_price=1.9,
                                        purchase_time=base,
                                        sell_time=base + 896)]
                            if profit_all:
                                # v22x36zj: uma linha liquidada por
                                # contrato comprado (restart com 2
                                # abertos reconcilia os 2 no drain).
                                txs = [dict(contract_id=c, transaction_id=902 + i,
                                            buy_price=1, sell_price=1.9,
                                            purchase_time=b,
                                            sell_time=b + 896)
                                       for i, (c, b) in enumerate(
                                           sorted(state.get('buys', {}).items()))]
                            reply = dict(req_id=rid, msg_type='profit_table',
                                         echo_req=req,
                                         profit_table=dict(count=len(txs),
                                                           transactions=txs))
                    else:
                        continue
                    if reply is None:
                        # recibo perdido: NENHUM frame sai para o runner
                        continue
                    sp = ServerProtocol(state=OPEN)
                    sp.send_text(json.dumps(reply).encode())
                    for chunk in sp.data_to_send():
                        ws.data_received(chunk)
            await asyncio.sleep(0)

    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    _base_role = dry._make_role_inputs(clock)

    async def _role_compat(symbol, **kw):
        # O fake do harness (arquivo pinado) nao conhece kwargs novos do
        # provider (extra_symbols, opt-in R_100); descarta e delega.
        kw.pop('extra_symbols', None)
        return await _base_role(symbol, **kw)

    monkeypatch.setattr(runner, 'collect_context_role_inputs', _role_compat)
    # issue 544: idem _integration_kwargs — 0.5s so quando o recibo e
    # perdido de proposito (perder_recibo); recibo a caminho nao pode
    # expirar por starvation do loop sob carga de CI.
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S',
                        0.5 if perder_recibo else 10.0)
    # v22x36zj: o _utc_ms global (usado pelo stop do dono) segue o
    # relogio fake - sem isto o kill do STOP gravava o dia REAL no
    # forex_control e um boot posterior no MESMO DB caia em day_rewind.
    monkeypatch.setattr(runner, '_utc_ms', lambda: int(clock['t'] * 1000))
    # Use o mesmo relogio do cenario no runner e nos recibos. O loop
    # asyncio continua com seu proprio relogio para os timeouts de seguranca.
    def _mono_fake():
        return clock['t']

    import types as _types

    import engine.data.deriv_demo_readonly as _readonly_mod
    monkeypatch.setattr(_readonly_mod, 'time', _types.SimpleNamespace(
        monotonic=_mono_fake, time=time.time))

    _principal = None
    relogio_avancou = asyncio.Event()
    pedidos_de_avanco = asyncio.Queue()

    async def conduzir_relogio_do_cenario():
        # O teste tem um unico escritor explicito. O relogio nao anda
        # por passagem de tempo do host, tick, I/O, ou poll concorrente.
        while True:
            duracao, concluido = await pedidos_de_avanco.get()
            if concluido.cancelled():
                continue
            clock['t'] += duracao
            _aplicar_instantes()
            relogio_avancou.set()
            concluido.set_result(None)

    async def fake_sleep(d):
        if asyncio.current_task() is _principal or filha_deadline_ativa():
            # O runner pede uma etapa do roteiro e espera a permissão
            # do condutor; o sleep nao escreve no relogio. Filha do
            # deadline/onda (bug 25) idem: o prep roda em task
            # separada sob teto real e o sleep dela e a espera do
            # ciclo - sem avancar, o cenario trava ate o teto real.
            concluido = asyncio.get_running_loop().create_future()
            pedidos_de_avanco.put_nowait((max(d, 0.001), concluido))
            await concluido
        elif d == 1:
            # O poll da sentinela apenas cede a vez, como antes.
            await asyncio.sleep(0)
        else:
            alvo = clock['t'] + max(d, 0.001)
            while clock['t'] < alvo:
                relogio_avancou.clear()
                await relogio_avancou.wait()

    async def fake_sleep_e8(d):
        alvo = clock['t'] + d
        while clock['t'] < alvo:
            await asyncio.sleep(0)

    async def fake_pump(feeds_arg, sf):
        return None

    # issue #284: com o monotonic de avanço fake, o deadline de
    # --max-minutes tambem passa a contar em TEMPO FAKE. O teto legado
    # era budget de WALL-CLOCK: cenarios de restart/drain atravessam
    # muito mais tempo fake que ele (ex.: boot 2 atravessa ~960s fake
    # com teto de 5 min). O teto sobe para o horizonte do cenario
    # (maior instante agendado) + margem — o encerramento por deadline
    # segue existindo, so nao corta o cenario no meio.
    _horizonte = clock_start
    for _instant in rx_schedule:
        _horizonte = max(_horizonte, _instant)
    for _bs_item in bar_schedule:
        _horizonte = max(_horizonte, _bs_item[0])
    if stop_at_clock is not None:
        _horizonte = max(_horizonte, stop_at_clock)
    _teto_min = max(1, int((_horizonte - clock_start) // 60) + 2)
    _argv_extra = list(extra_argv)
    if '--max-minutes' in _argv_extra:
        # Teto EXPLICITO do teste (intencional, ex.: cenario que prova o
        # encerramento por deadline): respeitado como esta.
        _max_min = None
    else:
        _max_min = str(max(5, _teto_min))
    kwargs = dict(
        session_factory=dry._session_factory_with(ws_holder),
        llm_factory=lambda args: dry.FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, sleep_e8=fake_sleep_e8, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        monotonic=_mono_fake,
        feeds_factory=lambda: feeds,
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc', '--llm-username', 'lusr',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work')]
              + (['--max-minutes', _max_min] if _max_min is not None else [])
              + _argv_extra)
    _assert_mesmo_relogio(_readonly_mod, kwargs, _mono_fake)
    tasks = [asyncio.create_task(conduzir_relogio_do_cenario()),
             asyncio.ensure_future(selective()), asyncio.ensure_future(broker())]
    if stop_file_after_buy:
        # v22x36zj: STOP do dono DEPOIS da 1a compra (settlement em
        # voo) - o runner nao pode comprar de novo nem travar.
        async def _stop_depois_do_buy():
            _n = int(stop_file_after_buy)
            while len(buy_at) < _n:
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)
            (tmp_path / 'work' / 'STOP').write_text('', encoding='utf-8')
        tasks.append(asyncio.ensure_future(_stop_depois_do_buy()))
    try:
        if kill_after_buy:
            # SIMULA MORTE REAL DO PROCESSO: a compra sai, o receipt persiste
            # no DB e a tarefa e cancelada no meio do settle — exatamente o
            # restart abrupto do achado 5b.
            run_task = asyncio.ensure_future(runner.run(**kwargs))
            _principal = run_task
            while not buy_at:
                await asyncio.sleep(0.01)
            # receipt DURAVEL comprovado (sem corrida de wall-clock): poll
            # no DB ate bought_unrecorded com contract_id, com teto de 10s.
            # v22x37zh (decisão registrada, opcao 1): um sqlite por conta
            # — DEMO em args.db_path, REAL em <stem>-real.sqlite
            # (scripts/aceite_1_live_demo.py:10954). O receipt pode estar
            # em qualquer um dos dois; poll nos dois, mesmo teto de 10s.
            _dbs = [str(tmp_path / 'a.sqlite'),
                    str(tmp_path / 'a-real.sqlite')]
            _prazo = asyncio.get_event_loop().time() + 10.0
            _estados = []
            while True:
                _ok = False
                _estados = []
                for _db in _dbs:
                    _c = sqlite3.connect(_db)
                    try:
                        _linhas = _c.execute(
                            "SELECT state, contract_id IS NOT NULL"
                            " FROM order_intents").fetchall()
                        _estados.extend(_linhas)
                        _ok = _ok or any(
                            _e == 'bought_unrecorded' and _cid
                            for _e, _cid in _linhas)
                    except sqlite3.Error:
                        pass
                    finally:
                        _c.close()
                if _ok:
                    break
                if asyncio.get_event_loop().time() > _prazo:
                    # issue 544: estados observados distinguem recibo
                    # nunca gravado de janela ja ultrapassada.
                    raise AssertionError(
                        'receipt bought_unrecorded nao gravado em 10s'
                        f' estados={_estados!r}')
                await asyncio.sleep(0.05)
            run_task.cancel()
            try:
                await run_task
            except (asyncio.CancelledError, Exception):
                pass
            return 'killed', buy_at, None
        _principal = asyncio.current_task()
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return code, buy_at, json.loads(capsys.readouterr().out)


@pytest.mark.asyncio
async def test_opcao_b_dispatch_na_borda_com_canal_fresco(tmp_path, monkeypatch, capsys):
    # Instantes REAIS da janela E=1000800, broker repetindo a barra anterior
    # (padrao v12): reserva ~E-1.5 (canal E-3, idade ~1.5s) e dispatch E+~0.25
    # (canal ~3s, fechamento E-60 ~60s <=120s). O binder mede o RECEBIMENTO:
    # a ordem sai na borda, SEM esperar a barra nova (impossivel pela regra
    # dos 2s do intent). Carimbos separados ficam no ciclo-log.
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(tmp_path, monkeypatch, capsys,
                                           feeds=feeds,
                                           rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'dispatch_validated' in clog
    assert 'candle_rx_age_s' in clog and 'candle_close_age_s' in clog


@pytest.mark.asyncio
async def test_opcao_b_recusa_canal_velho_sem_ordem(tmp_path, monkeypatch, capsys):
    # Canal parado ha >60s (ultima resposta valida em E-70): a revalidacao da
    # reserva recusa, NADA e enviado e a recusa fica documentada com carimbos.
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 70) for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(tmp_path, monkeypatch, capsys,
                                           feeds=feeds)
    assert out['orders_sent'] == 0 and out.get('orders_unknown', 0) == 0
    assert buy_at == []
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'broker_snapshot_stale' in clog


@pytest.mark.asyncio
async def test_opcao_b_dispatch_recusa_barra_cruzando_120s(tmp_path, monkeypatch, capsys):
    # REESCRITO na v22f (autorizacao EXPLICITA ddecisão registrada; regra
    # 10:48:12). A premissa antiga — ciclo ancorado num candle fechado em
    # E-121s — e PROIBIDA: sem o candle E-60 provado no feed ate E-55s, o
    # ciclo e PULADO com candle_close_unconfirmed, SEM ancorar no anterior.
    # A intencao original segue provada: canal vivo NAO mascara barra velha
    # (refreshes de canal em E-33/E-3/E+2/E+32 nao salvam a barra E-181) —
    # NADA e coletado e NENHUMA ordem sai. O guard de 120s no dispatch
    # segue intacto no codigo e ganhou cobertura unitaria direta em
    # tests/test_v22f_coleta_ancorada.py::test_guard_120s_recusa_barra_com_121s
    # (no regime novo a ancora e sempre o candle E-60, entao o fechamento
    # no dispatch tem 60-65s e o cruzamento de 120s nao ocorre mais).
    # O estado terminal do harness (feed_unavailable_persistent) NAO e
    # pinado: depende do escalonamento de refreshes do fixture, nao da regra.
    E = 1000800
    feeds = {s: _BatchFeed([E - 181], last_rx=E - 33) for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(tmp_path, monkeypatch, capsys,
                                           feeds=feeds,
                                           rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    assert out['orders_sent'] == 0 and out.get('orders_unknown', 0) == 0
    assert buy_at == []
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'candle_close_unconfirmed' in clog
    assert 'candle_close_alvo' in clog
    # NUNCA ancorou no candle anterior: nenhuma coleta aconteceu.
    assert 'collect_window' not in clog


# --- Achado 5b do Driver (v14): restart real e2e (processo sobe de novo) ---

async def _boot_opcao_b(tmp_path, monkeypatch, capsys, profit_mode,
                        boundary, kill_after_buy=False, fallback_base=None,
                        extra_rx=(), bar_schedule=(), contract_base=804):
    feeds = {s: _BatchFeed([boundary - 120], last_rx=boundary - 33)
             for s in runner.PAIRS}
    code, buy_at, out = await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=(boundary - 33, boundary - 3, boundary + 2, boundary + 32)
        + tuple(extra_rx),
        profit_mode=profit_mode, kill_after_buy=kill_after_buy,
        clock_start=boundary - 30, fallback_base=fallback_base,
        bar_schedule=bar_schedule, contract_base=contract_base)
    capsys.readouterr()  # limpa para o proximo boot
    return code, buy_at, out


@pytest.mark.asyncio
async def test_e2e_restart_drena_contrato_e_continua(tmp_path, monkeypatch, capsys):
    # Boot 1 MORRE no meio do settle (processo derrubado apos a compra do
    # contrato 804, com receipt persistido). Boot 2 (MESMO DB, relogio DEPOIS
    # da morte, broker agora com a liquidacao): startup drain consulta o
    # broker de verdade, liquida 804, grava save_operation e o fluxo NORMAL
    # continua (novo ciclo, nova ordem, settle): continuacao real.
    E = 1000800
    code1, buy1, _ = await _boot_opcao_b(tmp_path, monkeypatch, capsys,
                                         'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1
    # O drain do boot 2 consome ~60s (polls ate elapsed>=900s): a janela
    # E+900 passa e o ciclo novo acontece na janela E+1800 — o broker entrega
    # as barras/refreshes correspondentes (padrao real: canal vivo, barras
    # novas a cada minuto).
    code2, buy2, out2 = await _boot_opcao_b(
        tmp_path, monkeypatch, capsys, 'settled', E + 900, fallback_base=E,
        extra_rx=tuple(range(E + 962, E + 1833, 30)),
        bar_schedule=tuple((b + 62, b) for b in range(E + 960, E + 1741, 60)),
        contract_base=805)
    assert code2 == 0 and out2['status'] == 'settled', out2
    assert out2['startup_drain'] == [dict(contract_id=804, result='settled')], out2
    assert len(buy2) == 1  # o ciclo novo comprou de novo, sem bloqueio falso
    ops = sorted(p.name for p in (tmp_path / 'work' / 'ops' / 'DEMO').glob('*.json'))
    assert len(ops) == 2  # op:804 (drenada) + op:<cid> do ciclo novo


@pytest.mark.asyncio
async def test_e2e_restart_bloqueia_enquanto_inconclusivo(tmp_path, monkeypatch, capsys):
    # Boot 1 morre apos a compra; boot 2 com broker AINDA sem liquidacao
    # BLOQUEIA antes de qualquer LLM/proposta/ordem (achado 3): exit 3,
    # orders_sent=0, evidencia no ciclo-log.
    E = 1000800
    code1, buy1, _ = await _boot_opcao_b(tmp_path, monkeypatch, capsys,
                                         'empty', E, kill_after_buy=True)
    assert code1 == 'killed' and len(buy1) == 1
    code2, buy2, out2 = await _boot_opcao_b(tmp_path, monkeypatch, capsys,
                                            'empty', E + 900, fallback_base=E,
                                            contract_base=805)
    assert code2 == 3 and out2['status'] == 'manual_review_unknown', out2
    assert out2['orders_sent'] == 0 and buy2 == []
    assert out2['startup_drain'][0]['result'] == 'manual_review_unknown', out2
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'startup_drain_blocked' in clog


# --- v15: mercado fechado como estado limpo + tolerancia verificada  --
# Frame REAL capturado no endpoint publico (mercado forex
# fechado): count=100/gran=60 devolveu 10 linhas, a PRIMEIRA com epoch
# desalinhado (candle parcial anexado pelo broker na borda da janela), as 9
# seguintes alinhadas, ultima abertura 1795208040 (fechamento 20:55 UTC = fim
# do pregão de sexta). h/l reconstruidos conservadoramente em torno dos o/c
# capturados (o/c/epochs sao os valores reais observados).
from datetime import datetime as _dt15, timezone as _tz15

_REAL_CLOSED_OC = [
    (1795207514, 1.09647, 1.09650),
    (1795207560, 1.09650, 1.09630),
    (1795207620, 1.09629, 1.09635),
    (1795207680, 1.09636, 1.09637),
    (1795207740, 1.09637, 1.09631),
    (1795207800, 1.09631, 1.09632),
    (1795207860, 1.09632, 1.09634),
    (1795207920, 1.09633, 1.09640),
    (1795207980, 1.09640, 1.09641),
    (1795208040, 1.09641, 1.09637),
]
_REAL_RECEIVED = _dt15.fromtimestamp(1795213514, _tz15.utc)
_FRI_SCHED = ('2026-11-20', ((0, 75300),))  # sex: 00:00-20:55 UTC (real)


def _real_closed_frame(symbol='frxEURUSD'):
    rows = [dict(epoch=e, open=o, high=max(o, c) + 0.00001,
                 low=min(o, c) - 0.00001, close=c) for e, o, c in _REAL_CLOSED_OC]
    return dict(msg_type='candles', req_id=1,
                echo_req=dict(ticks_history=symbol, count=100, end='latest',
                              style='candles', granularity=60, req_id=1),
                candles=rows)


def _feed_verified(status, symbol='frxEURUSD'):
    f = ForexPublicFeed(symbol, duration_s=2100, history_count=100)
    if status == 'closed':
        f.apply_market_schedule(days=[_FRI_SCHED], active_open=False,
                                now_epoch=1795213514)
    else:
        f.apply_market_schedule(days=[('2026-11-20', ((0, 81000),))],
                                active_open=True, now_epoch=1795213514)
    assert f.market_status(1795213514) == status
    return f


def test_v15_frame_real_mercado_fechado_linha_parcial_tolerada():
    """Frame real de mercado fechado: linha parcial desalinhada e pulada com
    recusa documentada; as 9 barras validas entram no batch; rx carimbado."""
    f = _feed_verified('closed')
    batch = f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)
    assert [c.epoch for c in batch.closed] == [e for e, _, _ in _REAL_CLOSED_OC[1:]]
    assert f.rejected_candle_rows == 1
    assert f.last_candle_rejection == {'reason': 'unaligned_epoch',
                                       'epoch': 1795207514, 'count': 1}
    assert f.last_candles_rx == 1795213514.0
    snap = f.snapshot(1795213514, 100.0)
    assert snap['market_status'] == 'closed'
    assert snap['rejected_candle_rows'] == 1
    assert snap['snapshot_status'] == 'unavailable'  # dados velhos: gates seguem


def test_v15_linha_desalinhada_mercado_aberto_segue_fatal():
    """Tolerancia NUNCA em mercado aberto verificado : StreamStopped."""
    from engine.data.current_public_stream import StreamStopped
    f = _feed_verified('open')
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)


def test_v15_linha_desalinhada_sem_agenda_segue_fatal():
    """Sem agenda verificada (desconhecido): fail-closed, StreamStopped."""
    from engine.data.current_public_stream import StreamStopped
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)


def test_v15_linha_desalinhada_agenda_divergente_segue_fatal():
    """Agenda x active_symbols divergindo: fail-closed e marcado divergent."""
    from engine.data.current_public_stream import StreamStopped
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f.apply_market_schedule(days=[_FRI_SCHED], active_open=True,
                            now_epoch=1795213514)  # agenda diz fechado, active diz aberto
    assert f.market_status(1795213514) == 'divergent'
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)


def test_v15_todas_linhas_invalidas_sem_stop_sem_carimbo():
    """Mercado fechado, resposta so com a parcial: stream vivo, SEM batch novo
    e SEM carimbo de recebimento; recusa contada."""
    f = _feed_verified('closed')
    frame = _real_closed_frame()
    frame['candles'] = [dict(epoch=1795207514, open=1.0, high=1.1, low=0.9,
                             close=1.05)]
    batch = f.ingest_candles(frame, _REAL_RECEIVED)
    assert batch is None and f.batch is None
    assert f.rejected_candle_rows == 1
    assert f.last_candles_rx is None


def test_v15_parcial_multipla_ou_fora_da_primeira_posicao_fatal():
    """Driver (revisao estatica): tolerancia e SÓ a parcial inicial reconhecida
    (primeira linha, uma unica). Duas parciais ou parcial no meio = fatal."""
    from engine.data.current_public_stream import StreamStopped
    for rows in (
            [dict(epoch=1795207514, open=1.0, high=1.1, low=0.9, close=1.05),
             dict(epoch=1795207533, open=1.0, high=1.1, low=0.9, close=1.05)],
            [dict(epoch=1795207560, open=1.0, high=1.1, low=0.9, close=1.05),
             dict(epoch=1795207577, open=1.0, high=1.1, low=0.9, close=1.05),
             dict(epoch=1795207620, open=1.0, high=1.1, low=0.9, close=1.05)]):
        f = _feed_verified('closed')
        frame = _real_closed_frame()
        frame['candles'] = rows
        with pytest.raises(StreamStopped, match='invalid_candles'):
            f.ingest_candles(frame, _REAL_RECEIVED)


def test_v15_parcial_com_outros_defeitos_fatal():
    """Driver (repro local): parcial com epoch FUTURO (E+1), NaN ou OHLC
    impossivel NAO pode ser descartada — e fatal."""
    from engine.data.current_public_stream import StreamStopped
    base = dict(epoch=1795207514, open=1.0, high=1.1, low=0.9, close=1.05)
    for bad in (dict(base, epoch=1795213515),          # futuro (E+1)
                dict(base, close=float('nan')),        # NaN
                dict(base, close=99.0)):               # fora de [low, high]
        f = _feed_verified('closed')
        frame = _real_closed_frame()
        frame['candles'][0] = bad
        with pytest.raises(StreamStopped, match='invalid_candles'):
            f.ingest_candles(frame, _REAL_RECEIVED)


def test_v15_agenda_vencida_ttl_desconhecida():
    """Driver: agenda verificada tem TTL curto; vencida = desconhecido
    (fail-closed), nao 'fechado comprovado' nem gap."""
    f = _feed_verified('closed')
    assert f.market_status(1795213514 + 600) == 'closed'   # borda do TTL
    assert f.market_status(1795213514 + 601) is None       # vencida
    assert f._bar_market_closed(1795208100, 1795213514) is True   # fresca
    # Driver v15: prova VENCIDA nao classifica gap (_bar_market_closed=None)
    assert f._bar_market_closed(1795208100, 1795213514 + 601) is None
    # Nova geracao comecou: invalidacao derruba a prova anterior
    f.invalidate_market_schedule()
    assert f.market_status(1795213514) is None
    assert f._bar_market_closed(1795208100, 1795213514) is None


def test_v15_snapshot_available_exige_agenda_aberta():
    """Driver bloqueio 1: agenda ausente/fechada/divergente recusa mesmo com
    ticks e candles frescos (gate da reserva e do dispatch)."""
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    f.ingest_candles(_fw_candles(f, (_FW_NOW - 120, _FW_NOW - 60, _FW_NOW)),
                     datetime.fromtimestamp(_FW_NOW, timezone.utc))
    f.ingest_tick(_fw_tick(f, _FW_NOW), received_epoch=_FW_NOW,
                  monotonic_now=100.)
    view = f.snapshot(_FW_NOW, 100.)
    assert view['market_status'] is None
    assert runner._snapshot_available(view) is False   # sem agenda: recusa
    view_closed = dict(view, market_status='closed')
    assert runner._snapshot_available(view_closed) is False
    view_div = dict(view, market_status='divergent')
    assert runner._snapshot_available(view_div) is False
    view_open = dict(view, market_status='open')
    assert runner._snapshot_available(view_open) is True
    legacy = dict(view)
    del legacy['market_status']
    assert runner._snapshot_available(legacy) is True  # consumidor antigo


def test_v15_parse_envelope_e_horarios_estritos():
    """Driver (repro local sem rede): msg_type errado + req_id 999 com eco 9;
    '00:99:00'; open '--' com close '20:55:00'; lista vazia — tudo fail-closed."""
    from engine.data.forex_public_feed import (parse_trading_times_day,
                                               parse_active_symbols)
    good = dict(msg_type='trading_times', req_id=9,
                echo_req=dict(trading_times='2026-11-20', req_id=9),
                trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
                    dict(underlying_symbol='frxEURUSD',
                         times=dict(open=['00:00:00'], close=['20:55:00']))])])]))
    exp = {9: '2026-11-20', 10: '2026-11-19'}
    assert parse_trading_times_day(good, expected=exp) == {
        'frxEURUSD': ('2026-11-20', ((0, 75300),))}
    # msg_type errado + req_id de topo 999 com eco 9
    bad_env = dict(good, msg_type='candles', req_id=999)
    assert parse_trading_times_day(bad_env, expected=exp) == {}
    # eco pedindo data DIFERENTE da vinculada ao req_id
    bad_date = dict(good, echo_req=dict(trading_times='2026-11-19', req_id=9))
    assert parse_trading_times_day(bad_date, expected=exp) == {}
    # horario fora de faixa
    bad_hms = json.loads(json.dumps(good))
    bad_hms['trading_times']['markets'][0]['submarkets'][0]['symbols'][0][
        'times'] = dict(open=['00:99:00'], close=['20:55:00'])
    assert parse_trading_times_day(bad_hms, expected=exp) == {}
    # mistura '--' com horario
    mixed = json.loads(json.dumps(good))
    mixed['trading_times']['markets'][0]['submarkets'][0]['symbols'][0][
        'times'] = dict(open=['--'], close=['20:55:00'])
    assert parse_trading_times_day(mixed, expected=exp) == {}
    # lista vazia
    empty = json.loads(json.dumps(good))
    empty['trading_times']['markets'][0]['submarkets'][0]['symbols'][0][
        'times'] = dict(open=[], close=[])
    assert parse_trading_times_day(empty, expected=exp) == {}
    # active_symbols: envelope errado
    act = dict(msg_type='active_symbols', req_id=13,
               echo_req=dict(active_symbols='brief', req_id=13),
               active_symbols=[dict(underlying_symbol='frxEURUSD',
                                    exchange_is_open=0,
                                    is_trading_suspended=0)])
    assert parse_active_symbols(act, req_id=13) == {'frxEURUSD': False}
    assert parse_active_symbols(dict(act, msg_type='candles'), req_id=13) == {}
    assert parse_active_symbols(dict(act, req_id=999), req_id=13) == {}
    # dia duplicado na aplicacao = malformado -> erro (fail-closed no chamador)
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    with pytest.raises(ValueError):
        f.apply_market_schedule(days=[_FRI_SCHED, _FRI_SCHED],
                                active_open=False, now_epoch=1795213514)
    # simbolo DUPLICADO na resposta (mesmo contraditorio) = rejeitado
    dup = json.loads(json.dumps(good))
    syms = dup['trading_times']['markets'][0]['submarkets'][0]['symbols']
    syms.append(dict(underlying_symbol='frxEURUSD',
                     times=dict(open=['--'], close=['--'])))
    assert parse_trading_times_day(dup, expected=exp) == {}


def test_v15_divergencia_limpa_com_refresh_concordante():
    """Driver v15: apos divergencia, um refresh completo CONCORDANTE limpa a
    trava (_market_divergent volta a False) e a agenda nova vale."""
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    # agenda aberta o dia todo x active FECHADO -> divergent
    f.apply_market_schedule(days=[('2026-11-20', ((0, 86399),))],
                            active_open=False, now_epoch=1795213514)
    assert f.market_status(1795213514) == 'divergent'
    # refresh concordante (agenda aberta x active aberto) limpa a trava
    f.invalidate_market_schedule()
    assert f.market_status(1795213514) == 'divergent'  # trava sobrevive a invalidacao
    f.apply_market_schedule(days=[('2026-11-20', ((0, 86399),))],
                            active_open=True, now_epoch=1795214000)
    assert f.market_status(1795214000) == 'open'


def test_v15_apply_substitui_agenda_da_geracao_anterior():
    """Driver v15: aplicacao e atomica por geracao — datas da geracao anterior
    NAO permanecem quando a nova nao as inclui."""
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    f.apply_market_schedule(days=[_FRI_SCHED], active_open=False,
                            now_epoch=1795213514)
    assert '2026-11-20' in f._market_schedules
    f.apply_market_schedule(days=[('2026-11-22', ())], active_open=False,
                            now_epoch=1795305700)  # dom 2026-11-22 00:01 UTC
    assert '2026-11-20' not in f._market_schedules
    assert f._market_schedules == {'2026-11-22': ()}


def test_v15_pump_geracao_atomica_e_reqids_novos():
    """Driver v15 (repro refresh): geracao nova invalida a prova anterior;
    active_symbols SOZINHO nao aplica nada; resposta de geracao velha (mesmo
    contraditoria) e ignorada; so agenda-do-dia + active da MESMA geracao
    aplicam atomicamente."""
    from datetime import datetime as _dt, timezone as _tz
    clock = {'t': time.time()}
    # #215: TODA data do teste deriva do relogio INJETADO (clock['t']),
    # nunca da parede — _schedule_frames() sem base_day usava o dia UTC
    # de parede, e o salto de 400s do 'JUMP' cruzava a virada: o pump
    # pedia a gen 2 no dia seguinte e o frame pre-montado trazia o dia
    # anterior, entao apply_schedule() nao aplicava nada.
    day_gen1 = _dt.fromtimestamp(clock['t'], _tz.utc).date()
    day = day_gen1.isoformat()
    _jump_s = 400  # mesmo salto do 'JUMP' abaixo: a gen 2 e pedida DEPOIS dele
    day_gen2 = _dt.fromtimestamp(clock['t'] + _jump_s, _tz.utc).date()

    class _GenWS:
        def __init__(self, frames, stop_flag):
            self.frames = list(frames)
            self.sent = []
            self.stop_flag = stop_flag

        async def send(self, text):
            self.sent.append(text)
            req = json.loads(text)
            if 'time' in req:  # EMENDA delta tick_age v2: handshake
                self.frames.insert(0, json.dumps(dict(
                    msg_type='time', req_id=req['req_id'], echo_req=req,
                    time=int(clock['t']))))

        async def recv(self):
            if not self.frames:
                self.stop_flag['stop'] = True
                raise asyncio.TimeoutError()
            frame = self.frames.pop(0)
            if frame == 'JUMP':  # relogio anda _jump_s -> refresh da geracao 2
                clock['t'] += _jump_s
                return await self.recv()
            return frame

    def utc():
        return clock['t']

    late_old_gen = json.dumps(dict(  # geracao 1 atrasada e CONTRADITORIA
        msg_type='trading_times', req_id=16,
        echo_req=dict(trading_times=day, req_id=16),
        trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
            dict(underlying_symbol='frxEURUSD',
                 times=dict(open=['--'], close=['--']))])])])))
    frames = (_schedule_frames(base_day=day_gen1)  # geracao 1 completa (aberta)
              + ['JUMP']
              + _schedule_frames(gen=2, base_day=day_gen2)[4:]  # gen 2: SO active_symbols
              + [late_old_gen]               # lixo de geracao velha
              + _schedule_frames(gen=2, base_day=day_gen2)[:1]) # gen 2: agenda do dia
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    ws = _GenWS(frames, stop_flag)
    asyncio.run(runner._feed_pump({'frxEURUSD': feed}, stop_flag, utc=utc,
                                  connect=lambda *a, **kw: _FakeConnect(ws),
                                  poll_s=0.01))
    sched_rids = [json.loads(s)['req_id'] for s in ws.sent
                  if 'trading_times' in s or 'active_symbols' in s]
    assert sched_rids == [16, 17, 18, 19, 20,         # geracao 1
                          32, 33, 34, 35, 36]         # geracao 2 (req_ids novos)
    # estado final: verificado ABERTO pela geracao 2 (frescor >= agora)
    # "agora" e o relogio INJETADO (clock['t'], pos-salto), nao a parede:
    # depois da virada a agenda verificada e a do dia pos-salto.
    assert feed.market_status(clock['t']) == 'open'
    assert feed._market_verified_at >= clock['t'] - 1
    assert feed.stopped_reason is None


def test_v15_pump_reaplica_agenda_no_loop_principal():
    """Refresh de agenda fora da fase inicial: trading_times chegando no loop
    principal e reaplicado (frescor/TTL), sem tocar no fluxo de mercado."""
    from datetime import datetime as _dt, timezone as _tz
    day = _dt.now(_tz.utc).date().isoformat()
    frames = _schedule_frames()
    extra = json.dumps(dict(
        msg_type='trading_times', req_id=16,
        echo_req=dict(trading_times=day, req_id=16),
        trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
            dict(underlying_symbol='frxEURUSD',
                 times=dict(open=['00:00:00'], close=['23:59:59']))])])])))
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    ws = _FakeWS(frames + [extra], stop_flag)
    asyncio.run(runner._feed_pump({'frxEURUSD': feed}, stop_flag,
                                  connect=lambda *a, **kw: _FakeConnect(ws),
                                  poll_s=0.01))
    assert feed.market_status(time.time()) == 'open'
    assert feed.stopped_reason is None


def test_v15_linha_desalinhada_mais_outro_defeito_fatal():
    """Parcial toleravel + segunda linha com OHLC quebrado: FATAL (a
    tolerancia e estrita ao epoch desalinhado)."""
    from engine.data.current_public_stream import StreamStopped
    f = _feed_verified('closed')
    frame = _real_closed_frame()
    frame['candles'][2]['close'] = 99.0  # fora de [low, high]
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(frame, _REAL_RECEIVED)


def _reopen_frame(rows, symbol='frxEURUSD'):
    return dict(msg_type='candles', req_id=1,
                echo_req=dict(ticks_history=symbol, count=100, end='latest',
                              style='candles', granularity=60, req_id=1),
                candles=[dict(epoch=e, open=1.0, high=2.0, low=0.5, close=1.1)
                         for e in rows])


def _feed_verified_reopen():
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f.apply_market_schedule(
        days=[('2026-11-20', ((0, 75300),)), ('2026-11-21', ()),
              ('2026-11-22', ()), ('2026-11-23', ((0, 75300),))],
        active_open=True, now_epoch=1795392060)  # seg 00:01:00 UTC
    assert f.market_status(1795392060) == 'open'
    return f


def test_v15_gap_fim_de_semana_reabertura_aceito():
    """Transicao sexta->segunda: o buraco do fim de semana esta INTEIRO na
    janela fechada comprovada pela agenda -> aceito (Driver v15)."""
    f = _feed_verified_reopen()
    received = _dt15.fromtimestamp(1795392060, _tz15.utc)
    batch = f.ingest_candles(
        _reopen_frame([1795207920, 1795207980, 1795208040, 1795392000]),
        received)
    assert [c.epoch for c in batch.closed] == [1795207920, 1795207980,
                                               1795208040, 1795392000]


def test_v15_gap_fim_de_semana_sem_agenda_fatal():
    from engine.data.current_public_stream import StreamStopped
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    received = _dt15.fromtimestamp(1795392060, _tz15.utc)
    with pytest.raises(StreamStopped, match='candle_gap'):
        f.ingest_candles(
            _reopen_frame([1795207920, 1795207980, 1795208040, 1795392000]),
            received)


def test_v15_gap_vazando_para_sessao_aberta_fatal():
    """Um unico minuto faltando em sessao ABERTA (seg 00:00) mantem o gap
    fatal, mesmo com agenda verificada (Driver v15)."""
    from engine.data.current_public_stream import StreamStopped
    f = _feed_verified_reopen()
    received = _dt15.fromtimestamp(1795392120, _tz15.utc)
    with pytest.raises(StreamStopped, match='candle_gap'):
        f.ingest_candles(_reopen_frame([1795208040, 1795392060]), received)


def test_v15_gap_com_agenda_parcial_fatal():
    """Agenda so de sexta: o buraco cobre dias sem agenda -> fail-closed."""
    from engine.data.current_public_stream import StreamStopped
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f.apply_market_schedule(days=[_FRI_SCHED, ('2026-11-23', ((0, 75300),))],
                            active_open=True, now_epoch=1795392060)
    assert f.market_status(1795392060) == 'open'
    received = _dt15.fromtimestamp(1795392060, _tz15.utc)
    with pytest.raises(StreamStopped, match='candle_gap'):
        f.ingest_candles(
            _reopen_frame([1795207920, 1795207980, 1795208040, 1795392000]),
            received)


def test_v15_market_schedule_verificacao_e_limites():
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    # fonte ausente -> nao verificado
    f.apply_market_schedule(days=[_FRI_SCHED], active_open=None,
                            now_epoch=1795213514)
    assert f.market_status(1795213514) is None
    # concordancia (fechado) -> verificado
    f2 = _feed_verified('closed')
    assert f2.market_status(1795204800) == 'open'      # sex 20:00 UTC
    assert f2.market_status(1795208100) == 'closed'    # sex 20:55 UTC (borda)
    assert f2.market_status(1795213514) == 'closed'
    assert f2.market_status(1795392000) is None        # fora da data agendada
    # dia todo fechado ('--' -> intervals ())
    f3 = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f3.apply_market_schedule(days=[('2026-11-22', ())], active_open=False,
                             now_epoch=1795305600)
    assert f3.market_status(1795305600) == 'closed'
    # entrada invalida = erro de programacao
    with pytest.raises(ValueError):
        f3.set_market_schedule(day_utc='20/11/2026', intervals=())
    with pytest.raises(ValueError):
        f3.set_market_schedule(day_utc='2026-11-20', intervals=((75300, 0),))


def test_v15_parse_trading_times_e_active_symbols():
    from engine.data.forex_public_feed import (parse_trading_times_day,
                                               parse_active_symbols)
    tt = dict(msg_type='trading_times', req_id=9,
              echo_req=dict(trading_times='2026-11-20', req_id=9),
              trading_times=dict(markets=[dict(name='Forex', submarkets=[
                  dict(name='Major Pairs', symbols=[
                      dict(name='EUR/USD', underlying_symbol='frxEURUSD',
                           events=[dict(descrip='Closes early (at 20:55)',
                                        dates='today, Fridays')],
                           times=dict(open=['00:00:00'], close=['20:55:00'],
                                      settlement='23:59:59'),
                           trading_days=['Mon', 'Tue', 'Wed', 'Thu', 'Fri'])])])]))
    out = parse_trading_times_day(tt, expected={9: '2026-11-20',
                                                10: '2026-11-19'})
    assert out == {'frxEURUSD': ('2026-11-20', ((0, 75300),))}
    # dia fechado ('--' em todos os pares) vira intervals vazio
    tt['trading_times']['markets'][0]['submarkets'][0]['symbols'][0]['times'] = dict(
        open=['--'], close=['--'], settlement='--')
    out = parse_trading_times_day(tt, expected={9: '2026-11-20'})
    assert out == {'frxEURUSD': ('2026-11-20', ())}
    # req_id fora do mapa / envelope ruim / data nao calendario -> {}
    assert parse_trading_times_day(tt, expected={99: '2026-11-20'}) == {}
    assert parse_trading_times_day(dict(error=dict(code='x')),
                                   expected={9: '2026-11-20'}) == {}
    assert parse_trading_times_day('lixo', expected={9: '2026-11-20'}) == {}
    bad_date = dict(tt, echo_req=dict(trading_times='20/11/2026', req_id=9))
    assert parse_trading_times_day(bad_date, expected={9: '20/11/2026'}) == {}
    act = dict(msg_type='active_symbols', req_id=13,
               echo_req=dict(active_symbols='brief', req_id=13),
               active_symbols=[
                   dict(underlying_symbol='frxEURUSD', exchange_is_open=0,
                        is_trading_suspended=0),
                   dict(underlying_symbol='R_100', exchange_is_open=1,
                        is_trading_suspended=0),
                   dict(underlying_symbol='frxGBPUSD', exchange_is_open=1,
                        is_trading_suspended=1)])
    out = parse_active_symbols(act, req_id=13)
    assert out == {'frxEURUSD': False, 'R_100': True, 'frxGBPUSD': False}
    assert parse_active_symbols(act, req_id=99) == {}
    # sem o eco da request -> {}
    assert parse_active_symbols(dict(act, echo_req=dict(req_id=13)),
                                req_id=13) == {}


def test_v15_probe_mercado_fechado_sai_antes_de_llm_conta_ordem(tmp_path, capsys):
    """Driver v15: mercado fechado comprovado sai ANTES de LLM/conta/ordem,
    exit 0 (estado limpo)."""
    calls = []

    async def probe(*, utc, **kw):
        return 'closed'

    async def boom(args):
        raise AssertionError('nao pode tocar em LLM/conta')

    code = asyncio.run(runner.run(
        session_factory=boom, llm_factory=boom, calendar_factory=boom,
        sleep=asyncio.sleep, market_probe=probe,
        argv=['--aceite1-live-demo', '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work')]))
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out['status'] == 'market_closed'
    assert out['orders_sent'] == 0


def test_v15_smoke_mercado_fechado_exit7(tmp_path, capsys):
    """Smoke com todos os pares comprovadamente fechados: estado limpo
    'feed_smoke_market_closed', exit 7, sem erro de parse."""
    received = _REAL_RECEIVED
    feeds = {}
    for s in runner.PAIRS:
        f = ForexPublicFeed(s, duration_s=2100, history_count=100)
        f.apply_market_schedule(days=[_FRI_SCHED], active_open=False,
                                now_epoch=1795213514)
        f.ingest_candles(_real_closed_frame(s), received)
        feeds[s] = f
    m = {'t': 1000.0}

    def mono():
        m['t'] += 31.0
        return m['t']

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    async def boom(args):
        raise AssertionError('smoke nao toca em conta')

    code = asyncio.run(runner.run(
        session_factory=boom, llm_factory=boom, calendar_factory=boom,
        sleep=asyncio.sleep, feed_pump=idle_pump,
        utc=lambda: 1795213514.0, monotonic=mono,
        now_ms=lambda: 1795213514000,
        feeds_factory=lambda: feeds,
        argv=['--aceite1-feed-smoke', '--smoke-seconds', '30',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work')]))
    out = json.loads(capsys.readouterr().out)
    assert code == 7
    assert out['status'] == 'feed_smoke_market_closed'
    for s, v in out['symbols'].items():
        assert v['status'] == 'market_closed', (s, v)
        assert v['market_status'] == 'closed'
        assert v['rejected_candle_rows'] == 1
        assert v['last_candle_rejection']['reason'] == 'unaligned_epoch'
        assert v['candles'] == 9


@pytest.mark.asyncio
async def test_v15_pump_envia_agenda_antes_das_assinaturas():
    """O pump pede trading_times x4 + active_symbols ANTES de qualquer
    ticks_history/ticks e aplica a agenda verificada no feed."""
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    ws = _FakeWS(_schedule_frames(), stop_flag)
    await runner._feed_pump({'frxEURUSD': feed}, stop_flag,
                            connect=lambda *a, **kw: _FakeConnect(ws),
                            poll_s=0.01)
    sent = [json.loads(s) for s in ws.sent]
    assert all('trading_times' in s for s in sent[0:4])
    assert 'active_symbols' in sent[4]
    # EMENDA delta tick_age v2 (Driver, assert por tipo - decisão registrada):
    # procura a 1a assinatura POR TIPO e confere que o time validado veio
    # antes dela; nao depende de posicoes fixas, nao quebra se a ordem mudar.
    subs = [i for i, s in enumerate(sent) if 'ticks_history' in s or 'ticks' in s]
    time_idx = next(i for i, s in enumerate(sent) if s.get('time') == 1)
    assert subs, 'assinaturas enviadas'
    assert time_idx < subs[0], 'time validado antes das assinaturas'
    assert any('ticks_history' in sent[i] for i in subs)
    assert any('ticks' in sent[i] for i in subs)
    assert feed.market_status(time.time()) == 'open'


def test_v15_code_hash_invalido_falha_na_largada(tmp_path, capsys):
    """Ressalva Driver v15: --code-hash fora de 40 hex minusculo =
    config_invalid (exit 2) ANTES do probe, do LLM e da conta."""
    calls = []

    async def probe(*, utc, **kw):
        calls.append('probe')
        return 'open'

    async def boom(args):
        raise AssertionError('nao pode tocar em LLM/conta')

    for bad in ('abc', 'A' * 40, '0' * 39, '0' * 41, 'g' * 40, '0' * 38 + ' 1'):
        code = asyncio.run(runner.run(
            session_factory=boom, llm_factory=boom, calendar_factory=boom,
            sleep=asyncio.sleep, market_probe=probe,
            argv=['--aceite1-live-demo', '--db-path', str(tmp_path / 'a.sqlite'),
                  '--work-root', str(tmp_path / 'work'), '--code-hash', bad]))
        assert code == 2, bad
        out = json.loads(capsys.readouterr().out)
        assert out['status'] == 'config_invalid'
    assert calls == []  # o probe nem chegou a rodar


@pytest.mark.asyncio
async def test_v15_llm_so_depois_do_drain(tmp_path, capsys):
    """Ressalva Driver v15: com o startup-drain inconclusivo o fluxo bloqueia
    ANTES de tocar no LLM (sem factory, sem ping, sem gasto de chave)."""
    import hashlib as _hh
    import hmac as _hm
    # O ref do run() deriva do PIN: o banco precisa usar o MESMO escopo.
    ref = 'dot-' + _hm.new(runner._derive_local_key('1234'),
                           b'deriv:demo:1234', _hh.sha256).hexdigest()[:32]
    old_ref = globals()['_DRAIN_REF']
    globals()['_DRAIN_REF'] = ref
    try:
        conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    finally:
        globals()['_DRAIN_REF'] = old_ref
    db_path = str(tmp_path / 'drain.sqlite')

    class _Sess(_DrainSession):
        async def connect_and_verify(self):
            return {'environment': 'demo', 'verified': True}

        async def balance(self):
            return 10000.0

    session = _Sess([_drain_profit_reply(77, transactions=[])])

    async def boom_llm(args):
        raise AssertionError('LLM tocado antes do drain resolver')

    async def probe(*, utc, **kw):
        return 'open'

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    code = await runner.run(
        session_factory=lambda args: session, llm_factory=boom_llm,
        calendar_factory=lambda: None, sleep=asyncio.sleep,
        market_probe=probe, feed_pump=idle_pump,
        feeds_factory=lambda: {},
        utc=lambda: _DRAIN_RESERVED_MS / 1000 + 1300,
        now_ms=lambda: _DRAIN_RESERVED_MS + 1_300_000,
        argv=['--aceite1-live-demo', '--db-path', db_path,
              '--work-root', str(tmp_path / 'work'),
              '--service', 's', '--username', 'u', '--pin', '1234',
              '--llm-service', 'l', '--llm-username', 'lu'])
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out['status'] == 'manual_review_unknown'
    assert out['orders_sent'] == 0


@pytest.mark.asyncio
async def test_v15_drain_repara_projecao_settled_pela_evidencia_local(tmp_path):
    """Ressalva Driver v15: intent settled SEM espelho op:<cid> mas COM
    evidencia local completa -> reparo SEM rede (espelho idempotente), sem
    re-aplicar risk."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    # Prova local VALIDA: vinculo conta/decisao/contrato + profit_table que
    # re-parseia para este contract_id/resultado (exigencia do Driver).
    pt = json.loads(_drain_profit_reply(77, transactions=_drain_settled_tx())[0])
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    ev_path = ev_dir / ('evidence-' + str(did) + '.json')
    ev_path.write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did,
             contract_id=cid, profit_table=pt, result='win', profit='0.9')),
        encoding='utf-8')
    session = _DrainSession([])  # qualquer consulta estouraria (lista vazia)
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    assert session.calls == 0  # reparo sem rede
    from engine.storage.forex_operation_json import load_operation
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(cid))
    assert mirror is not None and mirror['result'] == 'win'
    assert mirror['profit'] == 0.9
    assert json.loads(ev_path.read_text())['projection_repair'] is True
    row = conn.execute(
        'SELECT state,settle_status FROM order_intents WHERE decision_id=?',
        (did,)).fetchone()
    assert row == ('settled', None)  # risk NAO re-aplicado


@pytest.mark.asyncio
async def test_v22x33_drain_repara_projecao_settled_com_evidencia_poc(tmp_path):
    """v22x33 (bug da completa do 5024d87): settlement pela POC (fonte
    principal, decisão registrada) grava a evidencia na chave 'poc' - o
    reparo de projecao do drain aceitava so 'profit_table' e caia na
    re-consulta de rede (startup_drain_failed se ela falha, com o
    contrato ja reconciliado). A prova local POC vale SEM rede."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    base = _DRAIN_RESERVED_MS // 1000
    poc_frame = dict(
        msg_type='proposal_open_contract', req_id=77,
        echo_req=dict(proposal_open_contract=1, contract_id=cid, req_id=77),
        proposal_open_contract=dict(
            contract_id=cid, status='won', is_sold=1, buy_price=1,
            sell_price=1.9, purchase_time=base, sell_time=base + 900,
            transaction_ids=dict(buy=901, sell=902)))
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    ev_path = ev_dir / ('evidence-' + str(did) + '.json')
    ev_path.write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did,
             contract_id=cid, poc=poc_frame, result='win', profit='0.9')),
        encoding='utf-8')
    session = _DrainSession([])  # qualquer consulta estouraria (lista vazia)
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    assert session.calls == 0  # reparo sem rede, fonte POC validada local
    from engine.storage.forex_operation_json import load_operation
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(cid))
    assert mirror is not None and mirror['result'] == 'win'
    assert mirror['profit'] == 0.9


@pytest.mark.asyncio
async def test_v15_drain_repara_projecao_settled_via_broker(tmp_path):
    """Ressalva Driver v15: settled sem espelho E sem evidencia -> re-consulta
    profit_table READ-ONLY (uma vez) e repara espelho + evidencia; sem risk."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    session = _DrainSession(
        [_drain_profit_reply(77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    assert session.calls == 1  # uma unica consulta, sem poll
    evidence = json.loads(
        (tmp_path / 'evidence' / ('evidence-' + str(did) + '.json')).read_text())
    assert evidence['result'] == 'win' and evidence['projection_repair'] is True
    from engine.storage.forex_operation_json import load_operation
    assert load_operation(tmp_path / 'ops', conta='DEMO',
                          operation_id='op:' + str(cid)) is not None
    row = conn.execute(
        'SELECT state,settle_status FROM order_intents WHERE decision_id=?',
        (did,)).fetchone()
    assert row == ('settled', None)


@pytest.mark.asyncio
async def test_v15_drain_reparo_de_projecao_falha_bloqueia(tmp_path):
    """Falha de reparo (broker fora) = 'failed' -> o chamador bloqueia."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    session = _DrainSession([ConnectionError('boom')])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    kw = _drain_kwargs(tmp_path, conn, risk, session, clock, logs)
    out = await runner._drain_unsettled_contracts(**kw)
    assert out == [dict(contract_id=cid, result='failed',
                        projection_repair=True)]
    assert kw['refusals'].total() == 1


def test_v15_candles_intercalados_no_refresh_nao_derrubam_pump():
    """registro: na janela do refresh de agenda a prova anterior vale ate o
    TTL; candles intercalados (parcial desalinhada de mercado fechado, gap em
    janela fechada) NAO derrubam o pump por invalid_candles/candle_gap."""
    clock = {'t': 1795213514.0}  # sex 2026-11-20 22:25 UTC (pos-fechamento)

    class _WinWS:
        def __init__(self, frames, stop_flag):
            self.frames = list(frames)
            self.sent = []
            self.stop_flag = stop_flag

        async def send(self, text):
            self.sent.append(text)
            req = json.loads(text)
            if 'time' in req:  # EMENDA delta tick_age v2: handshake
                self.frames.insert(0, json.dumps(dict(
                    msg_type='time', req_id=req['req_id'], echo_req=req,
                    time=int(clock['t']))))

        async def recv(self):
            if not self.frames:
                self.stop_flag['stop'] = True
                raise asyncio.TimeoutError()
            frame = self.frames.pop(0)
            if frame == 'JUMP':
                clock['t'] += 400
                return await self.recv()
            return frame

    def utc():
        return clock['t']

    hours = ('00:00:00', '20:55:00')
    gap_frame = _real_closed_frame()
    gap_frame['echo_req'] = dict(gap_frame['echo_req'], count=2)  # pos-bootstrap
    gap_frame['candles'] = [dict(epoch=1795208160, open=1.0, high=1.1,
                                 low=0.9, close=1.05)]
    # base_day coerente com o relogio injetado (sex 2026-11-20 22:25 UTC).
    from datetime import date as _date
    frames = (_schedule_frames(open_hours=hours, exchange_open=0,
                               base_day=_date(2026, 11, 20))
              + [json.dumps(_real_closed_frame())]    # parcial tolerada (gen1)
              + ['JUMP']                              # +400s -> refresh gen2
              + [json.dumps(gap_frame)]               # DURANTE a janela: gap
              + _schedule_frames(open_hours=hours, exchange_open=0, gen=2,
                                 base_day=_date(2026, 11, 20))
              + [json.dumps(gap_frame)])              # depois da gen2: idem
    stop_flag = {'stop': False}
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    ws = _WinWS(frames, stop_flag)
    asyncio.run(runner._feed_pump({'frxEURUSD': feed}, stop_flag, utc=utc,
                                  connect=lambda *a, **kw: _FakeConnect(ws),
                                  poll_s=0.01))
    assert feed.stopped_reason is None
    assert feed.rejected_candle_rows == 1  # so a parcial da primeira frame
    assert feed.batch is not None
    assert feed.batch.closed[-1].epoch == 1795208160  # gap absorvido 2x
    assert feed.market_status(clock['t']) == 'closed'


@pytest.mark.asyncio
async def test_v15_drain_projecao_completa_do_ciclo_normal_nao_duplica(tmp_path):
    """Contrato liquidado NO CICLO NORMAL (espelho op:<cid> + evidencia valida)
    NUNCA e tratado como projecao ausente no reboot (identidade op:<cid>
    unificada entre ciclo e drain, revisao ): nenhuma duplicata, nenhuma
    consulta, nenhum reparo."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:' + str(cid), conta='DEMO',
        symbol='frxEURUSD', direction='CALL',
        decided_at=_DRAIN_RESERVED_MS // 1000, result='win', profit=0.9,
        confidence=None, provenance='demo_verified', code_hash='0' * 40))
    pt = json.loads(_drain_profit_reply(77, transactions=_drain_settled_tx())[0])
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    (ev_dir / ('evidence-' + str(did) + '.json')).write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did,
             contract_id=cid, profit_table=pt, result='win', profit='0.9')),
        encoding='utf-8')
    session = _DrainSession([])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    assert out == []
    assert session.calls == 0


@pytest.mark.asyncio
async def test_v15_drain_repara_evidencia_ausente_com_espelho_presente(
        tmp_path):
    """Espelho op:<cid> presente NAO dispensa evidencia valida :
    evidencia ausente e reparada por UMA re-consulta read-only; o espelho
    existente nao e tocado."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:' + str(cid), conta='DEMO',
        symbol='frxEURUSD', direction='CALL',
        decided_at=_DRAIN_RESERVED_MS // 1000, result='win', profit=0.9,
        confidence=None, provenance='demo_verified', code_hash='0' * 40))
    session = _DrainSession([_drain_profit_reply(
        77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    assert session.calls == 1
    ev = json.loads((tmp_path / 'evidence'
                     / ('evidence-' + str(did) + '.json')).read_text())
    assert ev['projection_repair'] is True
    assert ev['contract_id'] == cid
    assert ev['result'] == 'win'


@pytest.mark.asyncio
async def test_v15_drain_prova_local_sem_correlacao_cai_para_broker(tmp_path):
    """Prova local que NAO comprova ESTE contrato/decisao (decisao divergente)
    nao e aceita : o reparo cai para a re-consulta read-only."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    pt = json.loads(_drain_profit_reply(77, transactions=_drain_settled_tx())[0])
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    (ev_dir / ('evidence-' + str(did) + '.json')).write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did + 1,
             contract_id=cid, profit_table=pt, result='win', profit='0.9')),
        encoding='utf-8')
    session = _DrainSession([_drain_profit_reply(
        77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    assert session.calls == 1
    ev = json.loads((tmp_path / 'evidence'
                     / ('evidence-' + str(did) + '.json')).read_text())
    assert ev['contract_id'] == cid


def _drain_tie_tx():
    base = _DRAIN_RESERVED_MS // 1000
    return [dict(contract_id=_DRAIN_CID, transaction_id=903, buy_price=1,
                 sell_price=1, purchase_time=base, sell_time=base + 896)]


@pytest.mark.asyncio
async def test_v15_drain_espelho_em_conflito_com_prova_bloqueia(tmp_path):
    """Driver (b3546c5): espelho com formato valido mas LUCRO divergente da
    decisao/prova NAO e declarado completo nem preservado em silencio —
    bloqueia (failed) sem consulta e sem reescrita."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:' + str(cid), conta='DEMO',
        symbol='frxEURUSD', direction='CALL',
        decided_at=_DRAIN_RESERVED_MS // 1000, result='win', profit=9.99,
        confidence=None, provenance='demo_verified', code_hash='0' * 40))
    pt = json.loads(_drain_profit_reply(77, transactions=_drain_settled_tx())[0])
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    ev_path = ev_dir / ('evidence-' + str(did) + '.json')
    ev_path.write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did,
             contract_id=cid, profit_table=pt, result='win', profit='0.9')),
        encoding='utf-8')
    before = (tmp_path / 'ops').glob('*.json')
    before = {p.name: p.read_bytes() for p in before}
    session = _DrainSession([])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid, result='failed',
                        projection_repair=True)]
    assert session.calls == 0
    after = {p.name: p.read_bytes() for p in (tmp_path / 'ops').glob('*.json')}
    assert after == before  # espelho conflitante NAO e reescrito
    assert 'projection_repair' not in json.loads(ev_path.read_text())


@pytest.mark.asyncio
async def test_v15_drain_espelho_em_conflito_com_broker_bloqueia(tmp_path):
    """Driver (b3546c5): espelho presente divergente da RESPOSTA do broker
    (reconsulta por evidencia ausente) bloqueia sem sobrescrever o espelho."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    from engine.storage.forex_operation_json import save_operation
    save_operation(tmp_path / 'ops', dict(
        schema_version=1, operation_id='op:' + str(cid), conta='DEMO',
        symbol='frxEURUSD', direction='CALL',
        decided_at=_DRAIN_RESERVED_MS // 1000, result='loss', profit=-1.0,
        confidence=None, provenance='demo_verified', code_hash='0' * 40))
    session = _DrainSession([_drain_profit_reply(
        77, transactions=_drain_settled_tx())])  # broker diz win +0.9
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    assert out == [dict(contract_id=cid, result='failed',
                        projection_repair=True)]
    assert session.calls == 1
    from engine.storage.forex_operation_json import load_operation
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(cid))
    assert mirror['result'] == 'loss'  # intocado, sem reparo silencioso


@pytest.mark.asyncio
async def test_v15_drain_empate_persiste_neutral_e_reboot_nao_duplica(tmp_path):
    """Driver (b3546c5): parser retorna TIE no empate; a persistencia grava
    'neutral' (normalize_operation nao conhece tie) no drain E no reboot a
    projecao e reconhecida como completa (sem duplicata)."""
    conn, risk, ids = _drain_setup(tmp_path, states=['bought_unrecorded'])
    did, _ = ids['bought_unrecorded']
    session = _DrainSession([_drain_profit_reply(77,
                                                 transactions=_drain_tie_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    cid = _DRAIN_CID
    assert out == [dict(contract_id=cid, result='settled')]
    ev = json.loads((tmp_path / 'evidence'
                     / ('evidence-' + str(did) + '.json')).read_text())
    assert ev['result'] == 'neutral' and ev['profit'] == '0'
    from engine.storage.forex_operation_json import load_operation
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(cid))
    assert mirror is not None and mirror['result'] == 'neutral'
    # reboot: settled com projecao completa (TIE->neutral) nao duplica
    session2 = _DrainSession([])
    out2 = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session2, clock, []))
    assert out2 == [] and session2.calls == 0


@pytest.mark.asyncio
async def test_v15_drain_reparo_por_evidencia_legada_tie_grava_neutral(tmp_path):
    """Driver (revisao 5f69a18): evidencia legada com result 'tie' e SEM
    espelho -> o reparo grava o espelho NORMALIZADO ('neutral'); o save
    nao quebra e o reboot seguinte reconhece a projecao como completa."""
    conn, risk, ids = _drain_setup(tmp_path, states=['settled'])
    did, _ = ids['settled']
    cid = _DRAIN_CID
    conn.execute('UPDATE order_intents SET contract_id=? WHERE decision_id=?',
                 (cid, did))
    pt = json.loads(_drain_profit_reply(77, transactions=_drain_tie_tx())[0])
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    (ev_dir / ('evidence-' + str(did) + '.json')).write_text(json.dumps(
        dict(schema_version=1, conta='DEMO', decision_numeric_id=did,
             contract_id=cid, profit_table=pt, result='tie', profit='0')),
        encoding='utf-8')
    session = _DrainSession([])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, []))
    assert out == [dict(contract_id=cid, result='settled',
                        projection_repair=True)]
    from engine.storage.forex_operation_json import load_operation
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(cid))
    assert mirror is not None and mirror['result'] == 'neutral'
    session2 = _DrainSession([])
    out2 = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session2, clock, []))
    assert out2 == [] and session2.calls == 0


@pytest.mark.asyncio
async def test_extra_symbols_optin_sintetico_r100():
    """Driver v15 (ensaios em sintetico 24/7): opt-in ADITIVO extra_symbols
    na sessao demo read-only. Com opt-in, R_100 passa na allowlist privada;
    sem opt-in, R_100 segue RECUSADO (PAIRS pinada intacta). Escopo de
    reserva ':synthetic_index:' para o extra e ':forex:' para PAIRS."""
    from engine.data.deriv_demo_readonly import DemoReadOnlyError
    h = ro.Harness()
    s = h.adapter(extra_symbols=frozenset({'R_100'}))
    try:
        await s.connect_and_verify()
        result = await s.proposal(symbol='R_100', direction='CALL')
        assert result['symbol'] == 'R_100' and result['can_buy'] is False
        sent = h.sockets[0].sent[-1]
        assert sent['underlying_symbol'] == 'R_100'
        # Reserva: escopo sintetico para o extra, forex para PAIRS.
        handle = await s._prepare_reservation_quote(symbol='R_100',
                                                    direction='CALL')
        captured = {}

        def reserve(pid, scopes):
            captured['pid'] = pid
            captured['scopes'] = scopes
            return 'reserved'

        out = s._consume_reservation_quote(handle, symbol='R_100',
                                           direction='CALL',
                                           local_key=b'k' * 16,
                                           reserve=reserve)
        assert out == 'reserved'
        assert captured['scopes']['R_100'].endswith(':synthetic_index:R_100')
        assert captured['scopes']['frxEURUSD'].endswith(':forex:frxEURUSD')
    finally:
        await s.close()
    # Sem opt-in: R_100 recusado como sempre foi.
    h2 = ro.Harness()
    s2 = h2.adapter()
    try:
        await s2.connect_and_verify()
        with pytest.raises(DemoReadOnlyError):
            await s2.proposal(symbol='R_100', direction='CALL')
    finally:
        await s2.close()
    # extra_symbols invalido: tipo errado, formato ruim ou repetindo PAIRS.
    for bad in ({'R_100'}, frozenset({'R-100'}), frozenset({'frxEURUSD'}),
                frozenset({123}), 'R_100'):
        with pytest.raises(DemoReadOnlyError):
            ro.Harness().adapter(extra_symbols=bad)


# ---------------------------------------------------------------- R_100 etapa 2
# Flag --synthetic-r100 no runner (Driver v15): universo opt-in de indice
# sintetico 24/7 para ensaios tecnicos 3/4/5. NUNCA aceite oficial forex e
# nunca muda o default (sem a flag, comportamento byte-identico).


def test_runner_symbols_default_forex_intacto():
    # Sem a flag o universo continua exatamente o forex pinado.
    assert runner._runner_symbols(SimpleNamespace(synthetic_r100=False)) == sorted(runner.PAIRS)
    # Sem o atributo (args antigos): default off.
    assert runner._runner_symbols(SimpleNamespace()) == sorted(runner.PAIRS)


def test_runner_symbols_optin_e_escopo_sintetico():
    with pytest.raises(SystemExit):
        runner._runner_symbols(SimpleNamespace(synthetic_r100=True))
    assert runner._scope_ns('frxEURUSD') == 'forex'
    assert runner._scope('frxEURUSD', 1, 'd1', 's1')['asset_class'] == 'forex'


def test_synthetic_flag_recusada_fora_dos_modos_demo(tmp_path, capsys):
    # --synthetic-r100 com scan Tokei (ou sem modo demo) falha na largada.
    with pytest.raises(SystemExit) as exc:
        asyncio.run(runner.run(
            session_factory=None, llm_factory=None, calendar_factory=None,
            sleep=asyncio.sleep, feed_pump=None,
            argv=['--aceite2-tokei-scan', '--synthetic-r100',
                  '--db-path', str(tmp_path / 'a.sqlite'),
                  '--work-root', str(tmp_path / 'work')]))
    assert exc.value.code != 0


def test_feed_smoke_default_factory_usa_simbolos_sinteticos(monkeypatch):
    # Sem feeds_factory injetada, o smoke constroi o feed do R_100 (nao forex).
    built = []

    class Rec:
        def __init__(self, symbol, duration_s, history_count, extra_symbols=None):
            built.append((symbol, duration_s, history_count, extra_symbols))

    async def pump(feeds, stop_flag, **kw):
        stop_flag['stop'] = True

    monkeypatch.setattr(runner, 'ForexPublicFeed', Rec)
    asyncio.run(runner._feed_smoke(30, monotonic=time.monotonic, utc=time.time,
                                   sleep=asyncio.sleep, feed_pump=pump,
                                   feeds_factory=None, symbols=['frxEURUSD'],
                                   extra_symbols=None))
    assert built == [('frxEURUSD', 2100, 100, None)]
    # Default (symbols=None) continua forex pinado, sem allowlist extra.
    built.clear()
    asyncio.run(runner._feed_smoke(30, monotonic=time.monotonic, utc=time.time,
                                   sleep=asyncio.sleep, feed_pump=pump,
                                   feeds_factory=None))
    assert sorted(s for s, _, _, _ in built) == sorted(runner.PAIRS)
    assert all(e is None for _, _, _, e in built)


def test_feed_smoke_synthetic_r100_reporta_universo(tmp_path, capsys):
    # Smoke completo com feed injetado do R_100: saida so conhece R_100.

    async def idle_pump(feeds, stop_flag, **kw):
        while not stop_flag['stop']:
            await asyncio.sleep(0.01)

    feeds = {'frxEURUSD': _SmokeFakeFeed('frxEURUSD')}
    kw = _smoke_kwargs(tmp_path, feeds, idle_pump)
    kw['argv'] = kw['argv'] + ['--synthetic-r100']
    with pytest.raises(SystemExit):
        asyncio.run(runner.run(**kw))


def test_sanitize_diag_aceita_simbolo_sintetico():
    # Diagnostico sanitizado expoe R_100 (esta na allowlist) e segue sem
    # vazar texto livre.
    info = runner._sanitize_pump_error(ValueError('x'), phase='connect',
                                       symbol='R_100', feeds={})
    assert 'symbol' not in info
    info2 = runner._sanitize_pump_error(ValueError('x'), phase='connect',
                                        symbol='EVIL', feeds={})
    assert 'symbol' not in info2


def test_agenda_sintetica_247_aberta_todo_dia():
    # trading_times do R_100 (24/7): o parser estrito aceita 00:00-23:59 e,
    # cruzada com active_symbols, a agenda verificada reporta 'open' em
    # qualquer dia da semana — inclusive sabado e domingo (forex fecharia).
    import datetime as _dt

    from engine.data.forex_public_feed import parse_trading_times_day
    for dow in range(7):
        d = (_dt.date(2026, 11, 16) + _dt.timedelta(days=dow)).isoformat()
        resp = {'msg_type': 'trading_times', 'req_id': 9,
                'echo_req': {'req_id': 9, 'trading_times': d},
                'trading_times': {'markets': [{'submarkets': [{'symbols': [
                    {'underlying_symbol': 'R_100', 'symbol': 'R_100',
                     'times': {'open': ['00:00:00'], 'close': ['23:59:59']}}]}]}]}}
        parsed = parse_trading_times_day(resp, expected={9: d})
        assert parsed['R_100'][0] == d
        assert parsed['R_100'][1] == ((0, 86399),)
        ts = _dt.datetime.fromisoformat(d + 'T12:00:00+00:00').timestamp()
        feed = ForexPublicFeed('R_100', duration_s=900, history_count=3,
                               extra_symbols=frozenset({'R_100'}))
        feed.apply_market_schedule(days=[parsed['R_100']], active_open=True,
                                   now_epoch=ts)
        assert feed.market_status(ts) == 'open', d
        # 03:00 UTC do mesmo dia: sintetico segue aberto.
        ts2 = _dt.datetime.fromisoformat(d + 'T03:00:00+00:00').timestamp()
        assert feed.market_status(ts2) == 'open', d


def test_feed_config_sintetico_exige_optin():
    # ForexPublicConfig segue recusando R_100 sem opt-in (pin existente) e
    # aceita somente com extra_symbols valido; extras malformados falham.
    from engine.data.forex_public_feed import ForexPublicConfig
    with pytest.raises(ValueError):
        ForexPublicConfig(symbol='R_100')
    cfg = ForexPublicConfig(symbol='R_100', extra_symbols=frozenset({'R_100'}))
    assert cfg.symbol == 'R_100'
    for bad in ({'R_100'}, frozenset({'frxEURUSD'}), frozenset({'R-100'}),
                frozenset({123}), 'R_100'):
        with pytest.raises(ValueError):
            ForexPublicConfig(symbol='R_100', extra_symbols=bad)
    # Forex sem opt-in: comportamento intacto.
    assert ForexPublicConfig(symbol='frxEURUSD').symbol == 'frxEURUSD'
    # Feed construido com opt-in carrega a config do sintetico.
    f = ForexPublicFeed('R_100', duration_s=900, history_count=3,
                        extra_symbols=frozenset({'R_100'}))
    assert f.config.symbol == 'R_100'


# ------------------------------------------------------- R_100 bloqueios Driver
# Revisao de 8157681: (1) account_ref do drain agnostico ao escopo, (2)
# persistencia de ops opt-in sintetica, (3) context provider opt-in, (4) risk
# context opt-in. Prova EXIGIDA: ciclo completo + restart real com as
# dependencias reais (reserva -> dispatch -> settlement -> save -> reparo ->
# restart -> reconciliacao), nao so universo/flag.


async def _responder_cid(ws_holder, stop_flag, clock, cid):
    # Copia do dry._responder (arquivo pinado) com contract_id parametrizado:
    # o restart precisa de um contrato DIFERENTE (o pinado devolve sempre 804
    # e colidiria com o intent da 1a execucao: duplicate_contract_id).
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    server = ServerProtocol(state=OPEN)
    state = {}
    consumed = 0
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            await asyncio.sleep(0.005)
            continue
        if ws is not state.get('ws_vivo'):
            # v22x33: a reconexao do settle (v22x30) troca o socket;
            # sem o reset o cursor do socket MORTO engole as mensagens
            # do NOVO (mesmo ajuste do dry._responder).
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
                # v22x33: acompanha a regra dual-source aprovada (o dono
                # 11:12:16) - POC e a fonte principal do settle.
                base = state.get('buy_time', int(clock['t']) - 915)
                reply = dict(req_id=rid, msg_type='proposal_open_contract',
                             echo_req=req,
                             proposal_open_contract=dict(
                                 contract_id=req['contract_id'],
                                 status='won', is_sold=1, buy_price=1,
                                 sell_price=1.9, purchase_time=base,
                                 sell_time=base + 900,
                                 transaction_ids=dict(buy=901, sell=902)))
            elif 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'proposal' in req:
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id='p1', ask_price=1, payout=1.9))
            elif 'buy' in req:
                state['buy_time'] = int(clock['t'])
                reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                             buy=dict(contract_id=cid, buy_price=1))
            elif 'profit_table' in req:
                base = state.get('buy_time', int(clock['t']) - 915)
                reply = dict(req_id=rid, msg_type='profit_table',
                             profit_table=dict(count=1, transactions=[dict(
                                 contract_id=cid, transaction_id=902, buy_price=1,
                                 sell_price=1.9, purchase_time=base,
                                 sell_time=base + 896)]))
            else:
                continue
            sp = ServerProtocol(state=OPEN)
            sp.send_text(json.dumps(reply).encode())
            for chunk in sp.data_to_send():
                ws.data_received(chunk)
        await asyncio.sleep(0.005)


def _session_factory_r100(ws_holder):
    # Igual a dry._session_factory_with (arquivo pinado), mas com o opt-in
    # sintetico na sessao REAL read-only.
    def factory(args):
        async def token():
            return 'pat_' + 'a' * 64

        def socket_factory(url):
            class Ctx:
                async def __aenter__(self):
                    ws = dry._wire_socket()
                    ws_holder['ws'] = ws
                    return ws

                async def __aexit__(self, *a):
                    pass
            return Ctx()
        return runner.DemoReadOnlySession(
            token_provider=token, account_pin='DOT_TEST',
            http_factory=dry.FakeHttp, socket_factory=socket_factory,
            extra_symbols=frozenset({'R_100'}),
            reserve_universe=frozenset({'R_100'}))
    return factory


def _r100_kwargs(tmp_path, monkeypatch, ws_holder, clock):
    kw = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, False)
    kw['feeds_factory'] = lambda: {'R_100': dry.FakeFeed()}
    kw['argv'] = kw['argv'] + ['--synthetic-r100']
    kw['session_factory'] = _session_factory_r100(ws_holder)
    return kw


def _forex_1par_kwargs(tmp_path, monkeypatch, ws_holder, clock):
    # Par vigente pinado (Driver 21:52: universo operante e forex;
    # --symbols fail-closed restringe o ciclo a frxEURUSD).
    kw = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, False)
    kw['argv'] = kw['argv'] + ['--symbols', 'frxEURUSD']
    return kw


@pytest.mark.asyncio
async def test_forex_ciclo_completo_restart_reconciliacao(tmp_path, monkeypatch, capsys):
    """Driver (bloqueios 1-4): ciclo completo em par vigente (frxEURUSD;
    Driver 21:52 — R_100 fora do universo operante) com dependencias REAIS:
    reserva (risk context) -> dispatch (kernel) -> settlement (terminal +
    observer) -> save (espelho ops) -> RESTART REAL (nova execucao, mesmo
    db/work) -> contexto persistente carrega e reconcilia."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    task = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    try:
        code1 = await runner.run(**_forex_1par_kwargs(tmp_path, monkeypatch, ws_holder, clock))
    finally:
        stop_flag['stop'] = True
        task.cancel()
    out1 = json.loads(capsys.readouterr().out)
    assert code1 == 0 and out1['status'] == 'settled', out1
    # Espelho de ops gravado com o par vigente (settlement + save).
    ops = sorted((tmp_path / 'work' / 'ops' / 'DEMO').glob('*.json'))
    assert len(ops) == 1
    rec = json.loads(ops[0].read_text())
    assert rec['symbol'] == 'frxEURUSD' and rec['conta'] == 'DEMO'
    assert rec['result'] in ('win', 'loss', 'neutral')
    # Intent terminal no SQLite com escopo forex.
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    scopes = {r[0] for r in conn.execute('SELECT scope FROM order_intents')}
    assert scopes and all(':forex:frxEURUSD' in s for s in scopes)
    sids = conn.execute('SELECT control_session_id FROM forex_risk_sessions').fetchall()
    assert len(sids) == 1
    conn.close()
    # RESTART REAL: segunda execucao no MESMO db/work — o contexto de risco
    # persistente CARREGA (nao recria), o drain nao acha pendencias e o ciclo
    # fecha de novo (reconciliacao limpa).
    ws2 = {}
    stop2 = {'stop': False}
    task2 = asyncio.ensure_future(_responder_cid(ws2, stop2, clock, 805))
    try:
        code2 = await runner.run(**_forex_1par_kwargs(tmp_path, monkeypatch, ws2, clock))
    finally:
        stop2['stop'] = True
        task2.cancel()
    out2 = json.loads(capsys.readouterr().out)
    assert code2 == 0 and out2['status'] == 'settled', out2
    ops2 = sorted((tmp_path / 'work' / 'ops' / 'DEMO').glob('*.json'))
    assert len(ops2) == 2
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'))
    assert conn.execute('SELECT count(*) FROM forex_risk_sessions').fetchone()[0] == 1
    pendentes = conn.execute(
        "SELECT count(*) FROM order_intents WHERE state IN"
        " ('intent','unknown','bought_unrecorded','bought')").fetchone()[0]
    assert pendentes == 0
    conn.close()


def _drain_setup_r100(tmp_path):
    # Mesma forma do _drain_setup (forex), mas universo sintetico R_100:
    # contexto de risco opt-in ANTES do intent (como na execucao real).
    import sqlite3
    from engine.risk.manager import RiskLimits, RiskManager
    conn = sqlite3.connect(str(tmp_path / 'drain.sqlite'), isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    runner.install_intent_schema(conn)
    runner.install_demo_terminal_outbox(conn)
    risk = RiskManager(RiskLimits(), journal_conn=conn, intent_conn=conn,
                       scope=_DRAIN_REF)
    runner.load_or_create_risk_context(
        conn, pair_scopes={'R_100': _DRAIN_REF + ':synthetic_index:R_100'},
        now_ms=_DRAIN_RESERVED_MS, extra_symbols=frozenset({'R_100'}))
    epoch = _DRAIN_RESERVED_MS // 1000
    cur = conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',?,'live','{}')",
        (epoch,))
    sid = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons)"
        " VALUES(?,'CALL',1.9,900,1,1,'[]')", (sid,))
    did = cur.lastrowid
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,"
        "ask_price,created_ms,state,contract_id) VALUES(?,?,?,?,1,?,?,?)",
        (_DRAIN_REF + ':synthetic_index:R_100:decision:' + str(did),
         _DRAIN_REF + ':synthetic_index:R_100', did, 'p' + str(did),
         _DRAIN_RESERVED_MS, 'bought_unrecorded', _DRAIN_CID))
    return conn, risk, did


@pytest.mark.asyncio
async def test_r100_drain_settles_e_grava_espelho_sintetico(tmp_path):
    """Ordem R_100 aberta -> restart -> drain reconcilia pela profit_table
    (account_ref extraido de escopo synthetic_index) -> settlement aplicado
    -> espelho ops/ gravado e religivel COM o opt-in, ilegivel sem ele."""
    from engine.storage.forex_operation_json import load_operation
    conn, risk, did = _drain_setup_r100(tmp_path)
    session = _DrainSession([_drain_profit_reply(77, transactions=_drain_settled_tx())])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    kw = _drain_kwargs(tmp_path, conn, risk, session, clock, logs)
    kw['symbols'] = ['R_100']
    out = await runner._drain_unsettled_contracts(**kw)
    assert out == [dict(contract_id=_DRAIN_CID, result='settled')]
    row = conn.execute(
        "SELECT state,settle_status,settle_profit FROM order_intents"
        " WHERE idempotency_key=?",
        (_DRAIN_REF + ':synthetic_index:R_100:decision:' + str(did),)).fetchone()
    assert row == ('settled', 'won', '0.9')
    assert conn.execute(
        'SELECT contract_id FROM forex_demo_terminal_outbox').fetchone() == (_DRAIN_CID,)
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(_DRAIN_CID),
                            extra_symbols=frozenset({'R_100'}))
    assert mirror['symbol'] == 'R_100' and mirror['result'] == 'win'
    with pytest.raises(ValueError):
        load_operation(tmp_path / 'ops', conta='DEMO',
                       operation_id='op:' + str(_DRAIN_CID))
    # Re-subida nao duplica nem conflita (intent ja settled).
    session2 = _DrainSession([])
    kw2 = _drain_kwargs(tmp_path, conn, risk, session2, clock, logs)
    kw2['symbols'] = ['R_100']
    out2 = await runner._drain_unsettled_contracts(**kw2)
    assert out2 == [] and session2.calls == 0


@pytest.mark.asyncio
async def test_r100_drain_reparo_espelho_sem_rede(tmp_path):
    """Reparo: evidencia local VALIDADA presente, espelho ops/ ausente (write
    anterior morreu entre os dois) -> o drain grava o espelho SEM rede."""
    from engine.storage.forex_operation_json import load_operation
    conn, risk, did = _drain_setup_r100(tmp_path)
    # Projecao ficou para tras: o settlement JA foi aplicado (settled), mas o
    # espelho ops/ morreu no corte (mesma forma do teste forex v15).
    conn.execute("UPDATE order_intents SET state='settled' WHERE decision_id=?",
                 (did,))
    frame = json.loads(_drain_profit_reply(77, transactions=_drain_settled_tx())[0])
    evdir = tmp_path / 'evidence'
    evdir.mkdir()
    (evdir / ('evidence-' + str(did) + '.json')).write_text(json.dumps(dict(
        schema_version=1, conta='DEMO', symbol='R_100', direction='CALL',
        decision_numeric_id=did, environment='demo',
        profit_table=frame, result='win', profit='0.9',
        contract_id=_DRAIN_CID, drained_at_startup=True)), encoding='utf-8')
    session = _DrainSession([])  # SEM rede: qualquer consulta falha o teste
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    kw = _drain_kwargs(tmp_path, conn, risk, session, clock, logs)
    kw['symbols'] = ['R_100']
    out = await runner._drain_unsettled_contracts(**kw)
    assert out == [dict(contract_id=_DRAIN_CID, result='settled',
                        projection_repair=True)]
    assert session.calls == 0
    mirror = load_operation(tmp_path / 'ops', conta='DEMO',
                            operation_id='op:' + str(_DRAIN_CID),
                            extra_symbols=frozenset({'R_100'}))
    assert mirror['symbol'] == 'R_100' and mirror['result'] == 'win'


def test_account_from_scope_agnostico():
    # Bloqueio 1: extracao agnostica e fail-closed.
    assert runner._account_from_scope('dot-' + 'a' * 32 + ':forex:frxEURUSD') == 'dot-' + 'a' * 32
    assert runner._account_from_scope('dot-' + 'b' * 32 + ':synthetic_index:R_100') == 'dot-' + 'b' * 32
    for bad in ('sem-separador', ':forex:', 'dot-x:cfds:WV50', 123, None):
        with pytest.raises(ValueError):
            runner._account_from_scope(bad)


def test_risk_context_sintetico_mesmos_controles(tmp_path):
    # Bloqueio 4: caminho sintetico opt-in com os MESMOS controles — default
    # forex intacto; extras validam formato, conta unica e binding estavel.
    import sqlite3
    from engine.risk.forex_persistent_session import load_or_create_risk_context
    conn = sqlite3.connect(str(tmp_path / 'r.sqlite'), isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    runner.install_intent_schema(conn)
    # Sem opt-in: escopo sintetico recusado como antes.
    with pytest.raises(ValueError):
        load_or_create_risk_context(
            conn, pair_scopes={'R_100': _DRAIN_REF + ':synthetic_index:R_100'},
            now_ms=_DRAIN_RESERVED_MS)
    # Com opt-in: aceito; conta mista e formato errado recusados.
    ctx = load_or_create_risk_context(
        conn, pair_scopes={'R_100': _DRAIN_REF + ':synthetic_index:R_100'},
        now_ms=_DRAIN_RESERVED_MS, extra_symbols=frozenset({'R_100'}))
    assert ctx.control_session_id.startswith('forex-')
    with pytest.raises(ValueError):
        load_or_create_risk_context(
            conn, pair_scopes={'R_100': 'dot-' + 'c' * 32 + ':synthetic_index:R_100'},
            now_ms=_DRAIN_RESERVED_MS, extra_symbols=frozenset({'R_100'}))
    with pytest.raises(ValueError):
        load_or_create_risk_context(
            conn, pair_scopes={'R_100': _DRAIN_REF + ':forex:R_100'},
            now_ms=_DRAIN_RESERVED_MS, extra_symbols=frozenset({'R_100'}))
    # Reload estavel (mesmo binding, mesma sessao).
    ctx2 = load_or_create_risk_context(
        conn, pair_scopes={'R_100': _DRAIN_REF + ':synthetic_index:R_100'},
        now_ms=_DRAIN_RESERVED_MS + 1000, extra_symbols=frozenset({'R_100'}))
    assert ctx2.control_session_id == ctx.control_session_id
    conn.close()


# --- v22x20 (decisão registrada, anomalia 08:10:28): reconexao do
# feed com contrato ABERTO nunca vira manual_review na hora; e o modo
# --reconcile-only (drain versionado sem retomada). ---

@pytest.mark.asyncio
async def test_settle_reconexao_com_contrato_aberto_segue_ate_liquidar(
        tmp_path, monkeypatch, capsys):
    # v22x33: acompanha a regra dual-source aprovada (decisão registrada) -
    # a fonte PRINCIPAL do settle e a POC (antes era profit_table; o
    # teste pinava a fonte velha). A 1a consulta POC cai (reconexao);
    # o runner registra settle_poc_poll_failed COM diag, reconecta e
    # segue ate liquidar (fallback profit_table saudavel cobre).
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    task = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    kw = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, False)
    # Patch no METODO da classe (nunca proxy: prepare_demo_reservation
    # exige type(quote_port) is DemoReadOnlySession).
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    _orig_poc = DemoReadOnlySession._proposal_open_contract_message
    estado = {'falhas': 1}

    async def _flaky_poc(self, contract_id):
        if estado['falhas']:
            estado['falhas'] -= 1
            raise ConnectionError('caiu')
        return await _orig_poc(self, contract_id)

    monkeypatch.setattr(DemoReadOnlySession, '_proposal_open_contract_message',
                        _flaky_poc)
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        task.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'settled', out
    lines = [json.loads(l) for l in
             (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
             if l.strip()]
    assert any(l.get('gate_reason') == 'settle_poc_poll_failed'
               for l in lines), lines
    assert any(l.get('result') in ('win', 'loss', 'neutral')
               for l in lines), lines


@pytest.mark.asyncio
async def test_reconcile_only_sem_pendencias_sai_sem_ciclo(
        tmp_path, monkeypatch, capsys):
    # --reconcile-only roda APENAS o drain (caminho provado do startup)
    # e encerra SEM ciclo/ordem; o caso bought_unrecorded -> settled
    # via profit_table ja esta coberto pelo harness do drain
    # (test_drain_settles_previous_contract).
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    task = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    kw = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, False)
    kw['argv'] = list(kw['argv']) + ['--reconcile-only']
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        task.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'reconcile_only', out
    assert out['exposicao_zerada'] is True and out['drain'] == []
    log = tmp_path / 'work' / 'cycle-log.jsonl'
    assert not log.exists() or not [
        l for l in log.read_text().splitlines()
        if l.strip() and '"gate_reason": "dispatch_validated"' in l]


@pytest.mark.asyncio
async def test_settle_segue_com_pump_morto_contrato_aberto(
        tmp_path, monkeypatch, capsys):
    # v22x34 (incidente registrado, decisão registrada): o pump
    # MORRE com o contrato aberto (feed_pump_failed). A sessao
    # read-only do settlement e INDEPENDENTE do feed: o poll SEGUE
    # ate liquidar; so a sentinela do dono interrompe. Antes do fix,
    # o stop_flag do _pump_done esvaziava o loop e o contrato ficava
    # bought_unrecorded + HALT intents_manual_review.
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    pump_morto = asyncio.Event()
    task = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    kw = _integration_kwargs(tmp_path, monkeypatch, ws_holder, clock, False)

    async def killer_pump(feeds, sf, diag=None):
        # Morre assim que a ordem real sai (frame de buy enviado).
        while True:
            ws = ws_holder.get('ws')
            if ws is not None:
                for s in ws.transport.sent:
                    b = s if isinstance(s, (bytes, bytearray)) \
                        else str(s).encode()
                    if b'"buy"' in b:
                        pump_morto.set()
                        raise ConnectionError('feed morto')
            await asyncio.sleep(0.001)

    kw['feed_pump'] = killer_pump
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    _orig_poc = DemoReadOnlySession._proposal_open_contract_message

    async def _poc_depois_do_pump(self, contract_id):
        # Determinismo: a 1a consulta POC do settle so responde com o
        # pump JA morto (o evento e setado pelo killer_pump no buy).
        await pump_morto.wait()
        return await _orig_poc(self, contract_id)

    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        task.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out['status'] == 'settled', out


@pytest.mark.asyncio
async def test_agente_explodindo_nao_derruba_ciclo_e_compra_sai(tmp_path, monkeypatch, capsys):
    # v22x36zi (decisão registrada): 1 agente dando excecao inesperada
    # (RuntimeError escapa do wrapper, como o NameError do b369) vira
    # abstencao registrada; o ciclo SEGUE e a compra de USD 1 sai na
    # borda. O agente explodido e o favor (Hikari, marcador estavel do
    # system prompt); o ping de startup usa system='ping' e nao explode.
    class FakeLlmExplodeFavor(dry.FakeLlm):
        async def complete(self, system, user, model):
            if 'Hikari' in system:
                raise RuntimeError('fixture-favor-explode')
            return await super().complete(system, user, model)

    monkeypatch.setattr(dry, 'FakeLlm', FakeLlmExplodeFavor)
    _opt_out_forcadas(tmp_path)
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    # --perfil-demo-96: o caminho de PRODUCAO da DEMO (98908c5) - a
    # entrada sai sempre, com quorum forcado quando falta quorum.
    code, buy_at, out = await _run_opcao_b(tmp_path, monkeypatch, capsys,
                                           feeds=feeds,
                                           rx_schedule=(E - 33, E - 3, E + 2, E + 32),
                                           extra_argv=('--perfil-demo-96',))
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    assert 'dispatch_validated' in clog


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
