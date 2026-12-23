# v22x37b (decisão registrada + 10:56): timer duro E-8 do pipeline da borda.
# Prova os 4 comportamentos do desenho: (1) pipeline lento e CANCELADO
# no E-8 e o FALLBACK_FORCADO despacha na sequencia; (2) compra em voo
# (_comprando) NUNCA e cancelada pelo timer; (3) fila esgotada antes
# do E-8 despacha o fallback sem esperar o teto; (4) o fallback
# respeita o Tokei (block_new_entries - decisão registrada: gate
# incondicional, FALLBACK_FORCADO nunca fura).
#
# Premissa de cenario (descoberta ao integrar): o par do fallback
# fora dos pre-coletados segue com contexto neutro (events=[],
# v22x37a) e o bind da reserva FECHA em tokei_blocked
# (calendar_unknown, fail-closed). Por isso os cenarios usam
# --par-validado-dry frxEURUSD: o candidato do fallback e sempre
# pre-coletado com o calendario do fixture.
import asyncio
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.data.deriv_demo_readonly import PAIRS

UNIV25 = sorted(FOREX_UNIVERSE_20261112)

_DRY = Path(__file__).with_name('test_aceite1_live_dry_run.py')
_spec = importlib.util.spec_from_file_location('aceite1_dry_harness_v37b',
                                               _DRY)
dry = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dry)

_FIX = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec_f = importlib.util.spec_from_file_location('aceite1_fixes_harness_v37b',
                                                 _FIX)
fix = importlib.util.module_from_spec(_spec_f)
_spec_f.loader.exec_module(fix)

E = 1000800  # borda alvo na grade de 15 min (clock base 1000770)


class _FeedCandle(fix._BatchFeed):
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


def _session_factory_fx(ws_holder):
    # Espelho do dry._session_factory_with, mas com o universo forex 25
    # (forex_extra) - sem ele a sessao so conhece PAIRS e a proposal de
    # leitura do boot (validar_stake) morre em PROPOSAL_SCOPE no 1o par
    # nao-PAIRS, falhando a sessao em definitivo (mesmo modo de falha
    # do dry 22:45, comentado em deriv_demo_readonly.py).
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
        return dry.DemoReadOnlySession(
            token_provider=token, account_pin='DOT_TEST',
            http_factory=dry.FakeHttp, socket_factory=socket_factory,
            forex_extra=FOREX_UNIVERSE_20261112 - PAIRS)
    return factory


def _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=None,
            travar=True, forcar_entradas=True, **extra):
    # Este harness prova a MECANICA do fallback forcado: semeia o
    # opt-out explicito da engrenagem (demo96_sem_entradas_forcadas
    # False), mecanica legada da entrada forcada (padrao de
    # fabrica desligado, frente 5). forcar_entradas=False nao semeia:
    # quem quer a chave ligada semeia True antes (test_sem_quorum).
    if forcar_entradas:
        _work = tmp_path / 'work'
        _work.mkdir(parents=True, exist_ok=True)
        _cfg = _work / 'config-local.json'
        if not _cfg.exists():
            _cfg.write_text(json.dumps(
                {'demo96_sem_entradas_forcadas': False}),
                encoding='utf-8')
    kw = fix._integration_kwargs(tmp_path, monkeypatch, ws_holder, clock,
                                 False)
    kw['session_factory'] = _session_factory_fx(ws_holder)
    kw['feeds_factory'] = lambda: {s: _FeedCandle() for s in UNIV25}
    kw['argv'] = kw['argv'] + ['--universo-forex-25', '--perfil-demo-96',
                               '--par-validado-dry', 'frxEURUSD']
    if estado is None:
        estado = {'compras': 0}

    async def fake_sleep_travado(d):
        # Como a do harness (d==1 nao avanca), mas TRAVA o clock em
        # E-8,5 ATE a primeira compra: a janela da borda nao fecha
        # enquanto o cenario se desenrola e o teto do driver fica
        # deterministico. Sem a liberacao, o pacing pos-ciclo gira
        # para sempre com o clock preso (o run nunca sai).
        if d != 1:
            if travar and not estado['compras']:
                clock['t'] = min(clock['t'] + max(d, 0.001), E - 8.5)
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
    kw.update(extra)
    return kw


