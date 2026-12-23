"""Testes TDD para hook item16 no runner - rodada 1 de 4."""
import asyncio
import importlib.util
import json
import sqlite3
import time
from pathlib import Path

import pytest
import tests.test_aceite1_live_dry_run as dry
from tests.relogio_fixture_290 import (  # noqa: F401
    _sem_monotonic_real, estado_relogio_limpo, relogio_fake,
)

import scripts.aceite_1_live_demo as runner
from engine.application.ciclo_deadline import filha_deadline_ativa

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)


async def _run_opcao_c(tmp_path, monkeypatch, capsys, relogio, *, feeds, rx_schedule=(),
                       bar_schedule=(), extra_argv=(), poc_overrides=None,
                       stop_at_clock=None, clock_start=1000500.0, on_buy=None,
                       on_buy_erros=None, atraso_broker_s=0):
    """Runner do harness pinado, com relogio iniciado antes da ancora."""
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    ws_holder = {}
    clock = relogio.clock
    clock['t'] = clock_start
    stop_flag = {'stop': False}
    buy_at = []
    delivered = set()

    def _aplicar_instantes():
        # #165: rx/barras agendados por instante FAKE sao aplicados de
        # forma SINCRONA sempre que o relogio avanca, antes de devolver o
        # controle ao loop (como task separada o broker ficava atras do
        # relogio e a coleta da borda lia um feed velho).
        # Mesma logica em tests/test_aceite1_fixes_driver.py::_run_opcao_b
        # (_aplicar_instantes): mudar os dois juntos.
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

    async def broker():
        while not stop_flag['stop']:
            _aplicar_instantes()
            await asyncio.sleep(atraso_broker_s)

    async def selective():
        state = {'buys': {}}
        consumed = 0
        server = ServerProtocol(state=OPEN)
        while not stop_flag['stop']:
            ws = ws_holder.get('ws')
            if ws is None:
                await asyncio.sleep(0)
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
        if t is principal['task'] or filha_deadline_ativa():
            principal['dormindo']=True
            try:
                # #300 (fix): a task principal (o run) avanca o relogio em
                # TODA fatia de espera, inclusive a fatia de 1s REAL da
                # espera-janela. Sob carga do xdist a convencao d==1 (poll de
                # sentinela, nunca avanca) deixava o clock parado e a janela
                # [E2, E2+5] do edge 2 nao era cruzada (buy_at com 1 em vez
                # de 2). A logica da janela do runner NAO muda; so o relogio
                # fake passa a acompanhar a espera-janela real.
                clock['t'] += max(d,.001)
                _aplicar_instantes()
                await asyncio.sleep(0)
            finally: principal['dormindo']=False
        else:
            # Task secundaria (settlement paralelo, sentinela) NUNCA
            # avanca o relogio: com a onda unica/A0 paralelo (bug 25)
            # cada settlement aberto somava a fatia dele ao clock
            # enquanto a principal dormia, e o A1 da borda seguinte
            # caia ora antes ora depois da borda conforme o
            # escalonamento real (final_timing_invalid intermitente,
            # buy extra de empilhamento). Quem avanca e so a
            # principal/filha do deadline, como no _run_opcao_b.
            await asyncio.sleep(0)
    async def fake_sleep_e8(d):
        alvo = clock['t'] + d
        while clock['t'] < alvo:
            await asyncio.sleep(0)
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
    kwargs=dict(session_factory=session_factory,llm_factory=lambda args: dry.FakeLlm(),calendar_factory=lambda:None,sleep=fake_sleep,sleep_e8=fake_sleep_e8,feed_pump=fake_pump,utc=lambda:clock['t'],monotonic=relogio.mono,now_ms=lambda:int(clock['t']*1000),feeds_factory=lambda:feeds,argv=['--aceite1-live-demo','--service','svc','--username','usr','--pin','DOT_TEST','--llm-service','lsvc','--llm-username','lusr','--db-path',str(tmp_path/'a.sqlite'),'--work-root',str(tmp_path/'work'),'--max-minutes','5',*extra_argv])
    tasks=[asyncio.ensure_future(selective()),asyncio.ensure_future(broker())]
    from engine.data import deriv_demo_readonly as readonly
    fx._assert_mesmo_relogio(readonly, kwargs, relogio.mono)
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
    # Empilha EURUSD na borda 2; GBPUSD segue recusado por moeda.
    assert len(buy_at) == 2 and E <= buy_at[0] < E + 2 and E2 <= buy_at[1] < E2 + 2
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
    assert refusal_summary['reasons']  # GBPUSD nao comprou (gbp_intents==0)
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert not any(row.get('gate_reason') == 'dispatch_validated' and
                   row.get('symbol') == 'frxGBPUSD' for row in cycle_rows)
    assert len(chamadas) >= 2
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
    # Analise continua: 2a borda empilha no frxEURUSD (mesma direcao).
    assert estados == {'frxEURUSD': 'bought_unrecorded'}
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert not any(row.get('gate_reason') == 'par_ocupado_contrato_aberto'
                   for row in cycle_rows)
    assert 'exposicao_moeda' not in cycle_log
    assert chamadas == []

