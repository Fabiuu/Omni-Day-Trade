"""Issue 8: superficies vivas alinhadas aos 25 pares do recibo publico.

O host DEMO legado e o transport que tambem pinavam 3 pares sairam
na frente 3 (item 3); o que resta vivo e proposal + orchestrator +
risco aditivo. Fora do universo (sintetico, ouro sem recibo) segue
recusado fail-closed - nenhum simbolo inventado.
"""
import sqlite3
from decimal import Decimal

import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


def test_proposal_e_orchestrator_nos_25():
    from engine.data.forex_proposal import ALLOWED_PAIRS, MAX_REGISTRY_SIZE
    from engine.orchestrator import Orchestrator
    assert ALLOWED_PAIRS == FOREX_UNIVERSE_20261112
    assert len(ALLOWED_PAIRS) == 25
    assert MAX_REGISTRY_SIZE == 50  # 25 pares x 2 lados
    orch = Orchestrator(forex_directional_enabled=True,
                        symbols=['frxAUDCAD'])
    assert orch.allowed_symbols == FOREX_UNIVERSE_20261112
    assert orch.symbols == ['frxAUDCAD']


@pytest.mark.parametrize('bad', [
    frozenset({'frxXAUUSD'}), frozenset({'R_100'}),
    frozenset({'frxEURUSD', 'frxXAUUSD'}), frozenset({123}),
    frozenset({None}),
])
def test_orchestrator_recusa_fora_do_universo(bad):
    from engine.orchestrator import Orchestrator
    with pytest.raises(ValueError, match='invalid_forex_symbols'):
        Orchestrator(forex_directional_enabled=True, allowed_symbols=bad)


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', ['frxXAUUSD', 'R_100', '', None, 123])
async def test_proposal_recusa_fora_do_universo_sem_transporte(bad):
    from engine.data.forex_proposal import DerivForexProposal, ProposalError
    chamadas = []

    async def transporte(request):
        chamadas.append(request)
        raise AssertionError('transporte nao devia ser chamado')

    adapter = DerivForexProposal(
        transport=transporte, session_state=lambda: None,
        stake_usd=Decimal('1'), account_id='DOTFAKE01')
    with pytest.raises(ProposalError, match='invalid_symbol'):
        await adapter.quote(bad, 'CALL')
    assert chamadas == []


def test_risco_aditivo_aceita_par_novo_e_sem_optin_recusa(tmp_path):
    from engine.execution.executor import install_intent_schema
    from engine.risk.forex_streak import (
        VALID_SYMBOLS, install_streak, record_settlement)
    conn = sqlite3.connect(tmp_path / 's.sqlite', isolation_level=None)
    install_intent_schema(conn)
    install_streak(conn, 'sess1')
    extra = FOREX_UNIVERSE_20261112 - set(VALID_SYMBOLS)
    assert len(extra) == 22
    out = record_settlement(
        conn, session_id='sess1', event_id='e1', symbol='frxAUDCAD',
        settled_ms=1000, profit=-1, forex_symbols=frozenset(extra))
    assert out['streak'] == 1
    with pytest.raises(ValueError, match='invalid_symbol'):
        record_settlement(
            conn, session_id='sess1', event_id='e2', symbol='frxAUDCHF',
            settled_ms=2000, profit=-1)
    conn.close()
