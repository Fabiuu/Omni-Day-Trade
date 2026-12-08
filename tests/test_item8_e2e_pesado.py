"""E2E pesado do item 8 (#237): runner.run completo, borda multi-par."""
import asyncio
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
import tests.test_aceite1_live_dry_run as dry

import scripts.aceite_1_live_demo as runner

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)


async def _run_multi(tmp_path, monkeypatch, capsys, *, feeds, rx_schedule=(),
                       bar_schedule=(), extra_argv=(), poc_overrides=None,
                       stop_at_clock=None, clock_start=1000500.0, on_buy=None,
                       on_buy_erros=None, atraso_broker_s=0,
                       forex_extra=frozenset(), avanca_nao_principal=True):
    """Runner do harness pinado, com relogio iniciado antes da ancora."""
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    ws_holder = {}
    clock = {'t': clock_start}
    stop_flag = {'stop': False}
    buy_at = []
    buys_req = []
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
                        buys_req.append(req)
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
                        proposal_id = f"p-{req.get('underlying_symbol')}"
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
                _aplicar_instantes()
                await asyncio.sleep(0)
            finally: principal['dormindo']=False
        elif principal['dormindo'] and d != 1 and avanca_nao_principal:
            clock['t'] += max(d,.001); _aplicar_instantes(); await asyncio.sleep(0)
        else: await asyncio.sleep(0)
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
                                   forex_extra=forex_extra)
    kwargs=dict(session_factory=session_factory,llm_factory=lambda args: dry.FakeLlm(),calendar_factory=lambda:None,sleep=fake_sleep,sleep_e8=fake_sleep_e8,feed_pump=fake_pump,utc=lambda:clock['t'],now_ms=lambda:int(clock['t']*1000),feeds_factory=lambda:feeds,argv=['--aceite1-live-demo','--service','svc','--username','usr','--pin','DOT_TEST','--llm-service','lsvc','--llm-username','lusr','--db-path',str(tmp_path/'a.sqlite'),'--work-root',str(tmp_path/'work'),'--max-minutes','5',*extra_argv])
    tasks=[asyncio.ensure_future(selective()),asyncio.ensure_future(broker())]
    try: code=await runner.run(**kwargs)
    finally:
        stop_flag['stop']=True
        for task in tasks: task.cancel()
    return code,buy_at,buys_req,json.loads(capsys.readouterr().out)




E = 1000800
SIMBOLOS4 = ('frxEURCHF', 'frxGBPJPY', 'frxAUDCAD', 'frxNZDUSD')
RX = (E - 63, E - 33, E - 3, E + 2, E + 32)


def _excl(simbolos):
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    return ','.join(sorted(set(FOREX_UNIVERSE_20261112) - set(simbolos)))


def _feeds(simbolos):
    return {s: fx._BatchFeed([E - 150], last_rx=E - 78) for s in simbolos}


def _llm_por_simbolo(monkeypatch, tabela, vistos):
    async def complete(self, system, user, model):
        achado = next((s for s in tabela if ('Ativo: ' + s) in user), None)
        vistos.append(achado)
        direction, conf = tabela.get(achado, ('CALL', 0.9))
        return json.dumps({'direction': direction, 'confidence': conf,
                           'rationale': 'fixture'})
    monkeypatch.setattr(dry.FakeLlm, 'complete', complete)


@pytest.mark.asyncio
async def test_e2e_4_pares_pernas_disjuntas_3_compras_e_teto(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    vistos = []
    _llm_por_simbolo(monkeypatch, {'frxEURCHF': ('CALL', 0.95),
                                   'frxGBPJPY': ('CALL', 0.90),
                                   'frxAUDCAD': ('CALL', 0.85),
                                   'frxNZDUSD': ('CALL', 0.80)}, vistos)
    code, buy_at, buys_req, out = await _run_multi(
        tmp_path, monkeypatch, capsys, feeds=_feeds(SIMBOLOS4),
        rx_schedule=RX, bar_schedule=(),
        poc_overrides={804 + i: dict(status='open', is_sold=0)
                       for i in range(4)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols',
                    _excl(SIMBOLOS4)),
        stop_at_clock=E + 120, forex_extra=frozenset(SIMBOLOS4),
        # Relogio fake: so a task principal avanca (senao o polling das
        # fases A1 inflaciona o relogio 250 ms por contrato; medido).
        avanca_nao_principal=False)
    diag = repr((set(vistos), len(buy_at), out))
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    assert len(buy_at) == 3 and all(E <= t < E + 3 for t in buy_at), diag
    comprados = {r['buy'].removeprefix('p-') for r in buys_req}
    assert len(buys_req) == 3 and comprados == {
        'frxEURCHF', 'frxGBPJPY', 'frxAUDCAD'}, diag
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        linhas = conn.execute(
            'SELECT s.symbol, oi.state, oi.contract_id FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id '
            'JOIN signals s ON s.id=d.signal_id '
            'WHERE oi.contract_id IS NOT NULL').fetchall()
    assert len(linhas) == 3, (linhas, diag)
    assert {l[1] for l in linhas} == {'bought_unrecorded'}, linhas
    assert len({l[2] for l in linhas}) == 3, linhas
    clog = [json.loads(l) for l in (
        tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
        if l.strip()]
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_validated']
    assert len(disp) == 3, (len(disp), diag)
    assert 'frxNZDUSD' not in {r.get('symbol') for r in disp}, diag