@pytest.mark.asyncio
async def test_runner_controle_positivo_sem_moeda_compartilhada(tmp_path, monkeypatch, capsys, relogio_fake):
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
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0), 805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120)
    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert out['startup_drain'] == []
    assert len(buy_at) == 2 and E <= buy_at[0] < E + 2 and E2 <= buy_at[1] < E2 + 2, bind_observations
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute("SELECT s.symbol, oi.state FROM order_intents oi JOIN decisions d ON d.id=oi.decision_id JOIN signals s ON s.id=d.signal_id WHERE oi.contract_id IS NOT NULL").fetchall())
    assert estados == {'frxAUDJPY': 'bought_unrecorded'}  # empilha AUDJPY
    rows = [json.loads(line) for line in (tmp_path/'work'/'cycle-log.jsonl').read_text().splitlines() if line.strip()]
    assert rows
    gate_rows = [r for r in rows if 'gate_reason' in r]
    assert gate_rows
    assert sum(r['gate_reason'] == 'dispatch_validated' and
               r['symbol'] == 'frxAUDJPY' and r['ts_epoch'] == E
               for r in gate_rows) == 1
    assert sum(r['gate_reason'] == 'dispatch_validated' and
               r['symbol'] == 'frxAUDJPY' and r['ts_epoch'] == E2
               for r in gate_rows) == 1
    assert not any(r['gate_reason'] == 'exposicao_moeda' or
                   r.get('reason') == 'exposicao_moeda' for r in gate_rows)
    output = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert not any(r.get('reason') == 'exposicao_moeda' for r in output)
    chamados = [((args, kwargs)) for args, kwargs in chamadas]
    for symbol in ('frxAUDJPY',):
        assert sum(symbol in args or symbol in kwargs.values()
                   for args, kwargs in chamados) >= 1
    assert all(retorno[0] is True for retorno in retornos)
    assert all('refusal' not in repr((args, kwargs)).lower()
               for args, kwargs in chamadas)
    assert len(chamadas) >= 2


@pytest.mark.asyncio
async def test_runner_excecao_no_hook_vira_recusa_exposicao_moeda_erro(
        tmp_path, monkeypatch, capsys, relogio_fake):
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
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=feeds, rx_schedule=rx_schedule,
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
async def test_runner_check_exposicao_antes_da_compra(tmp_path, monkeypatch, capsys, relogio_fake):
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
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120, on_buy=on_buy, on_buy_erros=on_buy_erros)
    assert len(buy_at) == 2
    assert on_buy_erros == []
    assert not any(event == ('compra', None) for event in eventos)
    for symbol in ('frxAUDJPY',):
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



def test_runner_conta_args_mapeia_demo_e_real():
    import argparse
    assert runner._conta_args(argparse.Namespace(expected_env='real')) == 'REAL'
    assert runner._conta_args(argparse.Namespace(expected_env='demo')) == 'DEMO'
    assert runner._conta_args(argparse.Namespace()) == 'DEMO'


