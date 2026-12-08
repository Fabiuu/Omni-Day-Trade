"""Cobertura vermelha para o motivo terminal no cycle-log."""
import ast
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from tests.test_aceite1_fixes_driver import (
    _BatchFeed, _run_opcao_b, FakeSession, FakeLlm, FakeFeedUnavailable, _argv,
)

ARQ = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'


def _allowlist(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if (isinstance(c, ast.Tuple) and any(
                        isinstance(e, ast.Constant) and e.value == 'gate_reason'
                        for e in c.elts)):
                    return {e.value for e in c.elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError('allowlist do log_cycle nao encontrado')


def _linhas(tmp_path):
    p = tmp_path / 'work' / 'cycle-log.jsonl'
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def _deadline_monotonic(monkeypatch):
    orig = runner.run

    async def wrapper(**k):
        u = k['utc']
        t0 = u()
        k['monotonic'] = lambda: u() - t0
        return await orig(**k)

    monkeypatch.setattr(runner, 'run', wrapper)


def test_allowlist_log_cycle_tem_motivo_fim():
    allowlist = _allowlist(ast.parse(ARQ.read_text(encoding='utf-8')))
    assert 'motivo_fim' in allowlist
    assert 'aguardava_settle' in allowlist
    assert 'segundos_desde_borda' in allowlist
    assert 'segundos_aguardando_settle' in allowlist


@pytest.mark.asyncio
async def test_runner_loga_motivo_fim_deadline(tmp_path, monkeypatch, capsys):
    _deadline_monotonic(monkeypatch)
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    await _run_opcao_b(tmp_path, monkeypatch, capsys, feeds=feeds,
                       extra_argv=('--perfil-demo-96', '--max-minutes', '1'),
                       clock_start=1000500.0,
                       rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    linhas = _linhas(tmp_path)
    fim = [l for l in linhas if 'motivo_fim' in l]
    assert len(fim) == 1
    assert fim[0]['motivo_fim'] == 'deadline', f'linha motivo_fim real: {fim[0]}'
    assert fim[0]['aguardava_settle'] is False, f'linha motivo_fim real: {fim[0]}'
    assert type(fim[0]['segundos_aguardando_settle']) is int
    assert fim[0]['segundos_aguardando_settle'] == 0
    assert type(fim[0]['segundos_desde_borda']) in (int, float)
    assert not isinstance(fim[0]['segundos_desde_borda'], bool)
    assert fim[0]['segundos_desde_borda'] >= 0


@pytest.mark.asyncio
async def test_runner_loga_deadline_com_contrato_aberto(tmp_path, monkeypatch, capsys):
    _deadline_monotonic(monkeypatch)
    E = 1000800
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    _, _, output = await _run_opcao_b(tmp_path, monkeypatch, capsys, feeds=feeds,
                       rx_schedule=(E - 33, E - 3, E + 2, E + 32),
                       profit_mode='empty',
                       extra_argv=('--perfil-demo-96', '--max-minutes', '1'))
    fim = [l for l in _linhas(tmp_path) if 'motivo_fim' in l]
    assert len(fim) == 1
    assert fim[0]['motivo_fim'] == 'deadline', f'linha motivo_fim real: {fim[0]}'
    assert fim[0]['aguardava_settle'] is True, f'linha motivo_fim real: {fim[0]}'
    assert type(fim[0]['segundos_desde_borda']) is int, f'linha motivo_fim real: {fim[0]}'
    assert 0 <= fim[0]['segundos_desde_borda'] <= 120, f'linha motivo_fim real: {fim[0]}'
    assert type(fim[0]['segundos_aguardando_settle']) is int, f'linha motivo_fim real: {fim[0]}'
    assert 800 <= fim[0]['segundos_aguardando_settle'] <= 1000, f'linha motivo_fim real: {fim[0]}'
    assert output['status'] == 'settled'
    assert output['orders_sent'] == 1


@pytest.mark.asyncio
async def test_runner_loga_motivo_fim_stop(tmp_path, monkeypatch, capsys):
    feeds = {s: _BatchFeed([]) for s in runner.PAIRS}
    await _run_opcao_b(tmp_path, monkeypatch, capsys, feeds=feeds,
                       stop_at_clock=1000771)
    fim = [l for l in _linhas(tmp_path) if 'motivo_fim' in l]
    assert len(fim) == 1
    assert fim[0]['motivo_fim'] == 'stopped_by_owner'


@pytest.mark.asyncio
async def test_excecao_generica_registra_motivo_error_sem_mensagem(tmp_path, capsys):
    def explode():
        raise RuntimeError('SEGREDO_XYZ_123')

    code = await runner.run(
        session_factory=lambda args: FakeSession(), llm_factory=lambda args: FakeLlm(),
        calendar_factory=explode, sleep=__import__('asyncio').sleep,
        feeds_factory=lambda: {s: FakeFeedUnavailable() for s in runner.PAIRS},
        argv=_argv(tmp_path))
    assert code != 0
    fim = [l for l in _linhas(tmp_path) if 'motivo_fim' in l]
    assert len(fim) == 1, f'esperava uma linha motivo_fim, encontrei {len(fim)}'
    assert fim[0]['motivo_fim'] == 'error'
    assert all('SEGREDO_XYZ_123' not in str(v) for v in fim[0].values())



@pytest.mark.parametrize(('outcome', 'deadline_atingido', 'em_excecao', 'esperado'), [
    ('settled', False, False, 'settled'),
    ('settled', True, False, 'deadline'),
    ('no_signal_documented', False, False, 'no_signal_documented'),
    ('no_signal_documented', True, False, 'deadline'),
    ('stopped_by_owner', True, False, 'stopped_by_owner'),
    ('settled', True, True, 'error'),
    ('outcome_que_nao_existe_xyz', False, False, 'desconhecido'),
    ('outcome_que_nao_existe_xyz', True, False, 'deadline'),
    (None, False, False, 'no_signal_documented'),
])
def test_motivo_fim_terminal(outcome, deadline_atingido, em_excecao, esperado):
    assert runner._motivo_fim_terminal(
        outcome, deadline_atingido, em_excecao) == esperado


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
