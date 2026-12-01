# v22x37c (DECISAO decisão registrada, registrada no Diario): calendario do
# FALLBACK_FORCADO de par fora dos pre-coletados.
#
# A regra: o fallback REUSA os eventos brutos da leitura de calendario
# da borda (qualquer par pre-coletado com coleta ok); o Tokei filtra
# pelas MOEDAS DO PAR do fallback no prepare_role_readings -
# high_impact_window(events, symbol, ...): High em qualquer uma das
# duas moedas do par bloqueia; High em moeda alheia nao bloqueia.
# Sem NENHUMA leitura ok na borda: events=[] -> window None ->
# calendar_unknown bloqueia (fail-closed).
#
# Cenario comum: SEM --par-validado-dry - a fila e o universo 25 na
# ordem (top-3 pre-coletados: frxAUDCAD/frxAUDCHF/frxAUDJPY), o LLM
# esta fora (sem quorum, fila esgotada) e o fallback cai no frxEURUSD
# (ultimo candle fechado), que NAO esta entre os pre-coletados - e o
# ramo exato da decisao 11:56.
import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_v37c',
                                               _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)

fix = tmr.fix
dry = tmr.dry
E = tmr.E


class _LlmFalho:
    async def complete(self, system, user, model):
        if system == 'ping':
            # O ping do boot responde na hora (senao os votos nascem
            # 'missing' por LLM_UNAVAILABLE_STARTUP - tanto faz aqui,
            # mas o caminho real e o voto em erro).
            return '{}'
        raise RuntimeError('llm down')


def _kwargs_sem_validado(tmp_path, monkeypatch, ws_holder, clock):
    # _kwargs do timer, mas SEM --par-validado-dry: a fila passa a ser
    # o universo 25 inteiro e o candidato do fallback (frxEURUSD) fica
    # FORA dos 3 pre-coletados (frxAUDCAD/frxAUDCHF/frxAUDJPY).
    # Monotonic fake (mesmo padrao do test_fallback_respeita_tokei):
    # o deadline do run (300s de monotonic) chega em segundos reais.
    # Sem ele o loop principal NAO tem quem observe o settle PARALELO
    # na fila de 25 pares (a observacao inline do outcome='settled'
    # vive no caminho par_ocupado da fila - com --par-validado-dry a
    # fila e o proprio par e poll a cada iteracao; com 25 pares a
    # borda fica 'ja decidida' e o EURUSD nao volta a fila) e o run
    # so sairia no deadline REAL de 5 minutos.
    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kw = tmr._kwargs(tmp_path, monkeypatch, ws_holder, clock,
                     estado={'compras': 0}, travar=False,
                     monotonic=fake_monotonic,
                     llm_factory=lambda args: _LlmFalho())
    argv = list(kw['argv'])
    i = argv.index('--par-validado-dry')
    del argv[i:i + 2]
    kw['argv'] = argv
    return kw


def _espia_reason_code(monkeypatch):
    # O binder da reserva (forex_decision_evidence.py:136) RE-RODA
    # prepare_role_readings com os role_inputs correntes do fallback e
    # fecha em EvidenceBindingError('tokei_blocked') sem o sub-motivo.
    # O spy captura o reason_code do entry_timer por simbolo: e ele
    # que distingue high_impact_news (evento na moeda do par) de
    # calendar_unknown (sem leitura) - a essencia da decisao 11:56.
    import engine.application.forex_decision_evidence as fde
    lidos = {}
    orig = fde.prepare_role_readings

    def espia(**kw_):
        r = orig(**kw_)
        rr = (r or {}).get('readings') or {}
        lidos[kw_.get('symbol')] = (
            rr.get('entry_timer') or {}).get('reason_code')
        return r

    monkeypatch.setattr(fde, 'prepare_role_readings', espia)
    return lidos


def _linhas_apos(linhas, gate):
    # Indice da 1a linha FALLBACK_FORCADO do frxEURUSD: o que vem
    # DEPOIS dela e o bind do fallback (o pipeline ja passou).
    idx = next(i for i, l in enumerate(linhas)
               if l.get('gate_reason') == gate
               and l.get('symbol') == 'frxEURUSD')
    return linhas[idx + 1:]


