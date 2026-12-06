"""v22x36g (decisão registrada/18:52; Driver 18:50/18:51/18:52):

Silencio = bug. Incidente registrado: a borda girava
window_open/collect_start a cada ~2s SEM nenhuma linha de motivo -
a sonda session.proposal recebia ContractBuyValidationError da Deriv
(janela diaria sem contrato de 15m, 21:50-23:00 GMT nos 3 pares),
o ramo DemoReadOnlyError + reconcilia 'ok' voltava MUDO para o
proximo simbolo e o ciclo nunca decidia.

Fix coberto aqui:
1. erro de proposal vira motivo LOGADO (contrato_indisponivel_janela
   com a faixa parseada, SEM reconnect - rejeicao deterministica) e
   o proximo par do ciclo e testado; a janela fica cacheada no
   processo e bordas seguintes pulam o par SEM nova sonda;
2. o continue pos-reconcilia 'ok' (outros codigos) tambem loga;
3. --par-validado-dry com par fora do universo loga par_fora_universo
   e espera a proxima borda (nunca giro mudo);
4. _janela_da_mensagem extrai APENAS os horarios HH:MM:SS da mensagem
   do provedor (nunca texto livre).
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from websockets.server import ServerProtocol
from websockets.protocol import OPEN

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scripts.aceite_1_live_demo as runner
from engine.data.deriv_demo_readonly import (
    DemoReadOnlyError, _ErroApi, _diagnostico_de, _janela_da_mensagem)
from test_aceite1_live_dry_run import (
    FakeFeed, FakeLlm, _fake_contexts, _make_role_inputs, _session_factory_with)


# ---------- unidade: cadeia de diagnostico da janela ----------


def test_janela_da_mensagem_extrai_so_horarios():
    msg = 'Trading is not available from 21:50:00 to 23:00:00.'
    assert _janela_da_mensagem(msg) == ('21:50:00', '23:00:00')


def test_janela_da_mensagem_sem_padrao_retorna_none():
    assert _janela_da_mensagem('Input validation failed: date_start') is None
    assert _janela_da_mensagem(None) is None
    assert _janela_da_mensagem(123) is None


def test_erroapi_carrega_janela_e_diagnostico_propaga():
    exc = _ErroApi('ContractBuyValidationError', ('21:50:00', '23:00:00'))
    diag = _diagnostico_de(exc)
    assert diag['codigo'] == 'ContractBuyValidationError'
    assert diag['janela_de'] == '21:50:00'
    assert diag['janela_ate'] == '23:00:00'
    err = DemoReadOnlyError(**diag)
    assert err.codigo == 'ContractBuyValidationError'
    assert err.janela_de == '21:50:00' and err.janela_ate == '23:00:00'


def test_erroapi_sem_janela_mantem_comportamento():
    exc = _ErroApi('RateLimit')
    assert exc.janela is None
    diag = _diagnostico_de(exc)
    assert 'janela_de' not in diag and 'janela_ate' not in diag
    err = DemoReadOnlyError(**diag)
    assert err.janela_de is None and err.janela_ate is None


def test_janela_contrato_ativa_dentro_fora_e_meia_noite():
    janela = ('21:50:00', '23:00:00')
    # 22:00:00 GMT = 79200s do dia
    assert runner._janela_contrato_ativa(janela, 86400 * 3 + 79200) is True
    # 20:00:00 GMT = 72000s: fora
    assert runner._janela_contrato_ativa(janela, 86400 * 3 + 72000) is False
    # janela que cruza meia-noite
    madrugada = ('23:30:00', '00:30:00')
    assert runner._janela_contrato_ativa(madrugada, 86400 * 3 + 900) is True
    assert runner._janela_contrato_ativa(madrugada, 86400 * 3 + 43200) is False
    # formato inesperado = fail-open (a sonda decide)
    assert runner._janela_contrato_ativa(None, 86400 * 3 + 79200) is False
    assert runner._janela_contrato_ativa(('aa', 'bb'), 86400 * 3 + 79200) is False


def test_ordem_borda_par_validado_fora_do_universo_retorna_vazio():
    args = type('A', (), dict(par_validado_dry='frxAUDUSD',
                              feed_fallback_par=False))()
    assert runner._ordem_borda_ciclo(args, sorted(runner.PAIRS), {},
                                     utc=lambda: 0, monotonic=lambda: 0) == []
    args_ok = type('A', (), dict(par_validado_dry='frxEURUSD',
                                 feed_fallback_par=False))()
    assert runner._ordem_borda_ciclo(args_ok, sorted(runner.PAIRS), {},
                                     utc=lambda: 0, monotonic=lambda: 0) == ['frxEURUSD']


# ---------- integracao offline: runner completo contra ws fake ----------


class _Wire(asyncio.Transport):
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


def _le_cycle_log(tmp_path):
    log = tmp_path / 'work' / 'cycle-log.jsonl'
    if not log.exists():
        return []
    return [json.loads(l) for l in log.read_text().splitlines() if l.strip()]


async def _responder_erro_proposta(ws_holder, stop_flag, clock, codigo,
                                   mensagem, contador, max_propostas=None,
                                   campo='date_start'):
    """Responde proposal com erro Deriv (codigo/mensagem), portfolio
    vazio e balance ok; contador['n'] conta as sondas recebidas; para
    o run apos max_propostas sondas (quando informado)."""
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
            if 'proposal' in req:
                contador['n'] += 1
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             error=dict(code=codigo, message=mensagem,
                                        details=dict(field=campo)))
            elif 'portfolio' in req:
                reply = dict(req_id=rid, msg_type='portfolio', echo_req=req,
                             portfolio=dict(contracts=[]))
            elif 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'profit_table' in req:
                reply = dict(req_id=rid, msg_type='profit_table',
                             echo_req=req,
                             profit_table=dict(count=0, transactions=[]))
            else:
                contador.setdefault('desconhecidas', []).append(sorted(req.keys()))
                reply = dict(req_id=rid, msg_type='unknown', echo_req=req,
                             error=dict(code='DebugUnknown'))
            sp = ServerProtocol(state=OPEN)
            sp.send_text(json.dumps(reply).encode())
            for chunk in sp.data_to_send():
                ws.data_received(chunk)
            if (max_propostas is not None
                    and contador['n'] >= max_propostas):
                stop_flag['stop'] = True
        await asyncio.sleep(0.005)


def _argv(tmp_path, extra):
    return (['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
             '--pin', 'DOT_TEST', '--llm-service', 'lsvc',
             '--llm-username', 'lusr',
             '--db-path', str(tmp_path / 'a.sqlite'),
             '--work-root', str(tmp_path / 'work'), '--max-minutes', '5']
            + extra)


async def _dirige(tmp_path, monkeypatch, codigo, mensagem, *,
                  gatilho_log, extra_argv=(), clock_ini=1000770.0,
                  max_propostas=None, campo='date_start'):
    monkeypatch.setattr(runner, '_feed_contexts', _fake_contexts)
    clock = {'t': clock_ini}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        _make_role_inputs(clock))
    # Isolamento: o gate de oferta diario (hotfix 5, 21:00-24:00 UTC)
    # e coberto por test_hotfix5_janela_oferta e test_janela_gate_entry_s.
    # O assunto aqui e a janela de CONTRATO (21:50-23:00), contida na
    # de oferta, entao este gate e desligado para exercitar so a dela.
    monkeypatch.setattr(runner, '_janela_oferta_bloqueada',
                        lambda epoch_s: False)
    contador = {'n': 0}

    async def fake_sleep(d):
        # T6 (mesmo fix do _run_opcao_b): d==1 e o poll de sentinela
        # (nunca avanca o relogio falso); com sleep(0) puro girava em
        # busy-loop. Espera um tiquinho REAL sem avancar o relogio.
        if d == 1:
            await asyncio.sleep(0.002)
            return
        clock['t'] += max(d, 0.001)
        # para o run assim que o motivo esperado aparecer no
        # cycle-log (so nos sleeps de ciclo; sleep(1) e o sentinel)
        if any(gatilho_log in json.dumps(l)
               for l in _le_cycle_log(tmp_path)):
            stop_flag['stop'] = True
        await asyncio.sleep(0)

    ws_holder = {}
    stop_flag = {'stop': False}
    responder = None
    original_run = runner.run

    async def run_with_responder(**kw):
        nonlocal responder
        responder = asyncio.ensure_future(_responder_erro_proposta(
            ws_holder, stop_flag, clock, codigo, mensagem, contador,
            max_propostas=max_propostas, campo=campo))
        try:
            return await original_run(**kw)
        finally:
            stop_flag['stop'] = True
            responder.cancel()

    async def fake_pump(feeds, sf):
        return None

    code = await run_with_responder(
        session_factory=_session_factory_with(ws_holder),
        llm_factory=lambda args: FakeLlm(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS},
        argv=_argv(tmp_path, list(extra_argv)))
    return code, contador


@pytest.mark.asyncio
async def test_proposal_janela_contrato_logada_sem_reconnect(tmp_path,
                                                             monkeypatch):
    # 22:05 GMT: DENTRO da janela 21:50-23:00 -> apos a 1a sonda o par
    # fica cacheado e NAO ha novas sondas; o motivo fica logado.
    clock_ini = 86400 * 11 + 79200 + 300  # 22:05:00 GMT exato
    code, contador = await _dirige(
        tmp_path, monkeypatch, 'ContractBuyValidationError',
        'Trading is not available from 21:50:00 to 23:00:00.',
        gatilho_log='janela_cacheada": true', clock_ini=clock_ini,
        extra_argv=['--feed-reconnect', 'on'])
    linhas = _le_cycle_log(tmp_path)
    gates = [l for l in linhas
             if l.get('gate_reason') == 'contrato_indisponivel_janela']
    assert gates, linhas
    primeira = gates[0]
    assert primeira['janela_de'] == '21:50:00'
    assert primeira['janela_ate'] == '23:00:00'
    assert primeira['janela_cacheada'] is False
    # bordas seguintes: cache ativa (sem nova sonda) e motivo logado
    assert any(l.get('janela_cacheada') is True for l in gates)
    # uma sonda por par e NENHUMA a mais (cache); apos cada janela o
    # reconnect des-envenena a sessao para o proximo par (logado).
    assert contador['n'] == len(runner.PAIRS)
    assert any(l.get('gate_reason') == 'probe_readonly_reconnect_ok'
               for l in linhas)


@pytest.mark.asyncio
async def test_proposal_readonly_reconnect_ok_agora_loga(tmp_path,
                                                         monkeypatch):
    # Codigo NAO-janela: ramo de reconnect preservado, mas o continue
    # pos-reconcilia 'ok' deixa de ser mudo.
    # o ramo de reconnect NAO dorme entre giros (reconnect instantaneo
    # no fake): o responder para o run apos a 2a sonda.
    code, contador = await _dirige(
        tmp_path, monkeypatch, 'RateLimit',
        'Rate limit reached', gatilho_log='probe_readonly_reconnect_ok',
        max_propostas=2, extra_argv=['--feed-reconnect', 'on'])
    linhas = _le_cycle_log(tmp_path)
    gates = [l for l in linhas
             if l.get('gate_reason') == 'probe_readonly_reconnect_ok']
    assert gates, linhas
    assert gates[0]['probe_codigo'] == 'RateLimit'
    assert gates[0]['symbol'] in runner.PAIRS


@pytest.mark.asyncio
async def test_par_validado_fora_do_universo_loga_e_espera(tmp_path,
                                                           monkeypatch):
    monkeypatch.setattr(runner, '_feed_contexts', _fake_contexts)
    clock = {'t': 1000770.0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        _make_role_inputs(clock))
    ws_holder = {}
    stop_flag = {'stop': False}

    async def fake_sleep(d):
        # T6 (mesmo fix do _run_opcao_b): d==1 e o poll de sentinela
        # (nunca avanca o relogio falso); com sleep(0) puro girava em
        # busy-loop. Espera um tiquinho REAL sem avancar o relogio.
        if d == 1:
            await asyncio.sleep(0.002)
            return
        clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    async def fake_pump(feeds, sf):
        return None

    # universo encolhe no ciclo (par validado some): o argv sozinho
    # nao chega la (config fail-closed), entao o encolhimento e
    # simulado no ponto em que o run resolve o universo.
    monkeypatch.setattr(runner, '_runner_symbols',
                        lambda args: ['frxGBPUSD', 'frxUSDJPY'])
    contador = {'n': 0}
    responder = asyncio.ensure_future(_responder_erro_proposta(
        ws_holder, stop_flag, clock, 'RateLimit', 'Rate limit reached',
        contador))
    # o run foi DESENHADO para esperar o proximo ciclo sem sair do loop
    # (decisão registrada): o teste observa as bordas logadas por uma janela
    # real curta e cancela - saida propria seria bug.
    try:
        await asyncio.wait_for(runner.run(
            session_factory=_session_factory_with(ws_holder),
            llm_factory=lambda args: FakeLlm(),
            calendar_factory=lambda: None,
            sleep=fake_sleep, feed_pump=fake_pump,
            utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
            feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS},
            argv=_argv(tmp_path, ['--par-validado-dry', 'frxEURUSD'])),
            20)
    except asyncio.TimeoutError:
        pass
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    gates = [l for l in _le_cycle_log(tmp_path)
             if l.get('gate_reason') == 'par_fora_universo']
    # mais de uma borda logada = o loop ESPEROU o proximo ciclo
    assert len(gates) >= 2, gates
    assert gates[0]['par_validado_dry'] == 'frxEURUSD'
    assert gates[0]['universo'] == ['frxGBPUSD', 'frxUSDJPY']


def test_janela_da_mensagem_erro_duration():
    # registro: segundo formato da Deriv - field=duration,
    # "forex < 5 horas" indisponivel 21:00:00-23:59:59 UTC.
    msg = ('Trading on forex contracts with duration less than 5 hours '
           'is not available from 21:00:00 to 23:59:59')
    assert _janela_da_mensagem(msg) == ('21:00:00', '23:59:59')


def test_diagnostico_propaga_campo():
    err = DemoReadOnlyError(**_diagnostico_de(_ErroApi(
        'ContractBuyValidationError', ('21:00:00', '23:59:59'),
        campo='duration')))
    assert err.codigo == 'ContractBuyValidationError'
    assert err.campo == 'duration'
    assert err.janela_de == '21:00:00'
    assert err.janela_ate == '23:59:59'
    assert DemoReadOnlyError(campo='EVIL'); # sanitiza
    assert DemoReadOnlyError(campo='EVIL').campo is None


@pytest.mark.asyncio
async def test_proposal_janela_duration_logada_com_campo(tmp_path,
                                                         monkeypatch):
    # registro: erro field=duration (forex < 5h, 21:00-23:59:59
    # UTC) entra no MESMO gate, com o campo e a marca do mapa logados.
    clock_ini = 86400 * 11 + 81000 + 300  # 22:35:00 GMT (dentro)
    code, contador = await _dirige(
        tmp_path, monkeypatch, 'ContractBuyValidationError',
        'Trading on forex contracts with duration less than 5 hours '
        'is not available from 21:00:00 to 23:59:59',
        gatilho_log='janela_cacheada": true', clock_ini=clock_ini,
        extra_argv=['--feed-reconnect', 'on'], campo='duration')
    linhas = _le_cycle_log(tmp_path)
    gates = [l for l in linhas
             if l.get('gate_reason') == 'contrato_indisponivel_janela']
    assert gates, linhas
    primeira = gates[0]
    assert primeira['janela_de'] == '21:00:00'
    assert primeira['janela_ate'] == '23:59:59'
    assert primeira['janela_campo'] == 'duration'
    assert primeira['janela_mapeada'] == 'sim'
    assert any(l.get('janela_cacheada') is True for l in gates)
    assert contador['n'] == len(runner.PAIRS)
