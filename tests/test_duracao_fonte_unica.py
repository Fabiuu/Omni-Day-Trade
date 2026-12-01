"""DURATION_S do runner e a duracao da proposta Deriv vem da MESMA
fonte unica (CONTRATO_DURACAO_S em deriv_demo_readonly) - ordem
o dono/assistente. Se alguem reintroduzir uma constante duplicada ou
divergir os lados, este teste falha."""
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]

from engine.data import deriv_demo_readonly as D
from scripts import aceite_1_live_demo as R


def test_runner_deriva_da_fonte_unica():
    assert R.DURATION_S == D.CONTRATO_DURACAO_S


def test_fonte_e_m15():
    # Contrato do 1o update: M15 (15 min). Mudar o contrato muda AQUI,
    # a proposta e o runner juntos.
    assert D.CONTRATO_DURACAO_S == 15 * 60


def test_sem_constante_duplicada_na_proposta():
    src = (RAIZ / 'engine' / 'data' / 'deriv_demo_readonly.py'
           ).read_text(encoding='utf-8')
    assert 'duration=15' not in src
    assert "duration')==15" not in src
    assert 'duration_s=900' not in src


def test_runner_nao_redefine_constante_local():
    src = (RAIZ / 'scripts' / 'aceite_1_live_demo.py'
           ).read_text(encoding='utf-8')
    assert 'DURATION_S = 900' not in src
    assert 'DURATION_S = CONTRATO_DURACAO_S' in src
