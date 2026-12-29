"""Item 5: deadline do episodio caindo na janela da borda nao pula a
borda (sem ranking/resumo). O fim do episodio adia uma vez ate
E+FOLGA; fora da zona de risco o deadline encerra como sempre."""
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from tests.test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b

E = 1000800  # borda M15
JANELA = 40.0


def test_helper_dentro_da_janela_protege():
    # Cenario de campo: deadline expira na abertura da janela (E-40).
    entry, adia = runner._deadline_adiamento_borda_s(E - 40, JANELA)
    assert entry == E
    assert adia == 40 + runner.DEADLINE_BORDA_FOLGA_S


def test_helper_margem_antes_da_janela_protege():
    abre = E - JANELA
    entry, _ = runner._deadline_adiamento_borda_s(
        abre - runner.DEADLINE_BORDA_MARGEM_S, JANELA)
    assert entry == E


def test_helper_longe_da_janela_nao_protege():
    abre = E - JANELA
    assert runner._deadline_adiamento_borda_s(
        abre - runner.DEADLINE_BORDA_MARGEM_S - 1, JANELA) is None
    # Logo apos a entrada, a proxima janela esta longe: sem protecao.
    assert runner._deadline_adiamento_borda_s(E + 5, JANELA) is None


def test_wiring_dois_checks_usam_adiamento_unico():
    src = Path(runner.__file__).read_text(encoding='utf-8')
    assert src.count('_deadline_expirou_sem_adiar()') == 3  # def + 2 checks
    assert "gate_reason='deadline_adiado_borda'" in src
    assert '_deadline_adiado_borda = True' in src


@pytest.mark.asyncio
async def test_deadline_na_janela_nao_pula_borda(tmp_path, monkeypatch,
                                                  capsys):
    # Episodio de 1 min comecando 100s antes da borda: o deadline
    # expira em E-40 (abertura da janela). Sem o adiamento o run
    # encerrava ali e a borda ficava sem ranking/resumo.
    orig = runner.run

    async def wrapper(**k):
        u = k['utc']
        t0 = u()
        k['monotonic'] = lambda: u() - t0
        return await orig(**k)

    monkeypatch.setattr(runner, 'run', wrapper)
    monkeypatch.setenv('ODT_RESUMO_FINAL', '1')
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33)
             for s in runner.PAIRS}
    await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        extra_argv=('--perfil-demo-96', '--max-minutes', '1'),
        clock_start=E - 100.0,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))
    linhas = [json.loads(x) for x in
              (tmp_path / 'work' / 'cycle-log.jsonl')
              .read_text().splitlines() if x.strip()]
    adiados = [l for l in linhas
               if l.get('gate_reason') == 'deadline_adiado_borda']
    assert len(adiados) == 1, f'adiamento esperado 1x: {adiados}'
    assert adiados[0]['entry_s'] == E
    resumos = [l for l in linhas
               if l.get('gate_reason') == 'resumo_ciclo'
               and l.get('entry_s') == E]
    assert resumos, 'borda E ficou sem resumo_ciclo (pulada)'
