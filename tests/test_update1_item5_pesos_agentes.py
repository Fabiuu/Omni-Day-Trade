"""Item 5 (verificacao, ordem registrada 03/12): pin EXATO do contrato de
pesos dos agentes, contra drift. SO verificacao - nenhum wiring novo.

Regras pinadas:
- peso do agente (confidence.py) na faixa 0,1-1,0: formula
  max(0.1, min(1.0, 0.1 + 0.9*acuracia)); sem amostra minima peso 0.
- selection: perfil legacy valida [0.1, 1]; perfil forex_v1 valida
  [0.5, 2].
- evidence_scorecard (SOMBRA, nao alimenta peso ativo): constantes
  pinadas como estao por decisao registrada 03/12 - se um dia virar
  peso ativo, o piso sobe pra 0.5 no mesmo PR da ligacao.
- agent_learning beta_weight [0.5, 2.0] prior 30: ja pinado em
  tests/test_update1_item6_peso_desempenho.py (nao duplicado aqui).
"""
import pytest

from engine.agents.confidence import (
    MIN_ELIGIBLE_VOTES_FOR_CALIBRATION as MIN_N,
    compute_confidence,
)
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.directional_selection import SelectionError, _weights
from engine.agents.evidence_scorecard import CAP, FLOOR, MIN_EVIDENCE, SLOPE
from engine.data.market_domain import MarketDomain
from engine.models import Regime, Vote

REGIME = list(Regime)[0]


def _peso_na_tela(acc, eligible=MIN_N):
    """Conf 1.0 aprova: componentes[nome] = peso*100 (escala 0..100)."""
    v = Vote(agent_name='a', approve=True, confidence=1.0, rationale='')
    r = compute_confidence([v], {'a': (eligible, 0, acc)},
                           REGIME, MarketDomain.BINARY, [])
    return r.componentes


def test_confidence_faixa_exata_aprovada():
    assert _peso_na_tela(1.0)['a'] == 100.0   # teto 1,0
    assert _peso_na_tela(0.0)['a'] == 10.0    # piso 0,1
    assert _peso_na_tela(0.5)['a'] == 55.0    # 0,1 + 0,9*0,5


def test_confidence_sem_amostra_peso_zero():
    comp = _peso_na_tela(1.0, eligible=MIN_N - 1)
    assert comp['a (sem histórico)'] == 0.0 and 'a' not in comp
    assert _peso_na_tela(1.0, eligible=MIN_N)['a'] == 100.0


def _w(peso, profile):
    return _weights(tuple((n, peso) for n in AGENT_IDS), profile=profile)


@pytest.mark.parametrize('peso', ['0.1', '1'])
def test_selection_legacy_aceita_faixa_aprovada(peso):
    assert len(_w(peso, 'legacy')) == len(AGENT_IDS)


@pytest.mark.parametrize('peso', ['0.099', '1.001'])
def test_selection_legacy_rejeita_fora_da_faixa(peso):
    with pytest.raises(SelectionError):
        _w(peso, 'legacy')


@pytest.mark.parametrize('peso', ['0.5', '2'])
def test_selection_forex_aceita_faixa_aprovada(peso):
    assert len(_w(peso, 'forex_v1')) == len(AGENT_IDS)


@pytest.mark.parametrize('peso', ['0.499', '2.001'])
def test_selection_forex_rejeita_fora_da_faixa(peso):
    with pytest.raises(SelectionError):
        _w(peso, 'forex_v1')


def test_evidence_scorecard_constantes_sombra_pinadas():
    # SOMBRA: nao alimenta peso ativo. Decisao registrada 03/12: piso
    # 0,25 fica; se virar peso ativo, alinhar pra 0,5 no PR da ligacao.
    assert (MIN_EVIDENCE, SLOPE, FLOOR, CAP) == (20, 0.25, 0.25, 2.0)
