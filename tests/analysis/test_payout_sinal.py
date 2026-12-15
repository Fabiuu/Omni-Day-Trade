"""Testes do relatorio de payout cotado vs usado (item 11).

Fixture SINTETICA: 3 medicoes payout_sinal (1 divergente, 1 igual,
1 no limite da tolerancia), 1 payload sem medicao e 1 medicao
invalida (ignorados).
"""
import pytest

from analysis import journal_leitura as jl
from analysis import payout_sinal as ps
from tests.analysis.fixtures.journal_sintetico_1_11_12 import (
    cria_journal_sintetico)


@pytest.fixture
def db(tmp_path):
    return cria_journal_sintetico(tmp_path / 'journal-sintetico.db')


def _carrega(db):
    conn = jl.abre_journal(db)
    try:
        return jl.le_payout_sinal(conn), jl.le_decisoes(conn)
    finally:
        conn.close()


def test_medicoes_e_divergencia(db):
    medicoes, decisoes = _carrega(db)
    assert len(medicoes) == 3
    rel = ps.relatorio(medicoes, decisoes)
    assert rel['n_medicoes'] == 3
    assert rel['motivo'] is None
    assert rel['n_divergentes'] == 1
    assert rel['taxa_divergencia'] == pytest.approx(1 / 3)
    assert rel['divergencia_media'] == pytest.approx(0.20 / 3)
    assert rel['divergencia_max'] == pytest.approx(0.15)
    # no limite da tolerancia (0.05) NAO diverge
    assert rel['por_par']['frxUSDJPY']['divergentes'] == 0
    assert rel['por_par']['frxEURUSD']['divergentes'] == 1
    assert rel['por_par']['frxGBPUSD']['divergentes'] == 0


def test_payout_usado_contexto(db):
    medicoes, decisoes = _carrega(db)
    rel = ps.relatorio(medicoes, decisoes)
    usado = rel['payout_usado']
    assert usado['n'] == 7
    assert usado['media'] == pytest.approx(12.45 / 7)
    assert usado['min'] == pytest.approx(1.75)
    assert usado['max'] == pytest.approx(1.95)
    assert usado['por_par']['frxUSDJPY'] == {'n': 1, 'media': pytest.approx(1.95)}


def test_sem_medicao():
    rel = ps.relatorio([], [])
    assert rel['n_medicoes'] == 0
    assert rel['motivo'] == 'sem_medicao_payout_sinal'
    assert rel['taxa_divergencia'] is None
    assert rel['divergencia_media'] is None
    assert rel['divergencia_max'] is None


def test_cli_e_determinismo(db, tmp_path):
    out1, out2 = tmp_path / 's1', tmp_path / 's2'
    assert ps.main(['--journal', str(db), '--saida', str(out1)]) == 0
    assert ps.main(['--journal', str(db), '--saida', str(out2)]) == 0
    assert (out1 / 'relatorio.json').read_bytes() == (
        out2 / 'relatorio.json').read_bytes()
    assert (out1 / 'relatorio.md').read_bytes() == (
        out2 / 'relatorio.md').read_bytes()


def test_journal_ausente(tmp_path):
    assert ps.main(['--journal', str(tmp_path / 'nao-existe.db'),
                    '--saida', str(tmp_path / 's')]) == 1
