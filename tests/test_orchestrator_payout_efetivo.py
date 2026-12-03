"""Fix #128: payout efetivo NUNCA 0.0 e rejeicao de registro paper
contada, nunca silenciosa.

Ordem do dono (03/12): payout vem do proposal real da Deriv DEMO em
convencao TOTAL, com fallback no piso 1.75 logado, nunca 0.0; se o
record_decision rejeitar, conta e alerta no status.
"""
import sqlite3

import pytest

from engine.data.falha_memoria import contadores, reinicia_para_teste
from engine.jobs.paper_cycle import PaperCycle
from engine.orchestrator import Orchestrator


@pytest.fixture(autouse=True)
def _limpa_contadores():
    reinicia_para_teste()
    yield
    reinicia_para_teste()


async def test_provider_live_total_devolve_total():
    """Provider ao vivo (proposta DEMO) em TOTAL: valor passa direto."""
    async def provider(symbol):
        return 1.82
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    assert await orch._payout('EURUSD') == pytest.approx(1.82)


async def test_sem_provider_e_cached_zero_cai_no_piso_nunca_zero():
    """Sem provider e cached_payout=0.0: piso 1.75 logado, NUNCA 0.0."""
    orch = Orchestrator(conn=None, agents=[])
    valor = await orch._payout('EURUSD')
    assert valor == pytest.approx(1.75)
    assert valor > 0.0


async def test_provider_taxa_invalida_cai_no_piso():
    """Provider devolvendo taxa (0.95, <=1) e invalido: piso, nunca taxa."""
    async def provider(symbol):
        return 0.95
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    assert await orch._payout('EURUSD') == pytest.approx(1.75)


async def test_provider_erro_cai_no_cached_valido():
    """Provider que levanta: cached_payout valido (>1) e usado."""
    async def provider(symbol):
        raise RuntimeError('rede')
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    orch.cached_payout = 1.9
    assert await orch._payout('EURUSD') == pytest.approx(1.9)


async def test_provider_none_cai_no_piso():
    """Provider devolvendo None (sem cotacao fresca): piso logado."""
    async def provider(symbol):
        return None
    orch = Orchestrator(conn=None, agents=[], payout_provider=provider)
    assert await orch._payout('EURUSD') == pytest.approx(1.75)


def test_record_rejeitado_conta_e_nao_propaga():
    """record_decision rejeitando (payout 9.9 > 5.0): sem excecao para o
    chamador, posicao NAO registrada e contador sobe (alerta no status)."""
    conn = sqlite3.connect(':memory:')
    orch = Orchestrator(conn=conn, agents=[], paper_cycle=PaperCycle(conn))
    ok = orch._registra_posicao_paper(
        signal_id='s1', symbol='EURUSD', direction='CALL', regime='trend',
        payout=9.9, votes=[], decided_ts=1700000000)
    assert ok is False
    assert contadores().get('paper_cycle_record', 0) == 1
    assert conn.execute(
        'SELECT COUNT(*) FROM paper_positions').fetchone()[0] == 0


def test_record_valido_registra_e_nao_conta():
    """Payout TOTAL valido em DEMO: posicao registrada, contador zerado
    (prova de payout efetivo > 0 no caminho de medicao)."""
    conn = sqlite3.connect(':memory:')
    orch = Orchestrator(conn=conn, agents=[], paper_cycle=PaperCycle(conn))
    ok = orch._registra_posicao_paper(
        signal_id='s2', symbol='EURUSD', direction='CALL', regime='trend',
        payout=1.82, votes=[], decided_ts=1700000000)
    assert ok is True
    assert contadores().get('paper_cycle_record', 0) == 0
    row = conn.execute(
        'SELECT payout FROM paper_positions').fetchone()
    assert row is not None and row[0] == pytest.approx(1.82)
