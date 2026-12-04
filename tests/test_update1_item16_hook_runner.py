"""Testes TDD para hook item16 no runner - rodada 1 de 4."""
import asyncio
import importlib.util
import json
import os
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock

import pytest
import tests.test_aceite1_live_dry_run as dry

import scripts.aceite_1_live_demo as runner

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)


async def _run_opcao_c(tmp_path, monkeypatch, capsys, *, feeds, rx_schedule=(),
                       bar_schedule=(), extra_argv=(), poc_overrides=None,
                       stop_at_clock=None, clock_start=1000500.0, on_buy=None,
                       on_buy_erros=None):
    """Runner do harness pinado, com relogio iniciado antes da ancora."""
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    ws_holder = {}
    clock = {'t': clock_start}
    stop_flag = {'stop': False}
    buy_at = []

    async def broker():
        delivered = set()
        while not stop_flag['stop']:
            if stop_at_clock is not None and clock['t'] >= stop_at_clock and '__stop__' not in delivered:
                delivered.add('__stop__')
                (tmp_path / 'work' / 'STOP').write_text('', encoding='utf-8')
            for instant in rx_schedule:
                if clock['t'] >= instant and instant not in delivered:
                    delivered.add(instant)
                    for feed in feeds.values():
                        feed.last_candles_rx = instant
            for instant, epoch in bar_schedule:
                key = ('bar', instant)
                if clock['t'] >= instant and key not in delivered:
                    delivered.add(key)
                    for feed in feeds.values():
                        feed.append_bar(epoch)
            await asyncio.sleep(0)

    async def selective():
        state = {'buys': {}}
        consumed = 0
        server = ServerProtocol(state=OPEN)
        while not stop_flag['stop']:
            ws = ws_holder.get('ws')
            if ws is None:
                await asyncio.sleep(.005)
                continue
            if ws is not state.get('ws_vivo'):
                state['ws_vivo'] = ws
                consumed = 0
            while consumed < len(ws.transport.sent):
                server.receive_data(ws.transport.sent[consumed]); consumed += 1
                for ev in server.events_received():
                    if not isinstance(ev.data, (str, bytes)): continue
                    req = json.loads(ev.data); rid = req.get('req_id')
                    if 'proposal_open_contract' in req:
                        cid = req['contract_id']; base = state['buys'].get(cid, int(clock['t'])-915)
                        poc = dict(contract_id=cid,status='won',is_sold=1,buy_price=1,sell_price=1.9,purchase_time=base,sell_time=base+900,transaction_ids=dict(buy=901,sell=902))
                        poc.update((poc_overrides or {}).get(cid, {}))
                        reply = dict(req_id=rid,msg_type='proposal_open_contract',echo_req=req,proposal_open_contract=poc)
                    elif 'buy' in req:
                        buy_at.append(clock['t'])
                        if on_buy is not None:
                            try:
                                on_buy(req)
                            except Exception as exc:
                                if on_buy_erros is not None:
                                    on_buy_erros.append(repr(exc))
                        cid=804+len(buy_at)-1; state['buys'][cid]=int(clock['t'])
                        reply=dict(req_id=rid,msg_type='buy',echo_req=req,buy=dict(contract_id=cid,buy_price=1))
                    elif 'portfolio' in req:
                        reply=dict(req_id=rid,msg_type='portfolio',echo_req=req,portfolio=dict(contracts=[]))
                    elif 'balance' in req: reply=dict(req_id=rid,msg_type='balance',echo_req=req,balance=dict(balance=10000,currency='USD'))
                    elif 'proposal' in req:
                        proposal_id = (f"p-{req.get('underlying_symbol')}"
                                       if on_buy is not None else 'p1')
                        reply=dict(req_id=rid,msg_type='proposal',echo_req=req,proposal=dict(id=proposal_id,ask_price=1,payout=1.9))
                    elif 'profit_table' in req: reply=dict(req_id=rid,msg_type='profit_table',echo_req=req,profit_table=dict(count=0,transactions=[]))
                    else: continue
                    sp=ServerProtocol(state=OPEN); sp.send_text(json.dumps(reply).encode())
                    for chunk in sp.data_to_send(): ws.data_received(chunk)
            await asyncio.sleep(.005)

    monkeypatch.setattr(runner, '_feed_contexts', dry._fake_contexts)
    base_role = dry._make_role_inputs(clock)
    async def role_compat(symbol, **kw):
        kw.pop('extra_symbols', None); kw.pop('opt_in_r100', None)
        return await base_role(symbol, **kw)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role_compat)
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', .5)
    monkeypatch.setattr(runner, '_utc_ms', lambda: int(clock['t']*1000))
    principal={'task':None,'dormindo':False}
    async def fake_sleep(d):
        t=asyncio.current_task()
        if principal['task'] is None and d != 1: principal['task']=t
        if t is principal['task']:
            principal['dormindo']=True
            try:
                if d != 1: clock['t'] += max(d,.001)
                await asyncio.sleep(0)
            finally: principal['dormindo']=False
        elif principal['dormindo'] and d != 1:
            clock['t'] += max(d,.001); await asyncio.sleep(0)
        else: await asyncio.sleep(0)
    async def fake_pump(*args): return None
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    def session_factory(args):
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
        return DemoReadOnlySession(token_provider=token, account_pin='DOT_TEST',
                                   http_factory=dry.FakeHttp,
                                   socket_factory=socket_factory,
                                   forex_extra=frozenset({'frxAUDJPY'}))
    kwargs=dict(session_factory=session_factory,llm_factory=lambda args: dry.FakeLlm(),calendar_factory=lambda:None,sleep=fake_sleep,feed_pump=fake_pump,utc=lambda:clock['t'],now_ms=lambda:int(clock['t']*1000),feeds_factory=lambda:feeds,argv=['--aceite1-live-demo','--service','svc','--username','usr','--pin','DOT_TEST','--llm-service','lsvc','--llm-username','lusr','--db-path',str(tmp_path/'a.sqlite'),'--work-root',str(tmp_path/'work'),'--max-minutes','5',*extra_argv])
    tasks=[asyncio.ensure_future(selective()),asyncio.ensure_future(broker())]
    try: code=await runner.run(**kwargs)
    finally:
        stop_flag['stop']=True
        for task in tasks: task.cancel()
    return code,buy_at,json.loads(capsys.readouterr().out)


