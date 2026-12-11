"""Testes do relatorio de entradas forcadas (item 1).

Fixture SINTETICA (tests/analysis/fixtures/journal_sintetico_1_11_12.py):
4 forcadas aprovadas (D1, D2, D4, D7), 1 forcada nao aprovada (D5),
2 normais (D3, D6). D4 tem stake 2.0 (borda); D7 liquidou sem lucro.
"""
from pathlib import Path

import pytest

from analysis import entradas_forcadas as ef
from analysis import journal_leitura as jl
from tests.analysis.fixtures.journal_sintetico_1_11_12 import (
    cria_journal_sintetico)


@pytest.fixture
def db(tmp_path):
    return cria_journal_sintetico(tmp_path / 'journal-sintetico.db')


def _carrega(db):
    conn = jl.abre_journal(db)
    try:
        return jl.le_decisoes(conn), jl.le_decisoes_liquidadas(conn)
    finally:
        conn.close()


def test_contagem_e_stake(db):
    decisoes, liquidadas = _carrega(db)
    rel = ef.relatorio(decisoes, liquidadas)
    assert rel['n_decisoes'] == 7
    assert rel['n_aprovadas'] == 6
    assert rel['n_forcadas'] == 4
    assert rel['n_forcadas_nao_aprovadas'] == 1
    assert rel['proporcao_forcadas'] == pytest.approx(4 / 6)
    assert rel['stake']['todas_1_00'] is False
    assert rel['stake']['diferentes_de_1_00'] == [2.0]
    assert rel['stake']['media'] == pytest.approx(1.25)


def test_intervalo_e_recortes(db):
    decisoes, liquidadas = _carrega(db)
    rel = ef.relatorio(decisoes, liquidadas)
    # epochs forcadas: 0, 3600, 14400, 90000 -> gaps 60, 180, 1260 min
    assert rel['intervalo_min']['n_gaps'] == 3
    assert rel['intervalo_min']['mediana'] == pytest.approx(180.0)
    assert rel['intervalo_min']['min'] == pytest.approx(60.0)
    assert rel['intervalo_min']['max'] == pytest.approx(1260.0)
    assert rel['intervalo_min']['n_cadencia_15min'] == 0
    assert rel['por_par'] == {'frxEURUSD': 3, 'frxGBPUSD': 1}
    assert rel['por_hora_brt'] == {'01': 1, '21': 1, '22': 2}
    assert rel['por_direcao'] == {'CALL': 2, 'PUT': 2}
    # liquidadas: D1 win, D2 loss, D4 win (D7 sem lucro fica fora)
    assert rel['liquidado'] == {'n': 3, 'wins': 2, 'losses': 1,
                                'acerto': pytest.approx(2 / 3)}


def test_cli_e_determinismo(db, tmp_path):
    out1, out2 = tmp_path / 's1', tmp_path / 's2'
    assert ef.main(['--journal', str(db), '--saida', str(out1)]) == 0
    assert ef.main(['--journal', str(db), '--saida', str(out2)]) == 0
    # a==b: mesma entrada => mesmo relatorio (json e md identicos)
    assert (out1 / 'relatorio.json').read_bytes() == (
        out2 / 'relatorio.json').read_bytes()
    assert (out1 / 'relatorio.md').read_bytes() == (
        out2 / 'relatorio.md').read_bytes()
    assert 'forcadas' in (out1 / 'relatorio.md').read_text(encoding='utf-8')


def test_journal_ausente(tmp_path):
    assert ef.main(['--journal', str(tmp_path / 'nao-existe.db'),
                    '--saida', str(tmp_path / 's')]) == 1
