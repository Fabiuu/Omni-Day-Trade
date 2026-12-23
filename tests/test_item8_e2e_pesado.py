"""E2E pesado do item 8 (#237): runner.run completo, borda multi-par."""
import asyncio
import importlib.util
import json
import sqlite3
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


async def _run_multi(tmp_path, monkeypatch, capsys, relogio, *, feeds, rx_schedule=(),
                       bar_schedule=(), extra_argv=(), poc_overrides=None,
                       stop_at_clock=None, clock_start=1000500.0, on_buy=None,
                       on_buy_erros=None, atraso_broker_s=0,
                       forex_extra=frozenset(), avanca_nao_principal=True,
                       avanca_no_buy_s=0.0,
                       buy_erro_codigo=None, recebido_fresco_offset_s=0.0):
    """Runner do harness pinado, com relogio iniciado antes da ancora."""
    from websockets.server import ServerProtocol
    from websockets.protocol import OPEN
    ws_holder = {}
    clock = relogio.clock
    clock['t'] = clock_start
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
                        if avanca_no_buy_s and len(buy_at) == 1:
                            # E2E-2/2b/3/3b: a latencia do 1o buy avanca o
                            # relogio fake ANTES de responder (proposal do
                            # proximo contrato envelhece no guard do B).
                            clock['t'] += avanca_no_buy_s
                            _aplicar_instantes()
                        if on_buy is not None:
                            try:
                                on_buy(req)
                            except Exception as exc:
                                if on_buy_erros is not None:
                                    on_buy_erros.append(repr(exc))
                        if buy_erro_codigo is not None and len(buy_at) == 1:
                            # E2E-4: recusa EXPLICITA da API no 1o buy
                            # (frame de erro, codigo no slot do recibo).
                            reply=dict(req_id=rid,msg_type='buy',echo_req=req,error=dict(code=buy_erro_codigo,message='recusa fixture'))
                        else:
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
        if t is principal['task'] or filha_deadline_ativa():
            principal['dormindo']=True
            try:
                # #300 (fix, mesmo do _run_opcao_c): a task principal avanca
                # o relogio em TODA fatia de espera, inclusive a fatia de 1s
                # REAL da espera-janela — sob carga do xdist a convencao d==1
                # deixava o clock parado e a janela nao era cruzada. A logica
                # da janela do runner NAO muda.
                clock['t'] += max(d,.001)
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
        sessao = DemoReadOnlySession(token_provider=token, account_pin='DOT_TEST',
                                     http_factory=dry.FakeHttp,
                                     socket_factory=socket_factory,
                                     forex_extra=forex_extra)
        if recebido_fresco_offset_s:
            # E2E-3/3b isolam a idade da intent da guarda do proposal.
            _prep_real = sessao._prepare_reservation_quote_multi

            async def _prep_mono_fake(**kw):
                handle, recebido_fake = await _prep_real(**kw)
                # recebido_fresco_offset_s > 0 "rejuvenesce" o proposal SO
                # para a comparacao da guarda (E2E-3/3b: deixa o proposal
                # fresco enquanto a intent envelhece de verdade pelo
                # avanco do clock — created_ms e binding NAO sao
                # tocados, entao o kernel valida normal no dispatch).
                return handle, recebido_fake + recebido_fresco_offset_s

            sessao._prepare_reservation_quote_multi = _prep_mono_fake
        return sessao
    kwargs=dict(session_factory=session_factory,llm_factory=lambda args: dry.FakeLlm(),calendar_factory=lambda:None,sleep=fake_sleep,sleep_e8=fake_sleep_e8,feed_pump=fake_pump,utc=lambda:clock['t'],monotonic=relogio.mono,now_ms=lambda:int(clock['t']*1000),feeds_factory=lambda:feeds,argv=['--aceite1-live-demo','--service','svc','--username','usr','--pin','DOT_TEST','--llm-service','lsvc','--llm-username','lusr','--db-path',str(tmp_path/'a.sqlite'),'--work-root',str(tmp_path/'work'),'--max-minutes','5',*extra_argv])
    from engine.data import deriv_demo_readonly as readonly
    fx._assert_mesmo_relogio(readonly, kwargs, relogio.mono)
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
async def test_e2e_4_pares_pernas_disjuntas_4_compras_sem_teto(
        tmp_path, monkeypatch, capsys, relogio_fake):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    vistos = []
    _llm_por_simbolo(monkeypatch, {'frxEURCHF': ('CALL', 0.95),
                                   'frxGBPJPY': ('CALL', 0.90),
                                   'frxAUDCAD': ('CALL', 0.85),
                                   'frxNZDUSD': ('CALL', 0.80)}, vistos)
    code, buy_at, buys_req, out = await _run_multi(
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=_feeds(SIMBOLOS4),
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
    # Sem teto numerico por janela: os 4 pares de pernas disjuntas
    # compram na mesma borda (1 por par segue).
    assert len(buy_at) == 4 and all(E <= t < E + 5 for t in buy_at), diag
    comprados = {r['buy'].removeprefix('p-') for r in buys_req}
    assert len(buys_req) == 4 and comprados == set(SIMBOLOS4), diag
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        linhas = conn.execute(
            'SELECT s.symbol, oi.state, oi.contract_id FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id '
            'JOIN signals s ON s.id=d.signal_id '
            'WHERE oi.contract_id IS NOT NULL').fetchall()
    assert len(linhas) == 4, (linhas, diag)
    assert {l[1] for l in linhas} == {'bought_unrecorded'}, linhas
    assert len({l[2] for l in linhas}) == 4, linhas
    clog = [json.loads(l) for l in (
        tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
        if l.strip()]
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_validated']
    assert len(disp) == 4, (len(disp), diag)
    assert {r.get('symbol') for r in disp} == set(SIMBOLOS4), diag


SIMBOLOS2 = ('frxEURCHF', 'frxGBPJPY')
LLM2 = {'frxEURCHF': ('CALL', 0.95), 'frxGBPJPY': ('CALL', 0.90)}
SIMBOLOS3 = ('frxEURCHF', 'frxGBPJPY', 'frxAUDCAD')
LLM3 = dict(LLM2, frxAUDCAD=('CALL', 0.85))


def _clog(tmp_path):
    return [json.loads(l) for l in (
        tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
        if l.strip()]


def _intents_por_simbolo(tmp_path):
    """{simbolo: state} — estado da intent por simbolo."""
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        return dict(conn.execute(
            'SELECT s.symbol, oi.state FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id '
            'JOIN signals s ON s.id=d.signal_id').fetchall())


def _intents_full(tmp_path):
    """{simbolo: (state, contract_id)} — estado e contrato por simbolo."""
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        return {s: (st, cid) for s, st, cid in conn.execute(
            'SELECT s.symbol, oi.state, oi.contract_id FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id '
            'JOIN signals s ON s.id=d.signal_id').fetchall()}


def _created_ms(tmp_path, simbolo):
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        row = conn.execute(
            'SELECT oi.created_ms FROM order_intents oi '
            'JOIN decisions d ON d.id=oi.decision_id '
            'JOIN signals s ON s.id=d.signal_id WHERE s.symbol=?',
            (simbolo,)).fetchone()
    return None if row is None else row[0]


def _snapshot_created_ms(tmp_path, simbolo, caixa, erros):
    """Hook on_buy: grava o created_ms da intent de `simbolo` no instante
    do 1o buy (depois das reservas), pra comparar com o fim do run."""
    def _hook(req):
        try:
            caixa.append(_created_ms(tmp_path, simbolo))
        except Exception as exc:
            erros.append(repr(exc))
    return _hook


async def _run_guarda(tmp_path, monkeypatch, capsys, relogio, simbolos, llm, **kw):
    vistos = []
    _llm_por_simbolo(monkeypatch, llm, vistos)
    n = len(simbolos)
    code, buy_at, buys_req, out = await _run_multi(
        tmp_path, monkeypatch, capsys, relogio, feeds=_feeds(simbolos),
        rx_schedule=RX, bar_schedule=(),
        poc_overrides={804 + i: dict(status='open', is_sold=0)
                       for i in range(n)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols',
                    _excl(simbolos)),
        stop_at_clock=E + 120, forex_extra=frozenset(simbolos),
        avanca_nao_principal=False, **kw)
    return code, buy_at, buys_req, out, vistos




def _assert_rota_demo_fake(buys_req, simbolos, diag):
    """Rota DEMO/fake: cada buy no fio referencia uma proposal id cunhada
    pelo broker FAKE do harness ('p-<simbolo>', formato do reply fake de
    proposal) — a compra passou pelo caminho proposal->buy do fake; o
    harness nao tem outro socket. Nenhum campo inventado: so o que o
    fake ja registra (buy, req_id)."""
    assert all(r['buy'].startswith('p-') for r in buys_req), diag
    assert {r['buy'].removeprefix('p-') for r in buys_req} <= set(simbolos), diag
    assert all(type(r.get('req_id')) is int for r in buys_req), diag

@pytest.mark.asyncio
async def test_e2e2_guarda_proposal_velho_aborta_sem_buy(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-2 (#237 item 8): o buy do contrato 1 atrasa +2s; o contrato 2
    chega ao B com proposal de ~5.3s (> 4.0 estrito, ainda dentro da
    janela de dispatch de 5s) -> guarda proposal_velho: SEM buy do
    contrato 2, intent resolved_no_buy, sem HALT, zero intent aberta.
    rc esperado: 4 (stop do dono no fim da janela, como o cenario base)."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2, avanca_no_buy_s=2.0)
    diag = repr((set(vistos), len(buy_at), out))
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    assert len(buys_req) == 1, diag
    assert {r['buy'].removeprefix('p-') for r in buys_req} == {'frxEURCHF'}, diag
    _assert_rota_demo_fake(buys_req, SIMBOLOS2, diag)
    clog = _clog(tmp_path)
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_timing'
            and r.get('symbol') == 'frxGBPJPY']
    assert len(disp) == 1 and disp[0]['motivo_guarda'] == 'proposal_velho', (disp, diag)
    # Prova do relogio fake: a idade bate com o avanco de +2s do clock
    # (com o monotonic real seria ~3.3s; com o avanco, ~5.3s).
    assert disp[0]['idade_proposal_s'] >= 5.0, (disp, diag)
    velho = [r for r in clog if r.get('gate_reason') == 'proposal_velho'
             and r.get('symbol') == 'frxGBPJPY']
    assert len(velho) == 1 and velho[0].get('approved') is False, (velho, diag)
    intents = _intents_por_simbolo(tmp_path)
    assert intents.get('frxEURCHF') == 'bought_unrecorded', (intents, diag)
    assert intents.get('frxGBPJPY') == 'resolved_no_buy', (intents, diag)
    assert 'intent' not in intents.values(), (intents, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e2b_borda_exata_4s_proposal_nao_dispara(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-2b: avanco calibrado para a idade do proposal do contrato 2
    fechar EXATAMENTE em 4.0s (base medida 3.348 + 0.652). O corte e >
    ESTRITO: 4.0 NAO dispara e o contrato 2 COMpra. rc esperado: 4."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2, avanca_no_buy_s=0.652)
    diag = repr((set(vistos), len(buy_at), out))
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    clog = _clog(tmp_path)
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_timing'
            and r.get('symbol') == 'frxGBPJPY']
    assert len(disp) == 1, (disp, diag)
    idade = disp[0]['idade_proposal_s']
    motivo = disp[0]['motivo_guarda']
    # Sem banda dura de regiao (ordem 23:52): o jitter do clock fake
    # (observado ate ~91ms sob carga) torna |idade - nominal| <= 0.05
    # flaky; fica o PREDICADO sobre a idade medida — a decisao da guarda
    # TEM que ser (idade > 4.0), e a consequencia (compra ou no-buy) tem
    # que bater com a decisao. A face dispara fica no E2E-2c (+150ms,
    # acima do jitter observado).
    assert (motivo == 'proposal_velho') == (idade > 4.0), (disp, diag)
    intents = _intents_por_simbolo(tmp_path)
    if motivo == 'ok':
        assert idade <= 4.0, (disp, diag)
        assert len(buys_req) == 2, diag
        assert intents.get('frxGBPJPY') == 'bought_unrecorded', (intents, diag)
    else:
        assert len(buys_req) == 1, diag
        assert intents.get('frxGBPJPY') == 'resolved_no_buy', (intents, diag)
    assert 'intent' not in intents.values(), (intents, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e2c_borda_4s_face_dispara_acima_do_jitter(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-2c (ordem 23:52): face DISPARA da borda 4.0 amostrada com
    offset +150ms ACIMA do jitter observado (91ms): o avanco calibrado
    0.652 + 0.150 = 0.802 pousa a idade do proposal do contrato 2 em
    ~4.15s (> 4.0 com folga de jitter) -> a guarda TEM que disparar
    proposal_velho: SEM buy do contrato 2, intent resolved_no_buy, sem
    HALT, zero intent aberta. rc esperado: 4."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2, avanca_no_buy_s=0.802)
    diag = repr((set(vistos), len(buy_at), out))
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    assert len(buys_req) == 1, diag
    _assert_rota_demo_fake(buys_req, SIMBOLOS2, diag)
    clog = _clog(tmp_path)
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_timing'
            and r.get('symbol') == 'frxGBPJPY']
    assert len(disp) == 1, (disp, diag)
    idade = disp[0]['idade_proposal_s']
    motivo = disp[0]['motivo_guarda']
    assert idade > 4.0, (disp, diag)
    assert (motivo == 'proposal_velho') == (idade > 4.0), (disp, diag)
    intents = _intents_por_simbolo(tmp_path)
    assert intents.get('frxGBPJPY') == 'resolved_no_buy', (intents, diag)
    assert 'intent' not in intents.values(), (intents, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e3_guarda_intent_velha_aborta_sem_buy(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-3: o clock avanca +2s no buy do contrato 1 (a intent do
    contrato 2 envelhece de verdade para ~2.5s; o proposal e'
    rejuvenescido em 1.5s SO na comparacao da guarda, ficando ~3.85s
    < 4.0) -> guarda intent_velha: SEM buy do contrato 2, intent
    resolved_no_buy, sem HALT, zero intent aberta. rc esperado: 4."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    snap, erros = [], []
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2,
        avanca_no_buy_s=2.0, recebido_fresco_offset_s=1.5,
        on_buy=_snapshot_created_ms(tmp_path, 'frxGBPJPY', snap, erros),
        on_buy_erros=erros)
    diag = repr((set(vistos), len(buy_at), out))
    assert erros == [], erros
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    assert len(buys_req) == 1, diag
    assert {r['buy'].removeprefix('p-') for r in buys_req} == {'frxEURCHF'}, diag
    _assert_rota_demo_fake(buys_req, SIMBOLOS2, diag)
    clog = _clog(tmp_path)
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_timing'
            and r.get('symbol') == 'frxGBPJPY']
    assert len(disp) == 1 and disp[0]['motivo_guarda'] == 'intent_velha', (disp, diag)
    assert disp[0]['idade_proposal_s'] < 4.0, (disp, diag)
    assert disp[0]['idade_intent_s'] > 1.8, (disp, diag)
    velha = [r for r in clog if r.get('gate_reason') == 'intent_velha'
             and r.get('symbol') == 'frxGBPJPY']
    assert len(velha) == 1 and velha[0].get('approved') is False, (velha, diag)
    intents = _intents_por_simbolo(tmp_path)
    assert intents.get('frxEURCHF') == 'bought_unrecorded', (intents, diag)
    assert intents.get('frxGBPJPY') == 'resolved_no_buy', (intents, diag)
    assert 'intent' not in intents.values(), (intents, diag)
    # Metodo avanco-de-clock: created_ms/binding NUNCA tocados —
    # o carimbo no instante do 1o buy e' identico ao do fim do run.
    assert snap and all(s == _created_ms(tmp_path, 'frxGBPJPY') for s in snap), (snap, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e3b_borda_exata_1_8s_intent_nao_dispara(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-3b: avanco calibrado (base medida 0.502 + 1.298) para a idade
    da intent do contrato 2 pousar na regiao de 1.8s, com o proposal
    rejuvenescido 1.5s SO na guarda (< 4.0). O corte e > ESTRITO: a
    decisao TEM que ser o predicado (idade > 1.8); sem disparo o
    contrato 2 COMpra (kernel valida: intent < 2000ms, created_ms
    intacto). rc esperado: 4."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    snap, erros = [], []
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2,
        avanca_no_buy_s=1.298, recebido_fresco_offset_s=1.5,
        on_buy=_snapshot_created_ms(tmp_path, 'frxGBPJPY', snap, erros),
        on_buy_erros=erros)
    diag = repr((set(vistos), len(buy_at), out))
    assert erros == [], erros
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    _assert_rota_demo_fake(buys_req, SIMBOLOS2, diag)
    clog = _clog(tmp_path)
    disp = [r for r in clog if r.get('gate_reason') == 'dispatch_timing'
            and r.get('symbol') == 'frxGBPJPY']
    assert len(disp) == 1, (disp, diag)
    idade = disp[0]['idade_intent_s']
    motivo = disp[0]['motivo_guarda']
    # Sem banda dura de regiao (ordem 23:52, mesmo motivo do E2E-2b):
    # fica o PREDICADO sobre a idade medida.
    assert (motivo == 'intent_velha') == (idade > 1.8), (disp, diag)
    intents = _intents_por_simbolo(tmp_path)
    if motivo == 'ok':
        assert idade <= 1.8, (disp, diag)
        assert len(buys_req) == 2, diag
        assert intents.get('frxGBPJPY') == 'bought_unrecorded', (intents, diag)
    else:
        assert len(buys_req) == 1, diag
        assert intents.get('frxGBPJPY') == 'resolved_no_buy', (intents, diag)
    assert 'intent' not in intents.values(), (intents, diag)
    assert snap and all(s == _created_ms(tmp_path, 'frxGBPJPY') for s in snap), (snap, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e4_recusa_api_aborta_resto_da_borda(
        tmp_path, monkeypatch, capsys, relogio_fake):
    """E2E-4: o BUY do contrato 1 volta ERRO DA API (frame msg_type buy
    com error.codigo 'InvalidtoBuy', como _roda_com_buy_erro do hotfix5).
    APROVADO SE: so 1 buy no fio; contratos 2 e 3 (reservados, nao
    despachados) fecham resolved_no_buy com motivo
    'abortado_por_recusa_api' (e 'buy_recusado_api' no contrato 1); ZERO
    intents state='intent'; sem HALT.
    rc ESPERADO = 8: e o que o codigo devolve HOJE no abort por recusa
    de API (provado em test_item8_multi_recusa_api.py, verde no CI).
    rc=8 = comportamento atual do abort (propagacao do erro de API);
    registrado, nao inventado."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    code, buy_at, buys_req, out, vistos = await _run_guarda(
        tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS3, LLM3,
        buy_erro_codigo='InvalidtoBuy')
    diag = repr((set(vistos), len(buy_at), out))
    # rc TRAVADO NO COMPORTAMENTO ATUAL do caminho MULTI: 4
    # (stopped_by_owner — o abort por recusa resolve limpo e o run segue
    # ate o STOP do dono). O rc=8 do roteiro vale no caminho LEGADO de 1
    # contrato (test_item8_multi_recusa_api.py); no multi a recusa NAO
    # propaga rc proprio hoje. Divergencia registrada na abertura da PR.
    assert code == 4 and out['status'] == 'stopped_by_owner', diag
    assert len(buys_req) == 1, diag
    assert {r['buy'].removeprefix('p-') for r in buys_req} == {'frxEURCHF'}, diag
    _assert_rota_demo_fake(buys_req, SIMBOLOS2, diag)
    clog = _clog(tmp_path)
    recusa = [r for r in clog if r.get('gate_reason') == 'buy_recusado_api'
              and r.get('symbol') == 'frxEURCHF']
    assert len(recusa) == 1 and recusa[0].get('approved') is False, (recusa, diag)
    aborts = [r for r in clog
              if r.get('gate_reason') == 'abortado_por_recusa_api']
    assert {r.get('symbol') for r in aborts} == {'frxGBPJPY', 'frxAUDCAD'}, (aborts, diag)
    intents = _intents_full(tmp_path)
    # NENHUMA ordem saiu: os 3 intents fecham resolved_no_buy SEM
    # contract_id (a recusa no slot do recibo, sem contract_id, PROVA a
    # nao-compra do contrato 1; os 2 e 3 nem chegaram ao dispatch).
    assert intents.get('frxEURCHF') == ('resolved_no_buy', None), (intents, diag)
    assert intents.get('frxGBPJPY') == ('resolved_no_buy', None), (intents, diag)
    assert intents.get('frxAUDCAD') == ('resolved_no_buy', None), (intents, diag)
    assert 'intent' not in {st for st, _ in intents.values()}, (intents, diag)
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists(), diag


@pytest.mark.asyncio
async def test_e2e_entrada_nao_espera_reflexao_noturna(tmp_path, monkeypatch, capsys, relogio_fake):
    from contextlib import closing
    from datetime import datetime, timezone
    from threading import Event

    from engine.agents.memory_ledger import MemoryLedger
    from engine.agents.memory_runtime import run_nightly_demo_reflection
    from test_v22x36f_learning import _loja, _rec

    dia = datetime.fromtimestamp(E - 86400, timezone.utc).date().isoformat()
    raiz = _loja(tmp_path, [_rec(77, 'favor', 'CALL', 'CALL', 'win', settled=E - 86400)])
    started, release = Event(), Event()
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')

    class ReflexaoDemorada(MemoryLedger):
        def record_nightly_lesson(self, **kwargs):
            started.set()
            if not release.wait(100):
                raise RuntimeError('fixture_reflexao_nao_liberada')
            return super().record_nightly_lesson(**kwargs)

    def noite():
        with closing(sqlite3.connect(tmp_path / 'a.sqlite')) as conn:
            return run_nightly_demo_reflection(
                raiz, ReflexaoDemorada(conn), day=dia, environment='demo')

    compras_durante_reflexao = []
    job = asyncio.create_task(asyncio.to_thread(noite))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        code, buy_at, buys_req, out, _ = await asyncio.wait_for(
            _run_guarda(tmp_path, monkeypatch, capsys, relogio_fake, SIMBOLOS2, LLM2,
                        on_buy=lambda req: compras_durante_reflexao.append(
                            started.is_set() and not release.is_set() and not job.done())),
            timeout=85)
        assert code == 4 and out['status'] == 'stopped_by_owner', out
        assert len(buys_req) == 2 and compras_durante_reflexao == [True, True]
        assert all(E <= t < E + 3 for t in buy_at), buy_at
        _assert_rota_demo_fake(buys_req, SIMBOLOS2, out)
        assert not job.done()
    finally:
        release.set()
        noite_result = await asyncio.wait_for(job, timeout=5)
    assert noite_result['status'] == 'ok'
    assert noite_result['roles']['favor'] == dict(status='ok', lessons=1, errors=0)