def _feeds_por_edge(E, E2):
    """Alinha AUDJPY no edge 1 e EURUSD no edge 2 do controle positivo."""
    feeds = {s: fx._BatchFeed([E - 150], last_rx=E - 78)
             for s in runner.PAIRS}
    feeds['frxAUDJPY'] = fx._BatchFeed([E - 150], last_rx=E - 78)
    rx_schedule = (E - 63, E - 33, E - 3, E + 2, E + 32,
                   E2 - 78, E2 - 63, E2 - 33, E2 - 3, E2 + 2, E2 + 32)
    bar_schedule = ((E2 - 78, E2 - 150),)
    return feeds, rx_schedule, bar_schedule


@pytest.fixture
def shared_db_fixture(tmp_path):
    """Fixture compartilhada para setup do banco com schema."""
    db_path = tmp_path / 'test.sqlite'
    conn = sqlite3.connect(db_path)
    
    # Criar schema principal
    schema_sql = Path(runner.__file__).resolve().parents[1] / 'engine' / 'storage' / 'schema.sql'
    conn.executescript(schema_sql.read_text(encoding='utf-8'))
    
    # Instalar schema de intents
    from engine.execution.executor import install_intent_schema
    install_intent_schema(conn)
    
    # Pre-popular estado 'bought' para frxEURUSD CALL
    # Criar um signal primeiro
    conn.execute("""
        INSERT INTO signals (symbol, epoch, regime, indicators, conta)
        VALUES ('frxEURUSD', 1000770, 'test', '{}', 'DEMO')
    """)
    signal_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    
    # Criar uma decisão com state 'bought'
    conn.execute("""
        INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta)
        VALUES (?, 'CALL', 1.0, 900, 1, 1.0, '[]', 'DEMO')
    """, (signal_id,))
    decision_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    
    # (A) Inserir ORDER_INTENT com state 'bought' ligado a essa decision
    conn.execute("""
        INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)
        VALUES ('test-intent', 'DEMO/demo', ?, 'test-proposal', 1.0, ?, 'bought')
    """, (decision_id, int(time.time() * 1000)))
    
    conn.commit()
    conn.close()
    
    return db_path


class FakeLlm:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        if self.fail:
            raise RuntimeError('llm down')
        return '{"direction":"CALL","confidence":0.9,"rationale":"fixture"}'


class FakeSession:
    def __init__(self, verified=True):
        self.verified = verified
        self.closed = False

    async def connect_and_verify(self):
        if not self.verified:
            raise runner.DemoReadOnlyError()
        return dict(environment='demo', currency='USD', verified=True, can_buy=False)

    async def balance(self):
        return dict(environment='demo', currency='USD', balance='10000', can_buy=False)

    async def proposal(self, *, symbol, direction):
        return dict(environment='demo', symbol=symbol, direction=direction,
                    ask_price='1', payout='1.9', duration_s=900, can_buy=False)

    def stop(self):
        pass

    async def close(self):
        self.closed = True


