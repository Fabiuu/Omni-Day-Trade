"""Issue 8: host finito aceita os 25 pares do recibo publico.

PAIRS = universo de 25; ciclo default segue nos majors
(MAJORS_PAIRS) e pairs=PAIRS roda os 25. Orchestrator, proposal e
transport validam o mesmo universo; o risco ja era aditivo via
forex_symbols. Fora do universo (sintetico, ouro sem recibo) segue
recusado fail-closed - nenhum simbolo inventado.
"""
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.jobs.forex_demo_host import (
    MAJORS_PAIRS, PAIRS, _validate_pairs, run_forex_demo)
from test_forex_demo_host import NOW, fixture


def test_pairs_e_o_universo_25_e_majors_e_subconjunto():
    assert PAIRS == tuple(sorted(FOREX_UNIVERSE_20261112))
    assert len(PAIRS) == 25
    assert set(MAJORS_PAIRS) <= set(PAIRS)
    assert _validate_pairs(None) == MAJORS_PAIRS
    assert _validate_pairs(PAIRS) == PAIRS


@pytest.mark.parametrize('bad', [
    (), [], ('frxXAUUSD',), ('R_100',), ('frxEURUSD', 'frxEURUSD'),
    'frxEURUSD', (123,), ('frxEURUSD', None),
])
def test_validate_pairs_recusa_fora_do_universo(bad):
    with pytest.raises(ValueError, match='25 forex pairs'):
        _validate_pairs(bad)


@pytest.mark.asyncio
async def test_host_roda_par_fora_dos_majors(tmp_path):
    agents, client, packet = fixture()
    report = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=packet,
        clock=lambda: datetime.fromtimestamp(NOW, timezone.utc),
        monotonic=lambda: 100., code_hash='a' * 40,
        forex_payout_total_config='1.75', pairs=('frxAUDCAD',))
    assert report['execution_allowed'] is False
    assert len(client.calls) == 6  # 1 par x 6 votantes do fixture
    with sqlite3.connect(report['db_path']) as con:
        start = json.loads(con.execute(
            "SELECT payload FROM journal "
            "WHERE kind='forex_demo_host_start'").fetchone()[0])
        holds = [json.loads(p) for p, in con.execute(
            "SELECT payload FROM journal "
            "WHERE kind='forex_directional_hold'")]
    assert start['pairs'] == ['frxAUDCAD']
    assert len(holds) == 1 and holds[0]['execution_allowed'] is False


@pytest.mark.asyncio
async def test_host_roda_os_25_sem_pacote(tmp_path):
    agents, client, _packet = fixture()
    report = await run_forex_demo(
        tmp_path, agents=agents, packet_provider=lambda s: None,
        clock=lambda: datetime.fromtimestamp(NOW, timezone.utc),
        monotonic=lambda: 100., code_hash='a' * 40,
        forex_payout_total_config='1.75', pairs=PAIRS)
    assert not client.calls
    with sqlite3.connect(report['db_path']) as con:
        start = json.loads(con.execute(
            "SELECT payload FROM journal "
            "WHERE kind='forex_demo_host_start'").fetchone()[0])
        holds = [json.loads(p) for p, in con.execute(
            "SELECT payload FROM journal "
            "WHERE kind='forex_directional_hold'")]
    assert start['pairs'] == list(PAIRS)
    assert len(holds) == 25
    assert all(h['reason'] == 'input_missing' for h in holds)


@pytest.mark.asyncio
async def test_captura_observada_recusa_fora_dos_majors(tmp_path):
    # Fontes de noticia da captura so mapeadas pros majors: recusar
    # alto em vez de inventar fonte pros outros 22.
    with pytest.raises(ValueError, match='majors pairs only'):
        await run_forex_demo(
            tmp_path, agents=[], packet_provider=lambda s: None,
            capture_observed_evidence=True,
            observed_evidence_factory=lambda conn: None,
            pairs=('frxAUDCAD',))


def test_orchestrator_e_proposal_nos_25():
    from engine.data.forex_proposal import ALLOWED_PAIRS, MAX_REGISTRY_SIZE
    from engine.data.forex_proposal_transport import (
        ALLOWED_PAIRS as TRANSPORT_PAIRS, MAX_REQUESTS)
    from engine.orchestrator import Orchestrator
    assert ALLOWED_PAIRS == FOREX_UNIVERSE_20261112
    assert TRANSPORT_PAIRS == FOREX_UNIVERSE_20261112
    assert MAX_REGISTRY_SIZE == 50 and MAX_REQUESTS == 50
    orch = Orchestrator(forex_directional_enabled=True,
                        symbols=['frxAUDCAD'])
    assert orch.allowed_symbols == FOREX_UNIVERSE_20261112
    assert orch.symbols == ['frxAUDCAD']
    with pytest.raises(ValueError, match='invalid_forex_symbols'):
        Orchestrator(forex_directional_enabled=True,
                     allowed_symbols=frozenset({'frxXAUUSD'}))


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