def _le_ciclo_log(tmp_path):
    arq = tmp_path / 'work' / 'cycle-log.jsonl'
    return [json.loads(l) for l in arq.read_text().splitlines() if l.strip()]


async def _responder_buy_lento(ws_holder, stop_flag, clock, atraso=2.0,
                               estado=None):
    # _responder do harness com a resposta do BUY atrasada (segura a
    # compra em voo alem do teto E-8 do driver). estado['compras']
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
async def test_timer_e8_cancela_pipeline_lento_e_fallback_despacha(
        tmp_path, monkeypatch, capsys):
    # Clock em E-60: as fases de voto CABEM no orcamento (v22x36h:
    # restante 55s >= 25s de especialistas - mais perto do E-8 o gate
    # de orcamento pula as fases e o cenario nao existe). O PRIMEIRO
    # voto lento avanca o clock para E-7,5 (alem do E-8): na fatia de
    # 1s REAL seguinte o driver ve _teto_pipe == 0 e CANCELA a task
    # no meio do voto. i249 (issue #249, excecao aprovada): com restam
    # < orcamento minimo de coleta o fallback NAO recoleta nesta borda
    # (fallback_sem_orcamento|timer_e8, sem despacho); a borda seguinte
    # despacha o EURUSD pelo caminho normal (quorum forcado).
    ws_holder = {}
    clock = {'t': E - 60}
    stop_flag = {'stop': False}
    chamadas_llm = []
    base_role = dry._make_role_inputs(clock)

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
                # fake cruza o E-8 DURANTE o voto (em producao e o
                # clock real que cruza; o efeito no driver e o mesmo).
                estado['avancou'] = True
                clock['t'] = E - 7.5
            await asyncio.sleep(2.0)
            raise RuntimeError('llm lento (devia ter sido cancelado)')

    # SEM trava no clock: o dispatch exige utc em [E, E+5] (janela de
    # entrada); a espera-janela do fallback leva o clock de E-7,5 a E
    # e o despacho cai na janela.
    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, llm_factory=lambda args: LlmLento())
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        _responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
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
    linhas = _le_ciclo_log(tmp_path)
    # i249 (issue #249, excecao aprovada): fallback sem orcamento de
    # coleta NAO recoleta e NAO despacha nesta borda.
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    fb = [l for l in linhas
          if l.get('gate_reason') == 'fallback_sem_orcamento']
    assert fb, linhas
    # A PROVA do timer: o driver marcou o gatilho timer_e8 (teto E-8
    # com pipeline pendente -> cancel) na borda 1. O no_quorum da
    # rodada cortada PODE aparecer (o engine converte o cancel em
    # abstencao, v22u: erro/timeout de agente vira abstencao, nunca
    # trava a decisao) - quem distingue o corte e o gatilho, nao a
    # ausencia do no_quorum.
    assert fb[0]['fallback_gatilho'] == 'timer_e8'
    # Borda 2: compra pelo caminho normal (quorum forcado); analise
    # continua nas bordas seguintes empilhando na mesma direcao.
    assert any(l.get('gate_reason') == 'dispatch_validated'
               for l in linhas), linhas