class FakeFeed:
    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', candle_batch=None,
                    tick_age_s=None, candle_age_s=None)


async def fake_pump(feeds, stop_flag):
    while not stop_flag['stop']:
        await asyncio.sleep(0.05)


def fake_calendar():
    class C:
        async def refresh(self):
            pass

        def get(self):
            return None
    return C()


def base_args(tmp_path, extra=()):
    return ['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
            '--pin', 'DOTFIXTURE', '--llm-service', 'lsvc', '--llm-username', 'lusr',
            '--db-path', str(tmp_path / 'test.sqlite'), '--work-root', str(tmp_path / 'work'),
            '--max-minutes', '1', *extra]


def factories(session=None, llm=None):
    return dict(session_factory=lambda args: session or FakeSession(),
                llm_factory=lambda args: llm or FakeLlm(),
                calendar_factory=fake_calendar, sleep=asyncio.sleep,
                feed_pump=fake_pump, feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS})


# (B) RELOGIO FAKE (OBRIGATORIO)
clock = {'t': 1000770.0}


async def fake_sleep(d):
    """Fake sleep que avança o relógio."""
    clock['t'] += max(d, .001)
    await asyncio.sleep(0)


async def test_runner_recusa_quando_funcao_nega(tmp_path, monkeypatch, capsys):
    """Com flag ativa, dois ciclos reais recusam a segunda compra por moeda."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda

    chamadas = []
    verifica_original = exposicao_moeda.verifica_exposicao_moeda

    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        return verifica_original(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    E = 1000800
    E2 = E + 900
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    rx_schedule = (E-33, E-3, E+2, E+32, E2-33, E2-3, E2+2, E2+32)
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=rx_schedule, bar_schedule=((E2 - 33, E + 780),),
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--symbols',
                    'frxEURUSD,frxGBPUSD'),
        stop_at_clock=E2 + 120)

    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert 'startup_drain' in out and out['startup_drain'] == []
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute(
            "SELECT s.symbol, oi.state FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE oi.contract_id IS NOT NULL").fetchall())
        gbp_intents = conn.execute(
            "SELECT COUNT(*) FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE s.symbol='frxGBPUSD'").fetchone()[0]
    assert estados == {'frxEURUSD': 'bought_unrecorded'}
    assert gbp_intents == 0

    captured = capsys.readouterr()
    output_lines = [line for line in captured.out.splitlines() if line.strip()]
    json_rows = [json.loads(line) for line in output_lines]
    from engine.storage.forex_demo_memory_json import load_memory_snapshot
    refusal_summary = load_memory_snapshot(
        tmp_path / 'work' / 'refusals', conta='DEMO', kind='refusals')
    assert refusal_summary['reasons']['exposicao_moeda'] >= 1
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert any(row.get('gate_reason') == 'exposicao_moeda' and
               row.get('symbol') == 'frxGBPUSD' for row in cycle_rows)
    assert len(chamadas) == 2
    assert sum(1 for args, kwargs in chamadas if 'frxGBPUSD' in args or
               'frxGBPUSD' in kwargs.values()) == 1
    assert all('USD' in repr((args, kwargs)) for args, kwargs in chamadas)


@pytest.mark.asyncio
async def test_runner_flag_off_comportamento_inalterado(tmp_path, monkeypatch, capsys):
    """Com flag ausente, dois ciclos reais compram sem consultar o hook."""
    monkeypatch.delenv('ODT_FLAG_EXPOSICAO_MOEDA', raising=False)
    from engine.storage import exposicao_moeda

    chamadas = []
    verifica_original = exposicao_moeda.verifica_exposicao_moeda

    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        return verifica_original(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    E = 1000800
    E2 = E + 900
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    rx_schedule = (E-33, E-3, E+2, E+32, E2-33, E2-3, E2+2, E2+32)
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=rx_schedule, bar_schedule=((E2 - 33, E + 780),),
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--symbols',
                    'frxEURUSD,frxGBPUSD'),
        stop_at_clock=E2 + 120)

    # Saida bounded com 2 contratos abertos via STOP do dono.
    # rc 3/manual_review_unknown exigiria deadline --max-minutes em monotonic REAL (:10573/:12055), inviavel em teste.
    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert 'startup_drain' in out and out['startup_drain'] == []
    assert len(buy_at) == 2
    assert E <= buy_at[0] < E + 2
    assert E2 <= buy_at[1] < E2 + 2
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute(
            "SELECT s.symbol, oi.state FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE oi.contract_id IS NOT NULL").fetchall())
    assert estados == {'frxEURUSD': 'bought_unrecorded',
                       'frxGBPUSD': 'bought_unrecorded'}
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert any(row.get('gate_reason') == 'par_ocupado_contrato_aberto'
               and row.get('symbol') == 'frxEURUSD' for row in cycle_rows)
    assert 'exposicao_moeda' not in cycle_log
    assert chamadas == []

@pytest.mark.asyncio
async def test_runner_controle_positivo_sem_moeda_compartilhada(tmp_path, monkeypatch, capsys):
    """AUDJPY compra no edge 1; EURUSD no edge 2, após recusa da fila no edge 1."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda
    chamadas = []
    retornos = []
    original = exposicao_moeda.verifica_exposicao_moeda
    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        retorno = original(*args, **kwargs)
        retornos.append(retorno)
        return retorno
    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    from engine.application import forex_decision_evidence as evidence
    from engine.application import forex_demo_reservation as reservation
    bind_original = evidence.bind_decision_evidence
    bind_observations = []
    def bind_spy(**kwargs):
        row = {key: kwargs.get(key) for key in
               ('now_ms', 'entry_ms', 'candle_asof_ms', 'dispatch_window')}
        scope = kwargs.get('scope')
        row['symbol'] = scope.get('symbol') if isinstance(scope, dict) else None
        try:
            return bind_original(**kwargs)
        except Exception as exc:
            row['error'] = repr(exc)
            bind_observations.append(row)
            raise
        finally:
            if row not in bind_observations:
                bind_observations.append(row)
    monkeypatch.setattr(evidence, 'bind_decision_evidence', bind_spy)
    monkeypatch.setattr(reservation, 'bind_decision_evidence', bind_spy)
    E = 1000800
    E2 = E + 900
    feeds, rx_schedule, bar_schedule = _feeds_por_edge(E, E2)
    excl = ('frxAUDCAD,frxAUDCHF,frxAUDNZD,frxAUDUSD,frxEURAUD,'
            'frxEURCAD,frxEURCHF,frxEURGBP,frxEURJPY,frxEURNZD,'
            'frxGBPAUD,frxGBPCAD,frxGBPCHF,frxGBPJPY,frxGBPNZD,'
            'frxGBPUSD,frxNZDJPY,frxNZDUSD,frxUSDCAD,frxUSDCHF,'
            'frxUSDJPY,frxUSDMXN,frxUSDPLN')
    code, buy_at, out = await _run_opcao_c(
        tmp_path, monkeypatch, capsys, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0), 805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120)
    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert out['startup_drain'] == []
    assert len(buy_at) == 2 and E <= buy_at[0] < E + 2 and E2 <= buy_at[1] < E2 + 2, bind_observations
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute("SELECT s.symbol, oi.state FROM order_intents oi JOIN decisions d ON d.id=oi.decision_id JOIN signals s ON s.id=d.signal_id WHERE oi.contract_id IS NOT NULL").fetchall())
    assert estados == {'frxEURUSD': 'bought_unrecorded', 'frxAUDJPY': 'bought_unrecorded'}
    rows = [json.loads(line) for line in (tmp_path/'work'/'cycle-log.jsonl').read_text().splitlines() if line.strip()]
    assert rows
    gate_rows = [r for r in rows if 'gate_reason' in r]
    assert gate_rows
    assert sum(r['gate_reason'] == 'dispatch_validated' and
               r['symbol'] == 'frxAUDJPY' and r['ts_epoch'] == E
               for r in gate_rows) == 1
    assert sum(r['gate_reason'] == 'dispatch_validated' and
               r['symbol'] == 'frxEURUSD' and r['ts_epoch'] == E2
               for r in gate_rows) == 1
    assert not any(r['gate_reason'] == 'exposicao_moeda' or
                   r.get('reason') == 'exposicao_moeda' for r in gate_rows)
    output = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert not any(r.get('reason') == 'exposicao_moeda' for r in output)
    chamados = [((args, kwargs)) for args, kwargs in chamadas]
    for symbol in ('frxAUDJPY', 'frxEURUSD'):
        assert sum(symbol in args or symbol in kwargs.values()
                   for args, kwargs in chamados) >= 1
    assert all(retorno[0] is True for retorno in retornos)
    assert all('refusal' not in repr((args, kwargs)).lower()
               for args, kwargs in chamadas)
    assert len(chamadas) >= 2


