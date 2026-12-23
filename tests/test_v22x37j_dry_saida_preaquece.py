# v22x37j: (1) dry no perfil universo 25 termina SOZINHO com status
# dry_dispatch_validated (antes o laco externo seguia para a proxima
# borda e o ENCERRAR do Driver sobrescrevia o desfecho); (2) pre-carga
# de imports em thread; (3) vigia de lag com frames externos.
import asyncio
import json
import threading
import time

import pytest

import scripts.aceite_1_live_demo as runner
import test_v22x37b_timer_e8 as t
from test_v22x37b_timer_e8 import E, dry, _kwargs, _le_ciclo_log


@pytest.mark.asyncio
async def test_dry_universo25_sai_sozinho_com_dry_dispatch_validated(
        tmp_path, monkeypatch, capsys):
    # Determinismo (sem retry): o relogio do teste e simulado e o run sai
    # em ms de parede, mas o prewarm real (imports + JIT) roda em thread
    # com relogio real e e cancelado na saida; sob carga a linha
    # PREAQUECE_IMPORTS nao chegava a ser gravada. O sync real e coberto
    # por test_preaquece_sync_* e test_v22x37l_preaquece_jit; aqui so se
    # prova a gravacao da telemetria, entao o sync vira stub imediato.
    monkeypatch.setattr(
        runner, '_preaquece_imports_sync',
        lambda: ['indicadores_puros'])
    ws_holder = {}
    clock = {'t': E - 60}
    stop_flag = {'stop': False}
    base_role = dry._make_role_inputs(clock)

    async def role(symbol, **kw_):
        kw_.pop('extra_symbols', None)
        return await base_role(symbol, **kw_)

    estado = {'compras': 0}

    class LlmLento:
        async def complete(self, system, user, model):
            if system == 'ping':
                return '{}'
            if not estado.get('avancou'):
                estado['avancou'] = True
                clock['t'] = E - 7.5
            await asyncio.sleep(2.0)
            raise RuntimeError('llm lento')

    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    kw = _kwargs(tmp_path, monkeypatch, ws_holder, clock, estado=estado,
                 travar=False, monotonic=fake_monotonic,
                 llm_factory=lambda args: LlmLento())
    kw['argv'] = kw['argv'] + ['--dry-dispatch']
    monkeypatch.setattr(runner, 'collect_context_role_inputs', role)
    responder = asyncio.ensure_future(
        t._responder_buy_lento(ws_holder, stop_flag, clock, atraso=0,
                               estado=estado))
    try:
        # Sem o fix o run nunca sai sozinho (laco externo segue): o
        # wait_for transforma o travamento em falha do teste.
        code = await asyncio.wait_for(runner.run(**kw), timeout=90)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    # Bug 32: dry sem quorum nao despacha (nem dry); sai sozinho
    # sem sinal, 0 ordens.
    assert out['orders_sent'] == 0, out
    linhas = _le_ciclo_log(tmp_path)
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   for l in linhas), linhas
    # Telemetria: a pre-carga rodou (perfil universo 25).
    tel = [json.loads(x) for x in
           (tmp_path / 'work' / 'telemetria.jsonl').read_text()
           .splitlines()]
    assert any(r.get('type') == 'PREAQUECE_IMPORTS' for r in tel)


def test_preaquece_sync_carrega_indicadores_puros_e_fusos():
    ok = runner._preaquece_imports_sync()
    assert 'indicadores_puros' in ok
    assert 'pandas' not in ok and 'pandas_ta' not in ok
    assert 'tz:America/New_York' in ok and 'tz:UTC' in ok


def test_preaquece_roda_em_thread_fora_do_loop(tmp_path, monkeypatch):
    vistos = {}

    def falso():
        vistos['thread'] = threading.current_thread().name
        return ['indicadores_puros']
    monkeypatch.setattr(runner, '_preaquece_imports_sync', falso)
    ok = asyncio.run(runner._preaquece_imports(tmp_path))
    assert ok == ['indicadores_puros']
    assert vistos['thread'] != threading.main_thread().name
    linha = json.loads((tmp_path / 'telemetria.jsonl').read_text()
                       .splitlines()[0])
    assert linha['type'] == 'PREAQUECE_IMPORTS'
    assert linha['itens'] == ['indicadores_puros'] and linha['dur_s'] >= 0


def test_preaquece_erro_de_import_nao_derruba(monkeypatch):
    def quebra(nome, *a, **k):
        raise ImportError('x')
    monkeypatch.setattr('builtins.__import__', quebra)
    ok = runner._preaquece_imports_sync()
    assert 'indicadores_puros' not in ok


def test_pilha_externa_do_mais_externo_para_dentro():
    import sys

    def a():
        return b()

    def b():
        return runner._pilha_main_externa(sys._getframe(), limite=400)
    pilha = a()
    assert pilha[-1].startswith('b:') and pilha[-2].startswith('a:')
    assert len(runner._pilha_main_externa(sys._getframe(), limite=3)) == 3


def test_vigia_grava_pilha_externa(tmp_path):
    async def go():
        loop = asyncio.get_running_loop()
        para = runner._inicia_vigia_lag(tmp_path, loop, limiar_s=0.4,
                                        passo_s=0.1)
        await asyncio.sleep(0.3)
        time.sleep(1.2)
        await asyncio.sleep(0.3)
        para()
    asyncio.run(go())
    r = json.loads((tmp_path / 'telemetria.jsonl').read_text()
                   .splitlines()[0])
    assert r['type'] == 'LAG_PILHA'
    assert 0 < len(r['pilha_externa']) <= 10
    assert all(x.count(':') >= 2 for x in r['pilha_externa'])
