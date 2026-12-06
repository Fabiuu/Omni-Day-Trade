# v22d (decisão registrada): o default do binder segue 60s (teste
# antigo BYTE-IDENTICO); o runner arma a janela de 5s via cycle_context em
# TODOS os perfis. Driver 21:52: R_100 saiu do universo operante
# (sintetico proibido na politica multi-par); o perfil r100 virou guarda
# da proibicao (test_runner_r100_recusado_antes_do_dispatch) e os 2
# cenarios de janela seguem no par vigente (perfil forex).
# Estes testes provam, pelo caminho REAL
# do runner (ciclo completo no harness de integracao):
#   1) o kernel e construido com cycle_id confiavel e evidence_args com
#      cycle_context completo — e o binder REAL, com os args do proprio
#      runner, aceita E+0.2s e bloqueia E+20s (regra B nao inerte);
#   2) um ciclo cujo relogio passa da borda NAO envia ordem nenhuma.
from decimal import Decimal
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application.forex_decision_evidence import (
    EvidenceBindingError, bind_dispatch_evidence)
import test_aceite1_fixes_driver as fixes


def _kwargs(tmp_path, monkeypatch, ws_holder, clock, perfil):
    if perfil == 'r100':
        return fixes._r100_kwargs(tmp_path, monkeypatch, ws_holder, clock)
    return fixes._integration_kwargs(tmp_path, monkeypatch, ws_holder,
                                     clock, False)