@pytest.mark.asyncio
async def test_runner_excecao_no_hook_vira_recusa_exposicao_moeda_erro(
        tmp_path, monkeypatch, capsys):
    """Falha fechada se a leitura de exposição lança exceção."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda

    def falha(*args, **kwargs):
        raise RuntimeError('falha de leitura')

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', falha)
    E = 1000800
    E2 = E + 900
    feeds, rx_schedule, bar_schedule = _feeds_por_edge(E, E2)
    excl = ('frxAUDCAD,frxAUDCHF,frxAUDNZD,frxAUDUSD,frxEURAUD,'
            'frxEURCAD,frxEURCHF,frxEURGBP,frxEURJPY,frxEURNZD,'
            'frxGBPAUD,frxGBPCAD,frxGBPCHF,frxGBPJPY,frxGBPNZD,'
            'frxGBPUSD,frxNZDJPY,frxNZDUSD,frxUSDCAD,frxUSDCHF,'
            'frxUSDJPY,frxUSDMXN,frxUSDPLN')
    _, buy_at, _ = await _run_opcao_c(
        tmp_path, monkeypatch, capsys, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120)
    assert buy_at == []
    rows = [json.loads(line) for line in
            (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
            if line.strip()]
    assert rows
    gate_rows = [row for row in rows if 'gate_reason' in row]
    assert gate_rows
    erros = [row for row in gate_rows
              if row['gate_reason'] == 'exposicao_moeda_erro'
              and row['symbol'] == 'frxAUDJPY' and row['ts_epoch'] == E - 2]
    assert erros
    output = [json.loads(line) for line in capsys.readouterr().out.splitlines()
              if line.strip()]
    from engine.storage.forex_demo_memory_json import load_memory_snapshot
    refusal_summary = load_memory_snapshot(
        tmp_path / 'work' / 'refusals', conta='DEMO', kind='refusals')
    assert refusal_summary['reasons']['exposicao_moeda_erro'] >= 1


@pytest.mark.asyncio
async def test_runner_check_exposicao_antes_da_compra(tmp_path, monkeypatch, capsys):
    """A ordem observada deve ser exposição, reserva e então compra."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda

    eventos = []
    original_exposicao = exposicao_moeda.verifica_exposicao_moeda

    def espiao_exposicao(*args, **kwargs):
        symbol = next((value for value in (*args, *kwargs.values())
                       if isinstance(value, str) and value.startswith('frx')), None)
        eventos.append(('exposicao', symbol))
        return original_exposicao(*args, **kwargs)

    original_reserva = runner.prepare_demo_reservation

    async def espiao_reserva(*args, **kwargs):
        symbol = next((event[1] for event in reversed(eventos)
                       if event[0] == 'exposicao'), None)
        eventos.append(('reserva', symbol))
        return await original_reserva(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao_exposicao)
    monkeypatch.setattr(runner, 'prepare_demo_reservation', espiao_reserva)
    E = 1000800
    E2 = E + 900
    feeds, rx_schedule, bar_schedule = _feeds_por_edge(E, E2)
    excl = ('frxAUDCAD,frxAUDCHF,frxAUDNZD,frxAUDUSD,frxEURAUD,'
            'frxEURCAD,frxEURCHF,frxEURGBP,frxEURJPY,frxEURNZD,'
            'frxGBPAUD,frxGBPCAD,frxGBPCHF,frxGBPJPY,frxGBPNZD,'
            'frxGBPUSD,frxNZDJPY,frxNZDUSD,frxUSDCAD,frxUSDCHF,'
            'frxUSDJPY,frxUSDMXN,frxUSDPLN')
    on_buy_erros = []
    def on_buy(req):
        symbol = req['buy'].removeprefix('p-')
        eventos.append(('compra', symbol))

    _, buy_at, _ = await _run_opcao_c(
        tmp_path, monkeypatch, capsys, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120, on_buy=on_buy, on_buy_erros=on_buy_erros)
    assert len(buy_at) == 2
    assert on_buy_erros == []
    assert not any(event == ('compra', None) for event in eventos)
    for symbol in ('frxAUDJPY', 'frxEURUSD'):
        exposure_index = next((i for i, event in enumerate(eventos)
                               if event == ('exposicao', symbol)), None)
        reservation_index = next((i for i, event in enumerate(eventos)
                                  if event == ('reserva', symbol)), None)
        purchase_index = next((i for i, event in enumerate(eventos)
                               if event[0] == 'compra' and event[1] == symbol), None)
        assert exposure_index is not None
        assert reservation_index is not None, eventos
        assert purchase_index is not None
        assert exposure_index < reservation_index < purchase_index
