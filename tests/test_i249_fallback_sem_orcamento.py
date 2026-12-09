"""Issue #249 (DEMO): orcamento minimo do fallback da borda.

Abaixo do teto E-12 nao cabe a coleta medida (p90 36,8s). O fallback
deve reusar votos validos da MESMA vela ou desistir sem intent/HALT.
Antes da borda, restam_borda_s negativo nao pode despachar.
"""
import ast
import asyncio
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner


def test_fallback_sem_orcamento_e_sem_voto_nao_recoleta():
    # Decisao pura: sem orcamento e sem voto da mesma vela, o fallback
    # desiste. Isso e o contrato do guard no runner.
    esc = None
    resta = 1.0
    assert runner._fallback_sem_orcamento(resta, esc) == (
        'fallback_sem_orcamento')


def test_fallback_sem_orcamento_reusa_voto_da_borda():
    # Voto da mesma vela disponivel: reusa pelo caminho normal.
    esc = ('frxEURUSD', 'CALL', object(), object(), 'voto_borda')
    resta = 1.0
    assert runner._fallback_sem_orcamento(resta, esc) is None


def test_fallback_fora_da_borda_nao_despacha():
    # Antes da borda nao ha despacho: gate explicito e sem intent.
    assert runner._fallback_sem_orcamento(-0.5, None) == (
        'fallback_fora_da_borda')


def _funcao_run():
    fonte = Path(runner.__file__).read_text(encoding='utf-8')
    arvore = ast.parse(fonte)
    for no in arvore.body:
        if (isinstance(no, ast.AsyncFunctionDef)
                and no.name == 'run'):
            return no
    raise AssertionError('run() nao encontrada')


def _linhas_chamada(funcao, nome):
    return sorted(
        no.lineno
        for no in ast.walk(funcao)
        if isinstance(no, ast.Call)
        and isinstance(no.func, ast.Name)
        and no.func.id == nome
    )


def test_escolhe_candidato_fallback_e_depois_da_espera_reancora():
    # Issue #249 (T4): a escolha que vale para despacho acontece apos a
    # espera ate E-8; a chamada antes dela e somente leitura para guards.
    run = _funcao_run()
    espera = _linhas_chamada(run, '_espera_reancora_fallback')
    escolhe = _linhas_chamada(run, '_escolhe_candidato_fallback')
    assert len(espera) == 1
    assert max(escolhe, default=0) > espera[0]


class _LlmFalho:
    async def complete(self, system, user, model):
        if system == 'ping':
            return '{}'
        raise RuntimeError('llm down')