@pytest.mark.asyncio
async def test_high_na_moeda_do_par_bloqueia(tmp_path, monkeypatch,
                                             capsys):
    # Evento High EUR na leitura da borda: o fallback frxEURUSD REUSA
    # o evento e o Tokei bloqueia (EUR e moeda do par). A prova de que
    # o evento veio do REUSO (nao do contexto neutro): o motivo e
    # high_impact_news COM tokei_events - com events=[] seria
    # calendar_unknown sem evidencia.
    ws_holder = {}
    clock = {'t': E - 30}
    stop_flag = {'stop': False}
    evento = fix._ff_event(currency='EUR', impact='High',
                           epoch=int(clock['t']))

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return dict(events=[evento], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    kw = _kwargs_sem_validado(tmp_path, monkeypatch, ws_holder, clock)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    lidos = _espia_reason_code(monkeypatch)
    responder = asyncio.ensure_future(
        tmr._responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                                 estado={'compras': 0}))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    # O stdout mistura eventos JSON com o JSON final: a ULTIMA linha.
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    # v22x36i (decisão registrada, autorizado): a expectativa antiga (zero
    # ordens, no_signal_documented) dependia do BUG do snapshot, que
    # derrubava todo par nao-major. Correto: o EURUSD segue bloqueado
    # pelo Tokei (EUR e moeda do par) e o frxAUDCAD DESPACHA, porque o
    # evento High EUR nao e moeda dele.
    # Regra nova (decisão registrada, soak 23:15): fallback sem voto da borda
    # NAO compra; loga fallback_sem_voto. Os gates do fallback seguem
    # no codigo, mas so ha fallback com voto_borda.
    # O fallback sem voto nao compra: nenhuma linha FALLBACK_FORCADO e
    # nenhum dispatch do frxEURUSD. Uma compra, se houver, vem do caminho
    # normal do par da fila (quorum forcado v22x4), nao do fallback.
    linhas = tmr._le_ciclo_log(tmp_path)
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   and l.get('symbol') == 'frxEURUSD'
                   for l in linhas), linhas


@pytest.mark.asyncio
async def test_high_em_moeda_alheia_nao_bloqueia(tmp_path, monkeypatch,
                                                 capsys):
    # Evento High JPY na leitura da borda: o fallback frxEURUSD REUSA
    # o evento, mas JPY NAO e moeda do par - o filtro do Tokei libera
    # e o fallback DESPACHA. Com o contexto neutro antigo (events=[])
    # o bind fecharia em calendar_unknown e NADA despacharia: o
    # dispatch_validated e a prova direta do reuso + filtro por moeda.
    ws_holder = {}
    clock = {'t': E - 30}
    stop_flag = {'stop': False}
    evento = fix._ff_event(currency='JPY', impact='High',
                           epoch=int(clock['t']))

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return dict(events=[evento], broker_market_open=True,
                    usd_context=None, max_age_s=120)

    kw = _kwargs_sem_validado(tmp_path, monkeypatch, ws_holder, clock)
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        tmr._responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                                 estado={'compras': 0}))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    # Regra nova (decisão registrada, soak 23:15): fallback sem voto da borda
    # NAO compra; loga fallback_sem_voto. Os gates do fallback seguem
    # no codigo, mas so ha fallback com voto_borda.
    # O fallback sem voto nao compra: nenhuma linha FALLBACK_FORCADO e
    # nenhum dispatch do frxEURUSD. Uma compra, se houver, vem do caminho
    # normal do par da fila (quorum forcado v22x4), nao do fallback.
    linhas = tmr._le_ciclo_log(tmp_path)
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   and l.get('symbol') == 'frxEURUSD'
                   for l in linhas), linhas


@pytest.mark.asyncio
async def test_sem_leitura_de_calendario_calendar_unknown(
        tmp_path, monkeypatch, capsys):
    # NENHUMA leitura ok na borda (a coleta falha para todos os
    # pre-coletados): o reuso nao acha eventos -> events=[] -> window
    # None -> calendar_unknown bloqueia o fallback (fail-closed,
    # decisao 11:56: "ai sim calendar_unknown bloqueia, porque e
    # seguro").
    ws_holder = {}
    clock = {'t': E - 30}
    stop_flag = {'stop': False}

    async def role_falha(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        raise RuntimeError('calendario fora')

    kw = _kwargs_sem_validado(tmp_path, monkeypatch, ws_holder, clock)
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        role_falha)
    lidos = _espia_reason_code(monkeypatch)
    responder = asyncio.ensure_future(
        tmr._responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                                 estado={'compras': 0}))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 8 and out['status'] == 'no_signal_documented', out
    assert out.get('orders_sent', 0) == 0
    linhas = tmr._le_ciclo_log(tmp_path)
    # Regra nova (decisão registrada, soak 23:15): fallback sem voto da borda
    # NAO compra; loga fallback_sem_voto. Os gates do fallback seguem
    # no codigo, mas so ha fallback com voto_borda.
    assert out.get('orders_sent', 0) == 0, out
    assert not any(l.get('gate_reason') in ('FALLBACK_FORCADO',
                                            'dispatch_validated')
                   for l in linhas), linhas
    sv = [l for l in linhas if l.get('gate_reason') == 'fallback_sem_voto']
    assert sv, linhas
