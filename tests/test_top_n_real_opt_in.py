"""ODT_LLM_TOP_N_REAL (opt-in): corta a cauda do ranking da borda;
ausente/invalido/maior que a lista = lista intacta."""
import pathlib

import pytest

import scripts.aceite_1_live_demo as m

L = ['A', 'B', 'C', 'D']


def test_ausente_e_intacto():
    assert m.aplica_top_n_real(L, {}) == L


@pytest.mark.parametrize('raw', ['0', '26', 'x', '-1', '2.5', ' '])
def test_invalido_e_intacto(raw):
    assert m.aplica_top_n_real(L, {'ODT_LLM_TOP_N_REAL': raw}) == L


def test_corta_a_cauda_sem_reordenar():
    assert m.aplica_top_n_real(L, {'ODT_LLM_TOP_N_REAL': '2'}) == ['A', 'B']
    assert m.aplica_top_n_real(L, {'ODT_LLM_TOP_N_REAL': '1'}) == ['A']


def test_n_maior_que_lista_e_intacto():
    assert m.aplica_top_n_real(L, {'ODT_LLM_TOP_N_REAL': '10'}) == L


def test_runner_usa_a_funcao_no_retorno_do_ranking_e_loga():
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    assert "aplica_top_n_real(\n                    [r['symbol'] for r in ranked]" in src
    assert "'top_n_real'" in src.split('def _anexar_llm_rotas')[0]