@pytest.mark.asyncio
async def test_timer_e8_nao_cancela_compra_em_voo(
        tmp_path, monkeypatch, capsys):
    # Clock em E-45: as fases de voto CABEM no orcamento (restante
    # 40s >= 25s) e o fluxo normal despacha em E. O BUY fica em voo
    # 2s reais com o clock JA alem do E-8: na fatia de 1s seguinte o
    # driver ve _teto_pipe == 0 MAS _comprando=True protege o frame -
    # o timer NAO cancela e a compra conclui (settled).
    ws_holder = {}
    clock = {'t': E - 45}
    stop_flag = {'stop': False}
    base_role = dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}
    # SEM trava: o BUY so sai com utc em [E, E+5]; a espera-janela do
    # pipeline leva o clock a E e o frame sai com a compra protegida
    # pelo _comprando (2s de voo alem do E-8, RECEIPT_TIMEOUT folgado).
    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    monkeypatch.setattr(runner, 'RECEIPT_TIMEOUT_S', 10.0)
    responder = asyncio.ensure_future(
        _responder_buy_lento(ws_holder, stop_flag, clock, atraso=2.0,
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
    clog = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    # Sem fallback ANTES do dispatch normal: nas bordas SEGUINTES o
    # contrato segue aberto (settle paralelo v22x36zj) e o fallback
    # das bordas ocupadas e o desenho (par_ocupado bloqueia tudo).
    linhas = clog.splitlines()
    _i_disp = next(i for i, l in enumerate(linhas)
                   if 'dispatch_validated' in l)
    assert not any('FALLBACK_FORCADO' in l for l in linhas[:_i_disp])


@pytest.mark.asyncio
async def test_fila_esgotada_fallback_imediato_sem_esperar_e8(
        tmp_path, monkeypatch, capsys):
    # Fila de EURUSD sem ranking, LLM indisponivel e candle de alta.
    # A decisao pode ser preparada antes da borda, o BUY nao.
    # Ciclo 40s (gate = budget 14): em E-30 os especialistas cabem
    # ate E-5 e os numericos formam quorum sem LLM (dispatch
    # normal); o cenario sem voto comeca em E-18 (restante 13 < 14).
    from websockets.frames import Opcode
    from websockets.protocol import OPEN
    from websockets.server import ServerProtocol

    ws_holder = {}
    clock = {'t': E - 18}
    stop_flag = {'stop': False}
    chamadas = []
    base_role = dry._make_role_inputs(clock)

    class LlmFalho:
        async def complete(self, system, user, model):
            raise RuntimeError('llm down')

    async def role(symbol, **kw_):
        chamadas.append(symbol)
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}
    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, llm_factory=lambda args: LlmFalho())
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    buys = []
    wire_socket = dry._wire_socket

    def socket_com_relogio():
        ws = wire_socket()
        wire = ws.transport
        write = wire.write
        parser = ServerProtocol(state=OPEN)

        def write_com_relogio(data):
            envio = clock['t']
            parser.receive_data(data)
            for ev in parser.events_received():
                if getattr(ev, 'opcode', None) == Opcode.TEXT:
                    req = json.loads(ev.data)
                    if 'buy' in req:
                        buys.append((envio, req))
            return write(data)

        wire.write = write_com_relogio
        return ws

    monkeypatch.setattr(dry, '_wire_socket', socket_com_relogio)
    lados = []
    orig_lado = runner._lado_ultimo_candle_fechado

    def espia_lado(snapshot):
        ultimo = snapshot['candle_batch'].closed[-1]
        lados.append((ultimo.open, ultimo.close))
        return orig_lado(snapshot)

    monkeypatch.setattr(runner, '_lado_ultimo_candle_fechado', espia_lado)
    responder = asyncio.ensure_future(
        _responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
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
    # Fila varrida de verdade (1 par validado, coletado na pre-fase).
    assert chamadas and all(s == 'frxEURUSD' for s in chamadas)
    linhas = _le_ciclo_log(tmp_path)
    assert (1.0, 1.1) in lados
    assert buys, linhas
    janelas = [int((envio - E) // 900) for envio, _ in buys]
    assert janelas.count(0) == 1 and len(janelas) == len(set(janelas)), buys
    for (envio, requisicao), janela in zip(buys, janelas):
        borda = E + janela * 900
        assert janela >= 0 and borda <= envio <= borda + 5, buys
        assert requisicao['price'] == 1, requisicao

    decisoes = [l for l in linhas if l.get('approved') and l.get('signal')
                and l.get('desempate') == 'sem_voto']
    assert len(decisoes) == 1, linhas
    decisao = decisoes[0]
    assert decisao['symbol'] == 'frxEURUSD' and decisao['direction'] == 'CALL'
    assert decisao['quorum'] == 0 and decisao['quorum_forcado'] == 'sim'
    assert any(l.get('gate_reason') == 'FALLBACK_FORCADO' and l.get('approved')
               and l.get('fallback_gatilho') == 'fila_esgotada'
               and l.get('symbol') == decisao['symbol']
               and l.get('ts_epoch') == decisao['signal']['epoch']
               and l.get('candle_ancora_utc') == decisao['candle_ancora_utc']
               and l.get('cycle_id', '').endswith(f':{E}') for l in linhas)
    registros = [l for l in linhas if l.get('gate_reason') == 'no_quorum_sem_voto'
                 and l.get('symbol') == 'frxEURUSD' and l.get('votes')]
    assert registros, linhas
    votos = registros[0]['votes']
    assert set(votos) == {
        'analyst_context_score', 'analyst_news', 'analyst_technical',
        'analyst_volatility', 'contra', 'entry_timer', 'favor',
        'multiround_debate', 'risk_debate', 'synthesis', 'timemachine',
    }, votos
    assert all(v['status'] == 'unavailable' and v['action'] is None
               for v in votos.values()), votos
    with closing(sqlite3.connect((tmp_path / 'a.sqlite').as_uri() + '?mode=ro',
                                 uri=True)) as conn:
        rows = conn.execute(
            'SELECT reasons, stake, conta FROM decisions WHERE signal_id=?',
            (decisao['signal']['id'],)).fetchall()
    assert len(rows) == 1
    reasons, stake, conta = rows[0]
    assert {'quorum=nao', 'desempate=sem_voto'} <= set(json.loads(reasons))
    assert stake == 1 and conta == 'DEMO'


@pytest.mark.asyncio
async def test_fallback_respeita_tokei(tmp_path, monkeypatch, capsys):
    # decisão registrada: FALLBACK_FORCADO NUNCA fura o block_new_entries -
    # evento High na janela bloqueia o par E o par do fallback (que
    # chega pre-coletado com o MESMO evento: bloqueio por causa real,
    # nao pelo contexto neutro).
    ws_holder = {}
    clock = {'t': E - 30}
    stop_flag = {'stop': False}
    evento = fix._ff_event(epoch=int(clock['t']))

    async def role_tokei(symbol, **kw):
        kw.pop('extra_symbols', None)
        return dict(events=[evento], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock,
                 monotonic=fake_monotonic)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role_tokei)
    responder = asyncio.ensure_future(
        dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    # O stdout mistura eventos (LLM_UNAVAILABLE_STARTUP etc.) com o
    # JSON final: vale a ULTIMA linha.
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 8 and out['status'] == 'no_signal_documented', out
    assert out.get('orders_sent', 0) == 0
    linhas = _le_ciclo_log(tmp_path)
    # Regra nova (decisão registrada): o fallback sem voto nao existe mais; o
    # Tokei segue bloqueando o par da fila.
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas)
    assert any(l.get('gate_reason') == 'tokei_blocked' for l in linhas)
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   for l in linhas)


async def _run_cenario_saida(tmp_path, monkeypatch, capsys, cenario, *,
                              par_validado=None, forcar_entradas=True):
    ws_holder = {}
    # Ciclo 40s: no_quorum sem voto precisa restante < budget dos
    # especialistas (14, E-18); em E-30 eles cabem e os numericos
    # formam quorum mesmo com LLM fora.
    clock = {'t': E - 8.5 if cenario == 'orcamento'
             else E - 18 if cenario == 'no_quorum' else E - 30}
    stop_flag = {'stop': False}
    base_role = dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    class LlmFalho:
        async def complete(self, system, user, model):
            if system == 'ping':
                return '{}'
            raise RuntimeError('llm down')

    estado = {'compras': 0}
    rapido = cenario in ('orcamento', 'candle_rolled')
    # Monotonic fake: sem fallback com compra o run so sai no deadline
    # (mesmo padrao do test_fallback_respeita_tokei).
    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, monotonic=fake_monotonic,
                 forcar_entradas=forcar_entradas,
                 llm_factory=(lambda args: dry.FakeLlm()) if rapido
                 else (lambda args: LlmFalho()))
    if par_validado is not None:
        kw['argv'][kw['argv'].index('--par-validado-dry') + 1] = par_validado
        sleep = kw['sleep']

        async def uma_borda(d):
            await sleep(d)
            if clock['t'] >= E + 15:
                (tmp_path / 'work' / 'STOP').write_text('', encoding='utf-8')

        kw['sleep'] = uma_borda
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    if cenario == 'candle_rolled':
        # O gate pos-coleta (v21) vendo o candle virado: a DETECCAO
        # em si e coberta pelos testes v21; aqui se prova o DESTINO
        # da saida sem dispatch (regra decisão registrada).
        # Rola UMA vez: o 1o pipeline expira no gate; o pipeline do
        # FALLBACK (2a chamada em diante) segue normal e despacha.
        def rola_uma(a, b):
            estado['roladas'] = estado.get('roladas', 0) + 1
            return estado['roladas'] == 1
        monkeypatch.setattr(runner, '_cycle_candle_rolled', rola_uma)
    if cenario == 'excecao':
        def explode(*args, **kwargs):
            raise RuntimeError('decisao explodiu')
        monkeypatch.setattr(runner, '_lado_demo96_sem_voto', explode)
    responder = asyncio.ensure_future(
        _responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                             estado=estado))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return code, out, _le_ciclo_log(tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize('cenario', ['orcamento', 'no_quorum',
                                     'candle_rolled', 'excecao'])
async def test_saida_sem_dispatch_cai_no_fallback(
        tmp_path, monkeypatch, capsys, cenario):
    # v22x37b (decisão registrada): QUALQUER saida do pipeline sem dispatch
    # cai no FALLBACK_FORCADO - nao so o timeout E-8:
    # - orcamento: clock E-8,5 - as fases de voto NAO cabem no
    #   restante ate E-5 (orcamento de fase v22x36h) e os votos
    #   nascem 'missing' (quorum 0).
    # - no_quorum: LLM fora - votos em erro, quorum zero.
    # - candle_rolled: o gate pos-coleta (v21) ve o candle virado.
    # - excecao: a decisao pos-no_quorum explode - a excecao
    #   atravessa o pipeline e o DRIVER a converte em fallback
    #   (log pipeline_excecao, so a CLASSE), NUNCA derruba o run.
    # Em todos: o fallback despacha (settled, 1 ordem) via
    # fila_esgotada (NAO timer_e8), respeitando Tokei e gates.
    code, out, linhas = await _run_cenario_saida(
        tmp_path, monkeypatch, capsys, cenario)
    # A tentativa sem voto comprovada pode despachar pelo fallback
    # DEMO; excecao antes de formar candidato ainda nao compra.
    if cenario == 'excecao':
        assert out.get('orders_sent', 0) == 0, (cenario, out)
        sv = [l for l in linhas
              if l.get('gate_reason') == 'fallback_sem_voto']
        assert sv and sv[0]['fallback_gatilho'] == 'fila_esgotada', (
            cenario, sv)
    else:
        assert code == 0 and out['status'] == 'settled', (cenario, out)
        assert out['orders_sent'] == 1, (cenario, out)
    forcadas = [l for l in linhas if l.get('gate_reason') == 'FALLBACK_FORCADO'
                and l.get('approved')]
    if cenario in ('orcamento', 'no_quorum'):
        assert len(forcadas) == 1 and forcadas[0]['desempate'] == 'sem_voto', cenario
        assert forcadas[0]['quorum_forcado'] == 'sim'
    else:
        assert not forcadas, cenario
    assert not [l for l in linhas
                if l.get('gate_reason') == 'dispatch_validated'
                and l.get('symbol') != 'frxEURUSD'], cenario
    if cenario == 'orcamento':
        nq = [l for l in linhas if l.get('gate_reason') == 'no_quorum']
        assert nq and nq[0].get('quorum') == 0, (cenario, nq[:1])
    if cenario == 'candle_rolled':
        assert any(l.get('gate_reason') == 'cycle_candle_rolled'
                   for l in linhas), cenario
    if cenario == 'excecao':
        assert any(l.get('gate_reason') == 'pipeline_excecao'
                   and l.get('gate_erro') == 'RuntimeError'
                   for l in linhas), cenario
