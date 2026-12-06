from decimal import Decimal

import pytest

from engine.data.forex_proposal import (
    DerivForexProposal,
    REQUIRED_ENDPOINT,
    check_adapter_stake,
)
from engine.jobs.forex_demo_host import run_forex_demo
from engine.orchestrator import Orchestrator
from test_forex_demo_host import fixture


def adapter(stake):
    snapshot = dict(
        account_id='DOTFAKE01',
        account_type='demo',
        currency='USD',
        status='active',
        endpoint=REQUIRED_ENDPOINT,
        generation=1,
    )

    async def transport(req):
        raise AssertionError('transport must not be called')

    return DerivForexProposal(
        transport,
        lambda: dict(snapshot),
        clock=lambda: 100.,
        stake_usd=stake,
        account_id='DOTFAKE01',
    )


def test_adapter_stake_usd_somente_leitura():
    current = adapter(Decimal('2.35'))
    assert current.stake_usd == Decimal('2.35')
    assert type(current.stake_usd) is Decimal
    with pytest.raises(AttributeError):
        current.stake_usd = Decimal('1')


def test_check_adapter_stake():
    with pytest.raises(ValueError, match='^forex_stake_required$'):
        check_adapter_stake(adapter(Decimal('2.35')), None)
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        check_adapter_stake(adapter(Decimal('2.35')), 1)
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        check_adapter_stake(adapter(Decimal('2.35')), 2.35)
    with pytest.raises(ValueError, match='^stake_mismatch_adapter$'):
        check_adapter_stake(adapter(Decimal('2.35')), Decimal('1'))
    assert check_adapter_stake(adapter(Decimal('2.35')), Decimal('2.35')) is None


def test_orchestrator_constructor_adapter_stake():
    expected_adapter = adapter(Decimal('2.35'))
    with pytest.raises(ValueError, match='^forex_stake_required$'):
        Orchestrator(
            forex_directional_enabled=True,
            forex_proposal_adapter=expected_adapter,
        )
    with pytest.raises(ValueError, match='^stake_mismatch_adapter$'):
        Orchestrator(
            forex_directional_enabled=True,
            forex_proposal_adapter=expected_adapter,
            forex_stake_usd=Decimal('1'),
        )
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        Orchestrator(
            forex_directional_enabled=True,
            forex_proposal_adapter=expected_adapter,
            forex_stake_usd=2.35,
        )
    orch = Orchestrator(
        forex_directional_enabled=True,
        forex_proposal_adapter=expected_adapter,
        forex_stake_usd=Decimal('2.35'),
    )
    assert orch.forex_stake_usd == Decimal('2.35')
    assert orch.forex_proposal_adapter is expected_adapter
    empty = Orchestrator(forex_directional_enabled=True)
    assert empty.forex_proposal_adapter is None
    assert empty.forex_stake_usd is None
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        Orchestrator(forex_directional_enabled=True, forex_stake_usd=2.35)


def test_orchestrator_adapter_setter_stake_guard():
    orch = Orchestrator(
        forex_directional_enabled=True,
        forex_stake_usd=Decimal('1'),
    )
    first = adapter(Decimal('1'))
    orch.forex_proposal_adapter = first
    assert orch.forex_proposal_adapter is first
    with pytest.raises(ValueError, match='^stake_mismatch_adapter$'):
        orch.forex_proposal_adapter = adapter(Decimal('2.35'))
    assert orch.forex_proposal_adapter is first
    with pytest.raises(
        ValueError,
        match='^forex_proposal_adapter must be DerivForexProposal instance$',
    ):
        orch.forex_proposal_adapter = object()
    orch.forex_proposal_adapter = None
    assert orch.forex_proposal_adapter is None
    orch2 = Orchestrator(forex_directional_enabled=True)
    with pytest.raises(ValueError, match='^forex_stake_required$'):
        orch2.forex_proposal_adapter = adapter(Decimal('1'))


@pytest.mark.asyncio
async def test_host_run_forex_demo_adapter_stake_guard(tmp_path):
    agents, client, provider = fixture()
    with pytest.raises(ValueError, match='^forex_stake_required$'):
        await run_forex_demo(
            tmp_path,
            agents=agents,
            packet_provider=provider,
            forex_proposal_adapter=adapter(Decimal('2.35')),
        )
    with pytest.raises(ValueError, match='^stake_mismatch_adapter$'):
        await run_forex_demo(
            tmp_path,
            agents=agents,
            packet_provider=provider,
            forex_proposal_adapter=adapter(Decimal('2.35')),
            forex_stake_usd=Decimal('1'),
        )
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        await run_forex_demo(
            tmp_path,
            agents=agents,
            packet_provider=provider,
            forex_proposal_adapter=adapter(Decimal('1')),
            forex_stake_usd=1.0,
        )
    with pytest.raises(ValueError, match='^forex_stake_invalid$'):
        await run_forex_demo(
            tmp_path,
            agents=agents,
            packet_provider=provider,
            forex_stake_usd=1,
        )


def test_forex_stake_usd_congelado_no_init():
    orch = Orchestrator(conn=None, agents=[], forex_stake_usd=Decimal('2.35'))
    assert orch.forex_stake_usd == Decimal('2.35')
    with pytest.raises(AttributeError):
        orch.forex_stake_usd = Decimal('5')
    with pytest.raises(AttributeError):
        orch.forex_stake_usd = None