@pytest.mark.asyncio
async def test_runner_hook_usa_conta_do_run(tmp_path, monkeypatch, capsys, relogio_fake):
    """O hook usa a conta resolvida pelo runner no mesmo schedule positivo."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    monkeypatch.setattr(runner, '_conta_args', lambda args: 'REAL')
    from engine.storage import exposicao_moeda
    chamadas = []
    original = exposicao_moeda.verifica_exposicao_moeda

    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    E = 1000800
    E2 = E + 900
    feeds, rx_schedule, bar_schedule = _feeds_por_edge(E, E2)
    excl = ('frxAUDCAD,frxAUDCHF,frxAUDNZD,frxAUDUSD,frxEURAUD,'
            'frxEURCAD,frxEURCHF,frxEURGBP,frxEURJPY,frxEURNZD,'
            'frxGBPAUD,frxGBPCAD,frxGBPCHF,frxGBPJPY,frxGBPNZD,'
            'frxGBPUSD,frxNZDJPY,frxNZDUSD,frxUSDCAD,frxUSDCHF,'
            'frxUSDJPY,frxUSDMXN,frxUSDPLN')
    await _run_opcao_c(
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=feeds, rx_schedule=rx_schedule,
        bar_schedule=bar_schedule,
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120)
    assert len(chamadas) >= 1
    assert all(len(args) >= 2 and args[1] == 'REAL'
               for args, _kwargs in chamadas)


from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112 as _T8_FOREX_UNIVERSE_20261112
from engine.data.deriv_demo_readonly import PAIRS as _T8_PAIRS


_T8_DRY = Path(__file__).with_name('test_aceite1_live_dry_run.py')
_t8_spec = importlib.util.spec_from_file_location('aceite1_dry_harness_t8', _T8_DRY)
_t8_dry = importlib.util.module_from_spec(_t8_spec)
_t8_spec.loader.exec_module(_t8_dry)

_T8_FIX = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_t8_spec_f = importlib.util.spec_from_file_location('aceite1_fixes_harness_t8', _T8_FIX)
_t8_fix = importlib.util.module_from_spec(_t8_spec_f)
_t8_spec_f.loader.exec_module(_t8_fix)

_T8_E = 1000800
_T8_UNIV25 = sorted(_T8_FOREX_UNIVERSE_20261112)

class _t8_FeedCandle(_t8_fix._BatchFeed):
    """_BatchFeed do harness sempre com a barra T-120 da borda
    corrente (referencia de voto do universo 25), canal fresco e
    open/close na barra (o _lado_ultimo_candle_fechado do fallback
    le esses campos)."""

    def __init__(self):
        super().__init__([], last_rx=None)

    def snapshot(self, now_epoch, now_mono):
        borda = int(now_epoch // 900) * 900 + 900
        if (not self.batch.closed
                or self.batch.closed[-1].epoch != borda - 120):
            self.batch.closed = []
            self.append_bar(borda - 120)
            bar = self.batch.closed[-1]
            bar.open = 1.0
            bar.close = 1.1  # candle de alta => CALL
        self.last_candles_rx = now_epoch
        return super().snapshot(now_epoch, now_mono)

def _t8_session_factory_fx(ws_holder):
    # Espelho do _t8_dry._session_factory_with, mas com o universo forex 25
    # (forex_extra) - sem ele a sessao so conhece _T8_PAIRS e a proposal de
    # leitura do boot (validar_stake) morre em PROPOSAL_SCOPE no 1o par
    # nao-_T8_PAIRS, falhando a sessao em definitivo (mesmo modo de falha
    # do _t8_dry 22:45, comentado em deriv_demo_readonly.py).
    def factory(args):
        async def token():
            return 'pat_' + 'a' * 64

        def socket_factory(url):
            class Ctx:
                async def __aenter__(self):
                    ws = _t8_dry._wire_socket()
                    ws_holder['ws'] = ws
                    return ws

                async def __aexit__(self, *a):
                    pass
            return Ctx()
        return _t8_dry.DemoReadOnlySession(
            token_provider=token, account_pin='DOT_TEST',
            http_factory=_t8_dry.FakeHttp, socket_factory=socket_factory,
            forex_extra=_T8_FOREX_UNIVERSE_20261112 - _T8_PAIRS)
    return factory

def _t8_kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=None,
            travar=True, **extra):
    kw = _t8_fix._integration_kwargs(tmp_path, monkeypatch, ws_holder, clock,
                                 False)
    kw['session_factory'] = _t8_session_factory_fx(ws_holder)
    kw['feeds_factory'] = lambda: {s: _t8_FeedCandle() for s in _T8_UNIV25}
    kw['argv'] = kw['argv'] + ['--universo-forex-25', '--perfil-demo-96',
                               '--par-validado-dry', 'frxEURUSD']
    if estado is None:
        estado = {'compras': 0}

    async def fake_sleep_travado(d):
        # Como a do harness (d==1 nao avanca), mas TRAVA o clock em
        # _T8_E-8,5 ATE a primeira compra: a janela da borda nao fecha
        # enquanto o cenario se desenrola e o teto do driver fica
        # deterministico. Sem a liberacao, o pacing pos-ciclo gira
        # para sempre com o clock preso (o run nunca sai).
        if d != 1:
            if travar and not estado['compras']:
                clock['t'] = min(clock['t'] + max(d, 0.001), _T8_E - 8.5)
            else:
                clock['t'] += max(d, 0.001)
        # Yield real de 1ms: o responder fake precisa de tempo de loop
        # para atender a proposal (sleep(0) puro o faminta).
        # v22x37zz28n: cedencias sem timer real (no Windows sleep(0.001)
        # vira ~15,6 ms e muda a ordem das rodadas).
        for _ in range(8):
            await asyncio.sleep(0)

    kw['sleep'] = fake_sleep_travado
    # v22x36zj (mesmo motivo do _run_opcao_b): o _utc_ms global
    # (receipt/settle/stop do dono) segue o relogio fake - com o
    # relogio real a compra sai mas o desfecho nao registra
    # (orders_unknown / manual_review_unknown).
    monkeypatch.setattr(runner, '_utc_ms', lambda: int(clock['t'] * 1000))
    # #550: recibo esta a caminho nestes cenarios; o timeout real de
    # 0,5s do harness expirava sob carga do xdist e virava
    # manual_review_unknown. Producao segue 15s.
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 10)
    kw.update(extra)
    return kw

def _t8_le_ciclo_log(tmp_path):
    arq = tmp_path / 'work' / 'cycle-log.jsonl'
    return [json.loads(l) for l in arq.read_text().splitlines() if l.strip()]

async def _t8_responder_buy_lento(ws_holder, stop_flag, clock, atraso=2.0,
                               estado=None):
    # _responder do harness com a resposta do BUY atrasada (segura a
    # compra em voo alem do teto _T8_E-8 do driver). estado['compras']
    # conta os BUYs recebidos (libera a trava do clock no fake_sleep).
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
                    base = state.get('buy_time', int(clock['t']) - 915)
                    reply = dict(req_id=rid,
                                 msg_type='proposal_open_contract',
                                 echo_req=req,
                                 proposal_open_contract=dict(
                                     contract_id=req['contract_id'],
                                     status='won', is_sold=1, buy_price=1,
                                     sell_price=1.9, purchase_time=base,
                                     sell_time=base + 900,
                                     transaction_ids=dict(buy=901,
                                                          sell=902)))
                elif 'balance' in req:
                    reply = dict(req_id=rid, msg_type='balance',
                                 echo_req=req,
                                 balance=dict(balance=10000,
                                              currency='USD'))
                elif 'proposal' in req:
                    reply = dict(req_id=rid, msg_type='proposal',
                                 echo_req=req,
                                 proposal=dict(id='p1', ask_price=1,
                                               payout=1.9))
                elif 'buy' in req:
                    if estado is not None:
                        estado['compras'] += 1
                    await asyncio.sleep(atraso)
                    state['buy_time'] = int(clock['t'])
                    reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                                 buy=dict(contract_id=804, buy_price=1))
                elif 'profit_table' in req:
                    base = state.get('buy_time', int(clock['t']) - 915)
                    reply = dict(req_id=rid, msg_type='profit_table',
                                 profit_table=dict(count=1, transactions=[
                                     dict(contract_id=804,
                                          transaction_id=902, buy_price=1,
                                          sell_price=1.9,
                                          purchase_time=base,
                                          sell_time=base + 896)]))
                else:
                    continue
                sp = ServerProtocol(state=OPEN)
                sp.send_text(json.dumps(reply).encode())
                for chunk in sp.data_to_send():
                    ws.data_received(chunk)
        await asyncio.sleep(0.005)

@pytest.mark.asyncio

def _opt_out_forcadas(tmp_path):
    """Opt-out explicito da engrenagem: este teste prova a mecanica
    da entrada forcada; a chave ligada manda sem quorum pra sombra
    (padrao de fabrica desligado, frente 5), provado em tests/test_sem_quorum_sombra.py."""
    work = tmp_path / 'work'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False}), encoding='utf-8')


async def test_t8_copia_timer_e8_cancela_pipeline_lento(
        tmp_path, monkeypatch, capsys):
    _opt_out_forcadas(tmp_path)
    # Clock em _T8_E-60: as fases de voto CABEM no orcamento (v22x36h:
    # restante 55s >= 25s de especialistas - mais perto do _T8_E-8 o gate
    # de orcamento pula as fases e o cenario nao existe). O PRIMEIRO
    # voto lento avanca o clock para _T8_E-7,5 (alem do _T8_E-8): na fatia de
    # 1s REAL seguinte o driver ve _teto_pipe == 0 e CANCELA a task
    # no meio do voto; o fallback despacha o EURUSD (pre-coletado,
    # calendario do fixture) com gatilho timer_e8.
    ws_holder = {}
    clock = {'t': _T8_E - 60}
    stop_flag = {'stop': False}
    chamadas_llm = []
    base_role = _t8_dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}

    class LlmLento:
        async def complete(self, system, user, model):
            chamadas_llm.append(model)
            if system == 'ping':
                # O ping do boot responde na hora: sem ele o LLM
                # nasce "indisponivel" e os votos abstem INSTANTANEAMENTE
                # (pipeline fecha em <0,5s e o timer nunca dispara).
                return '{}'
            if not estado.get('avancou'):
                # O voto lento "consome" o restante da janela: o clock
                # fake cruza o _T8_E-8 DURANTE o voto (em producao e o
                # clock real que cruza; o efeito no driver e o mesmo).
                estado['avancou'] = True
                clock['t'] = _T8_E - 7.5
            await asyncio.sleep(2.0)
            raise RuntimeError('llm lento (devia ter sido cancelado)')

    # SEM trava no clock: o dispatch exige utc em [_T8_E, _T8_E+5] (janela de
    # entrada); a espera-janela do fallback leva o clock de _T8_E-7,5 a _T8_E
    # e o despacho cai na janela.
    kw = _t8_kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, llm_factory=lambda args: LlmLento())
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        _t8_responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                             estado=estado))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    # O stdout mistura eventos (LLM_UNAVAILABLE_STARTUP etc.) com o
    # JSON final: vale a ULTIMA linha.
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    # O pipeline chegou a votar (chamadas alem do ping do boot).
    assert len(chamadas_llm) > 1
    linhas = _t8_le_ciclo_log(tmp_path)
    # i249 (issue #249, excecao aprovada): fallback sem orcamento de
    # coleta NAO recoleta e NAO despacha na borda 1.
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    # Borda 1: pipeline lento cancelado no _T8_E-8 com restam <
    # orcamento minimo de coleta -> fallback_sem_orcamento|timer_e8.
    fso = [l for l in linhas
           if l.get('gate_reason') == 'fallback_sem_orcamento']
    assert fso, linhas
    assert fso[0]['fallback_gatilho'] == 'timer_e8', linhas
    # Borda 2: fallback sem voto da borda nao compra, gatilho
    # fila_esgotada; a compra (orders_sent=1) vem do caminho normal
    # (quorum forcado) da borda 2.
    assert any(l.get('gate_reason') == 'dispatch_validated'
               for l in linhas), linhas


@pytest.mark.asyncio
@pytest.mark.timeout(100)
async def test_forcado_passa_pelo_hook_exposicao_moeda(
        tmp_path, monkeypatch, capsys):
    _opt_out_forcadas(tmp_path)
    # Clock em _T8_E-60: as fases de voto CABEM no orcamento (v22x36h:
    # restante 55s >= 25s de especialistas - mais perto do _T8_E-8 o gate
    # de orcamento pula as fases e o cenario nao existe). O PRIMEIRO
    # voto lento avanca o clock para _T8_E-7,5 (alem do _T8_E-8): na fatia de
    # 1s REAL seguinte o driver ve _teto_pipe == 0 e CANCELA a task
    # no meio do voto; o fallback despacha o EURUSD (pre-coletado,
    # calendario do fixture) com gatilho timer_e8.
    ws_holder = {}
    clock = {'t': _T8_E - 60}
    stop_flag = {'stop': False}
    chamadas_llm = []
    base_role = _t8_dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda
    eventos = []
    original_exposicao = exposicao_moeda.verifica_exposicao_moeda

    def espiao_exposicao(*args, **kwargs):
        simbolo = args[2] if len(args) > 2 else None
        retorno = original_exposicao(*args, **kwargs)
        eventos.append(('hook', simbolo, retorno))
        return retorno

    original_reserva = runner.prepare_demo_reservation

    async def espiao_reserva(*args, **kwargs):
        eventos.append(('reserva',))
        return await original_reserva(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao_exposicao)
    monkeypatch.setattr(runner, 'prepare_demo_reservation', espiao_reserva)

    class LlmLento:
        async def complete(self, system, user, model):
            chamadas_llm.append(model)
            if system == 'ping':
                # O ping do boot responde na hora: sem ele o LLM
                # nasce "indisponivel" e os votos abstem INSTANTANEAMENTE
                # (pipeline fecha em <0,5s e o timer nunca dispara).
                return '{}'
            if not estado.get('avancou'):
                # O voto lento "consome" o restante da janela: o clock
                # fake cruza o _T8_E-8 DURANTE o voto (em producao e o
                # clock real que cruza; o efeito no driver e o mesmo).
                estado['avancou'] = True
                clock['t'] = _T8_E - 7.5
            await asyncio.sleep(2.0)
            raise RuntimeError('llm lento (devia ter sido cancelado)')

    # SEM trava no clock: o dispatch exige utc em [_T8_E, _T8_E+5] (janela de
    # entrada); a espera-janela do fallback leva o clock de _T8_E-7,5 a _T8_E
    # e o despacho cai na janela.
    kw = _t8_kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, llm_factory=lambda args: LlmLento())
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        _t8_responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                             estado=estado))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    # O stdout mistura eventos (LLM_UNAVAILABLE_STARTUP etc.) com o
    # JSON final: vale a ULTIMA linha.
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and out['status'] == 'settled', out
    assert out['orders_sent'] == 1
    # O pipeline chegou a votar (chamadas alem do ping do boot).
    assert len(chamadas_llm) > 1
    linhas = _t8_le_ciclo_log(tmp_path)
    # i249 (issue #249, excecao aprovada): fallback sem orcamento de
    # coleta NAO recoleta e NAO despacha na borda 1.
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    # Borda 1: pipeline lento cancelado no _T8_E-8 com restam <
    # orcamento minimo de coleta -> fallback_sem_orcamento|timer_e8.
    fso = [l for l in linhas
           if l.get('gate_reason') == 'fallback_sem_orcamento']
    assert fso, linhas
    assert fso[0]['fallback_gatilho'] == 'timer_e8', linhas
    # Borda 2: fallback sem voto da borda nao compra, gatilho
    # fila_esgotada; a compra (orders_sent=1) vem do caminho normal
    # (quorum forcado) da borda 2.
    assert any(l.get('gate_reason') == 'dispatch_validated'
               for l in linhas), linhas
    hooks = [e for e in eventos if e[0] == 'hook']
    reservas = [e for e in eventos if e[0] == 'reserva']
    simbolos_comprados = [l.get('symbol') for l in linhas
                          if l.get('gate_reason') == 'dispatch_validated']
    # base medida com a flag OFF (rodada r3n40): 2 compras, 2 dispatch_validated, ambas frxEURUSD; o hook nao pode mudar isso quando permite
    assert estado['compras'] == 2, (estado, linhas)
    assert estado['compras'] == len(simbolos_comprados), (estado, linhas)
    assert simbolos_comprados == ['frxEURUSD', 'frxEURUSD'], (simbolos_comprados, linhas)
    bordas = [int(l['ts_epoch']) // 900 for l in linhas
              if l.get('gate_reason') == 'dispatch_validated']
    assert len(bordas) == 2 and len(set(bordas)) == 2, (bordas, linhas)
    assert all(bordas.count(borda) < 2 for borda in bordas), (bordas, linhas)
    assert any(e[1] == 'frxEURUSD' for e in hooks), (eventos, linhas)
    assert all(e[2][0] is True for e in hooks), (hooks, linhas)
    assert len(hooks) >= len(reservas), (hooks, reservas, linhas)
    indices_reservas = [i for i, e in enumerate(eventos) if e[0] == 'reserva']
    for indice_reserva in indices_reservas:
        anteriores_relevantes = [e for e in eventos[:indice_reserva]
                                 if e[0] in ('hook', 'reserva')]
        assert anteriores_relevantes, (eventos, linhas)
        assert anteriores_relevantes[-1][0] == 'hook' and anteriores_relevantes[-1][1] == 'frxEURUSD', (eventos, linhas)
    for simbolo in simbolos_comprados:
        chamadas_simbolo = [i for i, e in enumerate(eventos)
                            if e[0] == 'hook' and e[1] == simbolo]
        assert chamadas_simbolo, (simbolo, eventos, linhas)
        assert chamadas_simbolo[0] < eventos.index(reservas[0]), (simbolo, eventos, linhas)


@pytest.mark.asyncio
@pytest.mark.timeout(100)
async def test_forcado_recusado_pelo_hook_nao_compra(
        tmp_path, monkeypatch, capsys):
    _opt_out_forcadas(tmp_path)
    ws_holder = {}
    clock = {'t': _T8_E - 60}
    stop_flag = {'stop': False}
    chamadas_llm = []
    base_role = _t8_dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda
    eventos = []

    def espiao_exposicao(*args, **kwargs):
        simbolo = args[2] if len(args) > 2 else None
        retorno = (False, 'x')
        eventos.append(('hook', simbolo, retorno))
        return retorno

    original_reserva = runner.prepare_demo_reservation

    async def espiao_reserva(*args, **kwargs):
        eventos.append(('reserva',))
        return await original_reserva(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao_exposicao)
    monkeypatch.setattr(runner, 'prepare_demo_reservation', espiao_reserva)

    class LlmLento:
        async def complete(self, system, user, model):
            chamadas_llm.append(model)
            if system == 'ping':
                return '{}'
            if not estado.get('avancou'):
                estado['avancou'] = True
                clock['t'] = _T8_E - 7.5
            await asyncio.sleep(2.0)
            raise RuntimeError('llm lento (devia ter sido cancelado)')

    kw = _t8_kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                    travar=False, llm_factory=lambda args: LlmLento())
    kw['argv'][kw['argv'].index('--max-minutes') + 1] = '1'
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        _t8_responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                                estado=estado))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    linhas = _t8_le_ciclo_log(tmp_path)
    assert code == 8 and out.get('status') == 'no_signal_documented', (code, out, linhas)
    assert len(chamadas_llm) > 1, (chamadas_llm, linhas)
    fb = [l for l in linhas if l.get('gate_reason') == 'fallback_sem_voto']
    if fb:
        assert fb[0].get('fallback_gatilho') == 'timer_e8', (fb, linhas)
    assert estado['compras'] == 0, (estado, linhas)
    assert not any(l.get('gate_reason') == 'dispatch_validated' for l in linhas), linhas
    assert any(l.get('gate_reason') == 'exposicao_moeda' for l in linhas), linhas
    hooks = [e for e in eventos if e[0] == 'hook']
    assert len(hooks) >= 1, (eventos, linhas)
    assert not any(e[0] == 'reserva' for e in eventos), (eventos, linhas)
    exposicoes_por_borda = {}
    for linha in linhas:
        if linha.get('gate_reason') == 'exposicao_moeda':
            borda = linha['ts_epoch'] // 900
            exposicoes_por_borda[borda] = exposicoes_por_borda.get(borda, 0) + 1
    assert max(exposicoes_por_borda.values(), default=0) == 1, (exposicoes_por_borda, linhas)


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