@pytest.mark.asyncio
@pytest.mark.parametrize('perfil', ['forex'])
async def test_runner_arma_janela_5s_no_dispatch(tmp_path, monkeypatch,
                                                 capsys, perfil):
    """O runner REAL passa cycle_context ao kernel/binder (logo 5s) no
    par vigente; o binder REAL com os args do runner aceita na borda
    (+0.2s) e recusa em E+20s."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    captura = {}
    fabrica_real = runner.create_demo_dispatch_kernel

    def espiao(**kw):
        # Instante real da criacao do kernel: os args de evidencia que o
        # runner acabou de montar para ESTE ciclo (conn ainda aberta).
        args = kw['evidence_provider']()
        captura['args'] = args
        captura['cycle_id'] = kw.get('cycle_id')
        cc = args['cycle_context']
        # Binder REAL com os args do runner: E+0.2s passa, E+20s bloqueia.
        na_borda = dict(args, now_ms=cc['planned_entry_ms'] + 200,
                       stake_usd=Decimal('1'))
        captura['bound'] = bind_dispatch_evidence(
            conn=kw['conn'], extra_symbols=kw.get('extra_symbols'), **na_borda)
        tarde = dict(args, now_ms=cc['planned_entry_ms'] + 20000,
                     stake_usd=Decimal('1'))
        try:
            bind_dispatch_evidence(conn=kw['conn'],
                                   extra_symbols=kw.get('extra_symbols'),
                                   **tarde)
            captura['tarde'] = 'ACEITO'
        except EvidenceBindingError as exc:
            captura['tarde'] = str(exc)
        return fabrica_real(**kw)

    monkeypatch.setattr(runner, 'create_demo_dispatch_kernel', espiao)
    kwargs = _kwargs(tmp_path, monkeypatch, ws_holder, clock, perfil)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    assert code == 0, capsys.readouterr().out
    # Kernel construido com cycle_id CONFIAVEL == cycle_id da evidencia.
    args = captura['args']
    cc = args['cycle_context']
    assert captura['cycle_id'] and captura['cycle_id'] == cc['cycle_id']
    assert cc['current_cycle_id'] == cc['cycle_id']
    assert cc['planned_entry_ms'] == args['entry_ms']
    assert type(cc['anchor_candle_close_epoch']) is int
    assert cc['anchor_candle_close_epoch'] > 0
    # Votos available do ciclo carregam o MESMO cycle_id.
    disponiveis = [r for r, v in args['records'].items()
                   if type(v) is dict and v.get('status') == 'available']
    assert disponiveis and all(cc['vote_cycle_ids'].get(r) == cc['cycle_id']
                               for r in disponiveis)
    # Binder REAL (avaliado no instante da criacao do kernel): borda passa,
    # E+20s bloqueia com final_timing_invalid.
    assert captura['bound'].entry_ms == cc['planned_entry_ms']
    assert captura['tarde'] == 'final_timing_invalid', captura['tarde']


@pytest.mark.asyncio
@pytest.mark.parametrize('perfil', ['forex'])
async def test_runner_nao_envia_ordem_depois_da_borda(tmp_path, monkeypatch,
                                                      capsys, perfil):
    """Dispatch REAL do kernel com o relogio em E+20s: o guard recusa
    (final_timing_invalid via cycle_context) e nenhuma ordem sai."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    entry_s = (int(clock['t'] // 60) + 1) * 60
    captura = {}
    fabrica_real = runner.create_demo_dispatch_kernel

    class KernelTardio:
        """Envelope: avanca o relogio para E+20s no instante do dispatch
        (simula atraso real entre reserva e escrita) e para o runner."""
        def __init__(self, kernel):
            self._kernel = kernel

        def __getattr__(self, nome):
            return getattr(self._kernel, nome)

        async def dispatch_once(self, *a, **kw):
            clock['t'] = entry_s + 20.0
            try:
                return await self._kernel.dispatch_once(*a, **kw)
            except Exception as exc:
                captura['recusa'] = str(exc)
                raise
            finally:
                stop_flag['stop'] = True

    def espiao(**kw):
        return KernelTardio(fabrica_real(**kw))

    monkeypatch.setattr(runner, 'create_demo_dispatch_kernel', espiao)
    kwargs = _kwargs(tmp_path, monkeypatch, ws_holder, clock, perfil)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert out.get('orders_sent', 0) == 0, out
    assert captura.get('recusa') == 'final_timing_invalid', captura
    linhas = [json.loads(l) for l in
              (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()
              if l.strip()]
    assert any(l.get('gate_reason') == 'dispatch_refused' for l in linhas), \
        linhas


@pytest.mark.asyncio
async def test_runner_r100_recusado_antes_do_dispatch(tmp_path, monkeypatch,
                                                      capsys):
    """Comportamento vigente (Driver 21:52): R_100 esta fora do universo
    operante (sintetico proibido na politica multi-par). O runner ainda
    aceita a flag --synthetic-r100 (fail-closed intacto), mas o candidato
    e recusado ANTES de qualquer reserva/dispatch: o kernel nunca e
    construido, nenhuma ordem sai e o run fecha documentado
    (rc 8, no_signal_documented)."""
    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}
    captura = {}
    fabrica_real = runner.create_demo_dispatch_kernel

    def espiao(**kw):
        captura['criado'] = True
        return fabrica_real(**kw)

    monkeypatch.setattr(runner, 'create_demo_dispatch_kernel', espiao)
    tarefa = asyncio.ensure_future(
        fixes.dry._responder(ws_holder, stop_flag, clock))
    # Fatia relogio (ordem 03:31:40): a recusa do R_100 e instantanea; o
    # run so fechava no deadline de --max-minutes (300s) lido do
    # monotonic REAL. Injeta monotonic rapido: mesmo desfecho documentado
    # (rc 8, no_signal_documented) em segundos.
    mono = {'t': 1_000_000.0}

    def fake_monotonic():
        mono['t'] += 25.0
        return mono['t']

    kw = fixes._r100_kwargs(tmp_path, monkeypatch, ws_holder, clock)
    kw['monotonic'] = fake_monotonic
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        tarefa.cancel()
    out = json.loads(capsys.readouterr().out)
    assert code == 8 and out['status'] == 'no_signal_documented', out
    assert out['orders_sent'] == 0, out
    # Kernel NUNCA construido = nenhuma tentativa de dispatch no ciclo.
    assert captura == {}, captura
