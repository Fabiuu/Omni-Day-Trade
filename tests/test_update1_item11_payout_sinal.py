"""Item 11: medicao do payout do sinal (cotado vs usado).

Medicao pura, LIGADA por padrao: registro aditivo no audit do ciclo forex
e evento 'payout_divergente' contado quando |cotado - usado| > 0,05
(constante nomeada). NUNCA bloqueia nem altera decisao. Flag invalida:
recusa o valor, cai no default ligado com erro, sem derrubar o ciclo.
"""
from pathlib import Path

import pytest

from engine.orchestrator import Orchestrator
from engine.storage.payout_sinal_medicao import (
    FLAG_ITEM11, TOLERANCIA_DIVERGENCIA_PAYOUT, le_flag_item11,
    mede_payout_sinal)


def test_tolerancia_eh_005_constante_nomeada():
    assert TOLERANCIA_DIVERGENCIA_PAYOUT == 0.05


def test_flag_default_ligada():
    assert le_flag_item11({}) == (True, None)


def test_flag_desliga_com_zero():
    assert le_flag_item11({FLAG_ITEM11: '0'}) == (False, None)
    assert le_flag_item11({FLAG_ITEM11: 'OFF'}) == (False, None)


def test_flag_liga_com_um():
    assert le_flag_item11({FLAG_ITEM11: '1'}) == (True, None)
    assert le_flag_item11({FLAG_ITEM11: 'Yes'}) == (True, None)


def test_flag_invalida_recusa_valor_e_cai_no_default_ligado():
    ligada, erro = le_flag_item11({FLAG_ITEM11: 'banana'})
    assert ligada is True
    assert erro is not None and 'flag_invalida' in erro


def test_excecao_medicao_pura_documentada_nas_notas():
    """Ordem registrada 03/12: medicao pura NAO recusa episodio; a
    excecao ao framework de flags fica documentada no FLAGS_OPT_IN_NOTAS."""
    notas = (Path(__file__).resolve().parents[1]
             / 'docs' / 'FLAGS_OPT_IN_NOTAS.txt').read_text(encoding='utf-8')
    linha = [ln for ln in notas.splitlines()
             if ln.startswith(FLAG_ITEM11 + ' |')]
    assert len(linha) == 1
    assert 'NAO recusa episodio' in linha[0]


def test_divergente_quando_acima_da_tolerancia():
    reg = mede_payout_sinal(1.90, fonte='deriv_proposal', usado=1.75,
                            origem_usado='piso', duration_s=900)
    assert reg['divergente'] is True
    assert reg['divergencia'] == pytest.approx(0.15)
    assert reg['payout_disponivel'] == 1.90
    assert reg['payout_fonte'] == 'deriv_proposal'
    assert reg['payout_usado'] == 1.75
    assert reg['payout_origem'] == 'piso'
    assert reg['contrato_duration_s'] == 900


def test_sem_divergencia_quando_dentro_da_tolerancia():
    reg = mede_payout_sinal(1.78, fonte='deriv_proposal', usado=1.75,
                            origem_usado='cached', duration_s=900)
    assert reg['divergente'] is False


def test_limite_exato_da_tolerancia_nao_diverge():
    reg = mede_payout_sinal(1.80, fonte='deriv_proposal', usado=1.75,
                            origem_usado='provider', duration_s=900)
    assert reg['divergente'] is False


def test_none_esconde_quando_lado_ausente_ou_invalido():
    assert mede_payout_sinal(None, fonte='x', usado=1.75,
                             origem_usado=None, duration_s=900) is None
    assert mede_payout_sinal(1.90, fonte='x', usado=None,
                             origem_usado=None, duration_s=900) is None
    assert mede_payout_sinal(float('nan'), fonte='x', usado=1.75,
                             origem_usado=None, duration_s=900) is None
    assert mede_payout_sinal(True, fonte='x', usado=1.75,
                             origem_usado=None, duration_s=900) is None
    assert mede_payout_sinal(1.90, fonte='x', usado=1.75,
                             origem_usado=None, duration_s=0) is None


def test_origem_omitida_quando_desconhecida():
    reg = mede_payout_sinal(1.90, fonte='deriv_proposal', usado=1.75,
                            origem_usado=None, duration_s=900)
    assert 'payout_origem' not in reg


async def test_payout_registra_origem_provider():
    async def provider(symbol):
        return 1.82
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    assert await orch._payout('EURUSD') == pytest.approx(1.82)
    assert orch._ultimo_payout_origem == 'provider'


async def test_payout_registra_origem_cached():
    async def provider(symbol):
        return 0.0
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    orch.cached_payout = 1.90
    assert await orch._payout('EURUSD') == pytest.approx(1.9)
    assert orch._ultimo_payout_origem == 'cached'


async def test_payout_registra_origem_piso():
    orch = Orchestrator(conn=None, agents=[])
    valor = await orch._payout('EURUSD')
    assert valor == pytest.approx(1.75)
    assert orch._ultimo_payout_origem == 'piso'
