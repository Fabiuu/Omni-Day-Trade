"""Medicao (nao correcao): filtros no denominador da margem forex.

Chama o seletor REAL (forex_v1, pesos iguais W). Mostra margem, limiar e
resultado com e sem os 3 filtros (analyst_volatility, entry_timer,
analyst_context_score) disponiveis. Cada teste fixa o comportamento
ATUAL; o teste de diluicao documenta o caso em que o filtro vira NO_TRADE.
"""
from decimal import Decimal

import pytest

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.agents.directional_contract import AGENT_IDS  # noqa: E402
from test_directional_selection import record  # noqa: E402
from test_forex_directional_selection import forex  # noqa: E402

@pytest.fixture(autouse=True)
def _quorum_5de8(monkeypatch):
    # regra do DRY/soak: o launcher seta ODT_QUORUM_5DE8=1
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')


DIRECAO = ('favor', 'contra', 'analyst_technical', 'analyst_news',
           'timemachine', 'synthesis', 'multiround_debate', 'risk_debate')
FILTROS = ('analyst_volatility', 'entry_timer', 'analyst_context_score')


def _ausente(codigo='timeout'):
    return dict(scope=None, status='unavailable', action=None,
                confidence=None, reason_code=codigo)


def _monta(lados, filtros=None, abstem=()):
    """lados: lista CALL/PUT para os primeiros agentes de DIRECAO; o resto
    fica ausente. filtros: dict id -> 'CALL'/'PUT' (disponivel) ou
    'abstain' (ausente com codigo abstain). Agentes nao citados: ausentes."""
    from test_directional_selection import S
    recs = {}
    for a in AGENT_IDS:
        r = _ausente()
        r['scope'] = dict(S)
        recs[a] = r
    for a, lado in zip(DIRECAO, lados):
        recs[a] = record(lado, confidence=1)
    for a, v in (filtros or {}).items():
        if v == 'abstain':
            r = _ausente('abstain')
            r['scope'] = dict(S)
            recs[a] = r
        else:
            recs[a] = record(v, confidence=1)
    return recs


def _num(v):
    view = forex(v)
    return (view.result, Decimal(view.margin), Decimal(view.threshold),
            Decimal(view.configured_weight_sum), view.quorum_count)


def test_4x1_sem_filtros_e_com_volatilidade_abstendo():
    # A = 5 de 8 (3 ausentes). Sem filtro: 4 CALL x 1 PUT.
    base = _num(_monta(['CALL'] * 4 + ['PUT']))
    abst = _num(_monta(['CALL'] * 4 + ['PUT'],
                       {'analyst_volatility': 'abstain'}))
    print('\nM 4x1 sem filtro', base, '| vol abstem', abst)
    # abstencao registrada NAO esta em policy: nao dilui
    assert base[1:4] == abst[1:4]


def test_3x2_com_volatilidade_disponivel_dilui_margem_e_pode_bloquear():
    sem = _num(_monta(['CALL'] * 3 + ['PUT'] * 2))
    com_call = _num(_monta(['CALL'] * 3 + ['PUT'] * 2,
                           {'analyst_volatility': 'CALL'}))
    com_put = _num(_monta(['CALL'] * 3 + ['PUT'] * 2,
                          {'analyst_volatility': 'PUT'}))
    print('\nM 3x2 sem', sem, '| vol CALL', com_call, '| vol PUT', com_put)
    # Medicao: o filtro disponivel entra na soma de pesos (policy) E soma
    # a um dos lados, nao e neutro.
    assert com_call[3] == sem[3] + 1 and com_put[3] == sem[3] + 1


def test_filtros_disponiveis_somam_ao_denominador_e_aos_lados():
    lados = ['CALL'] * 3 + ['PUT'] * 2
    resultados = {}
    for nome in FILTROS:
        resultados[nome] = _num(_monta(lados, {nome: 'CALL'}))
    base = _num(_monta(lados))
    for nome, r in resultados.items():
        print('\nM', nome, 'disponivel CALL', r, 'base', base)
        assert r[3] == base[3] + 1, nome
        assert r[4] == base[4] + 1 or r[4] == base[4], nome
