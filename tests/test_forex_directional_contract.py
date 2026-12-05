"""Forex directional ingress reuses the legacy validator, with explicit policy."""
import copy
from decimal import Decimal
from dataclasses import FrozenInstanceError

import pytest

from engine.agents import directional_contract as d
from test_directional_contract import scope, record


def build(records=None, **changes):
    records = {'favor': record('CALL')} if records is None else records
    args = dict(trusted_scope=scope(), eligible_symbols=frozenset(('frxEURUSD',)),
                received_mono={name: 99 for name in records}, now_mono=100,
                profile='forex_v1', trusted_stake=1)
    args.update(changes)
    return d.build_directional_vote(records, **args)


def test_call_put_missing_frozen_and_no_mutation():
    records = {'favor': record('CALL'), 'contra': record('PUT')}
    before = copy.deepcopy(records)
    envelope = build(records)
    assert type(envelope) is d.DirectionalEnvelope
    assert len(envelope.agents) == 11
    assert {a.id for a in envelope.agents} == set(d.AGENT_IDS)
    assert [a.action for a in envelope.agents[:2]] == ['CALL', 'PUT']
    assert all(a.status == 'unavailable' and a.action is None for a in envelope.agents[2:])
    assert envelope.version == 'forex_directional_vote_v1'
    assert envelope.profile == 'forex_v1'
    assert envelope.checked_mono == 100
    assert not envelope.execution_allowed and not d.execution_allowed(envelope)
    assert records == before
    records['favor']['action'] = 'PUT'
    assert envelope.agents[0].action == 'CALL'
    with pytest.raises(FrozenInstanceError):
        envelope.agents[0].action = 'PUT'


@pytest.mark.parametrize('action', ['BUY', 'SELL', 'WAIT', True, 'approve'])
def test_non_directional_actions_rejected(action):
    value = record('CALL')
    value['action'] = action
    with pytest.raises(d.DirectionalContractError, match='invalid_vote'):
        build({'favor': value})


@pytest.mark.parametrize('reason', sorted(d.ABSENCE))
def test_explicit_unavailable(reason):
    envelope = build({'favor': record(None, 'unavailable', reason)})
    assert envelope.agents[0].status == 'unavailable'
    assert envelope.agents[0].action is None
    assert envelope.agents[0].reason_code == reason


@pytest.mark.parametrize('age,status', [(30, 'available'), (30.001, 'stale')])
def test_receipt_freshness_unchanged(age, status):
    entry = build(received_mono={'favor': 100-age}).agents[0]
    assert entry.status == status
    assert entry.action == ('CALL' if status == 'available' else None)


def test_binding_profile_and_legacy_not_reinterpreted():
    value = record('CALL')
    value['scope']['environment'] = 'real'
    with pytest.raises(d.DirectionalContractError):
        build({'favor': value})
    with pytest.raises(d.DirectionalContractError, match='invalid_profile'):
        build(profile='unknown')
    value = record('CALL')
    value['approve'] = True
    with pytest.raises(d.DirectionalContractError):
        build({'favor': value})
    for action in ('BUY', 'SELL', 'WAIT'):
        envelope = build({'favor': record(action)}, profile='legacy')
        assert envelope.version == 'directional_vote_v2'
        assert envelope.profile == 'legacy'
        assert envelope.agents[0].action == action
        assert not envelope.execution_allowed
    with pytest.raises(d.DirectionalContractError):
        build(profile='legacy')


@pytest.mark.parametrize('stake', [None,0,-1,True,False,'1','abc','2.35',float('nan'),float('inf'),Decimal('NaN')])
def test_caller_stake_invalid_is_refused(stake):
    with pytest.raises(d.DirectionalContractError,match='invalid_stake'):
        build(trusted_stake=stake)


@pytest.mark.parametrize('stake', [1,2,Decimal('2.35')])
def test_caller_stake_positive_finite_is_accepted(stake):
    assert build(trusted_stake=stake).stake == stake


@pytest.mark.parametrize('duration', [None,0,120,901,True,'900'])
def test_caller_duration_required_exact_900(duration):
    trusted=scope()
    if duration is None:
        trusted.pop('duration_s')
    else:
        trusted['duration_s']=duration
    with pytest.raises(d.DirectionalContractError):build(trusted_scope=trusted)


@pytest.mark.asyncio
@pytest.mark.parametrize('direction', ['CALL','PUT','WAIT','BUY'])
async def test_fake_llm_direction_only_caller_economics(direction):
    import json
    from engine.agents.llm import FakeLlmClient
    client=FakeLlmClient(json.dumps({'direction':direction}))
    response=json.loads(await client.complete('Direction only','Offline schema fixture','fake'))
    value=record(response['direction'])
    if direction not in ('CALL','PUT'):
        with pytest.raises(d.DirectionalContractError):build({'favor':value})
    else:
        envelope=build({'favor':value})
        assert envelope.agents[0].action==direction
        assert envelope.stake==1 and dict(envelope.scope)['duration_s']==900
        assert not envelope.execution_allowed
    assert len(client.calls)==1
    # Economics added to an LLM record are not accepted as authority.
    value['stake']=2
    with pytest.raises(d.DirectionalContractError):build({'favor':value})