def _timer_harness():
    import importlib.util
    caminho = (Path(__file__).with_name(
        'test_v22x37b_timer_e8.py'))
    spec = importlib.util.spec_from_file_location(
        'aceite1_timer_harness_i249', caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


tmr = _timer_harness()


async def _roda_timer(tmp_path, monkeypatch, clock, llm_factory,
                      pulo_clock=None):
    tmr = _timer_harness()
    ws_holder = {}
    stop_flag = {'stop': False}
    mono = {'t': 1000.0}

    def fake_monotonic():
        mono['t'] += 0.5
        return mono['t']

    estado = {'compras': 0}
    def cria_llm(args):
        return llm_factory()

    ciclo_log = tmp_path / 'work' / 'cycle-log.jsonl'

    def _houve_desfecho():
        try:
            if ciclo_log.exists():
                for _l in ciclo_log.read_text().splitlines():
                    if (_l.strip() and json.loads(_l).get('gate_reason')
                            in _MOTIVOS_DESFECHO):
                        return True
        except Exception:
            pass
        return False

    def fake_monotonic():
        # Encerra o run logo apos o PRIMEIRO desfecho do fallback:
        # _fallback_tentado reseta por borda e, sem o fim do run, a
        # borda seguinte dispara o fallback de novo (2o desfecho ou
        # compra normal de quorum forcado). O run sem trade encerra
        # no deadline MONOTONICO (ver test_v22x37b 'excecao'): saltar
        # o relogio monotonico alem dele fecha o run na hora.
        mono['t'] += 0.5
        if _houve_desfecho():
            mono['t'] += 100000.0
        return mono['t']

    kw = tmr._kwargs(tmp_path, monkeypatch, ws_holder, clock,
                     estado=estado, travar=False,
                     monotonic=fake_monotonic,
                     llm_factory=cria_llm)

    async def sleep_cenario(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        if pulo_clock is not None and clock['t'] < pulo_clock:
            # T5 (guard B): restam<0 no PRIMEIRO disparo do fallback.
            # Arma so com a borda E em curso (entry_s=E fixado no topo
            # do loop; prova = fila_borda/collect_window no cycle-log),
            # e pina o clock em E+6 - FORA da janela de entrada
            # [E-2,E+5]: sem despacho normal pelo salto.
            try:
                if ciclo_log.exists():
                    _txt = ciclo_log.read_text()
                    if 'fila_borda' in _txt or 'collect_window' in _txt:
                        clock['t'] = pulo_clock
            except Exception:
                pass
        for _ in range(8):
            await asyncio.sleep(0)

    kw['sleep'] = sleep_cenario
    responder = asyncio.ensure_future(tmr._responder_buy_lento(
        ws_holder, stop_flag, clock, atraso=0, estado=estado))
    try:
        code = await runner.run(**kw)
    finally:
        stop_flag['stop'] = True
        responder.cancel()
    return code, tmr._le_ciclo_log(tmp_path)


_MOTIVOS_DESFECHO = {'fallback_fora_da_borda', 'fallback_sem_orcamento',
                     'fallback_sem_janela', 'fallback_sem_voto',
                     'FALLBACK_FORCADO'}


def _linhas_desfecho(linhas):
    return [l for l in linhas if l.get('gate_reason') in _MOTIVOS_DESFECHO]


@pytest.mark.asyncio
async def test_t5_borda_ultrapassada_nao_despacha(
        tmp_path, monkeypatch, capsys):
    # Guard B no runner real: a borda passou quando o pipeline saiu
    # sem trade. Nada de intent. O guard B e temporal: o helper
    # _fallback_sem_orcamento devolve 'fallback_fora_da_borda' com
    # restam<0 INDEPENDENTE de candidato (ver o helper), entao o
    # cenario sem candidato exercita o MESMO ramo; com candidato o
    # trigger exigiria pipeline vivo alem da borda, impossivel em
    # producao (o teto E-8 cancela antes).
    # Cadeia issue #249 (if/elif/elif/else): o guard B (restam<0) vence
    # tudo - por isso o clock entra com folga antes da borda.
    code, linhas = await _roda_timer(
        tmp_path, monkeypatch, {'t': tmr.E - 40}, _LlmFalho,
        pulo_clock=tmr.E + 6)
    assert any(l.get('gate_reason') == 'fallback_fora_da_borda'
               for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   for l in linhas), linhas
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out.get('orders_sent', 0) == 0, (code, out, linhas)


@pytest.mark.asyncio
async def test_t6_sem_janela_mantem_loop_sem_despacho(
        tmp_path, monkeypatch, capsys):
    # Comportamento pre-fix da borda apertada: log 1x, pacing e loop.
    # Cadeia issue #249 (if/elif/elif/else): step 2 e
    # utc_borda() > entry_s - 2. O clock em E-1 deixa o runner avancar
    # o relogio fake durante a execucao e ultrapassar a tolerancia E-2,
    # ativando o gate fallback_sem_janela.
    code, linhas = await _roda_timer(
        tmp_path, monkeypatch, {'t': tmr.E - 1}, _LlmFalho)
    assert any(l.get('gate_reason') == 'fallback_sem_janela'
               for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   for l in linhas), linhas
    assert len(_linhas_desfecho(linhas)) == 1, linhas
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out.get('orders_sent', 0) == 0, (code, out, linhas)


@pytest.mark.asyncio
async def test_t7_guard_a_termina_sem_desfecho_duplo(
        tmp_path, monkeypatch, capsys):
    # Sem voto da borda e sem orcamento para recoleta: um desfecho
    # auditavel, sem intent e sem log duplicado.
    # Cadeia issue #249 (if/elif/elif/else): step 3 e
    # _bloqueio_fb == 'fallback_sem_orcamento'. O clock em E-5 garante
    # que o gate seja acionado antes que utc_borda() > entry_s - 2 se
    # torne verdadeiro durante a execucao do runner com _LlmFalho.
    code, linhas = await _roda_timer(
        tmp_path, monkeypatch, {'t': tmr.E - 5}, _LlmFalho)
    assert any(l.get('gate_reason') == 'fallback_sem_orcamento'
               for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'FALLBACK_FORCADO'
                   for l in linhas), linhas
    assert not any(l.get('gate_reason') == 'dispatch_validated'
                   for l in linhas), linhas
    assert len(_linhas_desfecho(linhas)) == 1, linhas
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out.get('orders_sent', 0) == 0, (code, out, linhas)
