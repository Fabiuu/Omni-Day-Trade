"""Frente 1: os 11 votam - nenhum papel e filtro no seletor.

A flag antiga ODT_FOREX_SO_8_DIRECAO nao exclui mais volatilidade,
entry_timer nem context_score de policy/denominador/scores, mesmo
se estiver setada no ambiente; e o perfil fixo do launcher nao a
define. DIRECAO_FOREX segue como roster legado das features da
memoria noturna.
"""
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scripts.launcher_demo_continuo as L  # noqa: E402
from engine.agents import directional_selection as ds  # noqa: E402
from test_denominador_filtros_selecao import (  # noqa: E402
    FILTROS, _monta)
from test_forex_directional_selection import forex  # noqa: E402


@pytest.fixture(autouse=True)
def _5de8(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')


def _num(recs):
    v = forex(recs)
    return (v.result, Decimal(v.margin), Decimal(v.threshold),
            Decimal(v.configured_weight_sum))


def test_lista_dos_8_e_o_roster_menos_os_filtros():
    from engine.agents.directional_contract import AGENT_IDS
    assert set(ds.DIRECAO_FOREX) == set(AGENT_IDS) - set(FILTROS) - {
        'analyst_volatility'} | set()
    assert len(ds.DIRECAO_FOREX) == 8


@pytest.mark.parametrize('filtro', FILTROS)
@pytest.mark.parametrize('lado', ['CALL', 'PUT'])
def test_com_flag_filtro_votando_nao_altera_nada(monkeypatch, filtro, lado):
    # frente 1: mesmo com a flag antiga no ambiente, o voto do papel
    # conta no denominador e no lado votado.
    lados = ['CALL'] * 3 + ['PUT'] * 2
    monkeypatch.setenv('ODT_FOREX_SO_8_DIRECAO', '1')
    base = _num(_monta(lados))
    com = _num(_monta(lados, {filtro: lado}))
    assert com[3] == base[3] + 1
    assert base[0] == 'CALL' and base[3] == 5


def test_com_flag_vol_votando_put_nao_causa_empate(monkeypatch):
    lados = ['CALL'] * 3 + ['PUT'] * 2
    monkeypatch.delenv('ODT_FOREX_SO_8_DIRECAO', raising=False)
    sem_flag = _num(_monta(lados, {'analyst_volatility': 'PUT'}))
    assert sem_flag[0] == 'NO_TRADE_TIE'
    monkeypatch.setenv('ODT_FOREX_SO_8_DIRECAO', '1')
    com_flag = _num(_monta(lados, {'analyst_volatility': 'PUT'}))
    # frente 1: a flag antiga nao salva do empate; o voto conta.
    assert com_flag[0] == 'NO_TRADE_TIE'


def test_sem_flag_comportamento_anterior(monkeypatch):
    monkeypatch.delenv('ODT_FOREX_SO_8_DIRECAO', raising=False)
    lados = ['CALL'] * 3 + ['PUT'] * 2
    assert _num(_monta(lados, {'analyst_volatility': 'CALL'}))[3] == 6


def test_flag_no_perfil_fixo_do_launcher():
    assert 'ODT_FOREX_SO_8_DIRECAO' not in L._PERFIL_ENV_FIXA
