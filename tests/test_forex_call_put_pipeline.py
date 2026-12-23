"""Offline fixture boundary, not production numeric agents or order authority."""
import json
from unittest.mock import Mock
import pytest
from engine.agents.directional_contract import build_directional_vote
from test_forex_run_cycle_gate import enabled
from test_directional_selection import record


@pytest.mark.asyncio
@pytest.mark.parametrize('direction',['CALL','PUT'])
@pytest.mark.parametrize('numeric_count',[0,1,5])
async def test_real_run_cycle_to_call_put_decision_no_order(direction,numeric_count):
    orch,client,fake=enabled()
    client.response=json.dumps(dict(direction=direction,confidence=.9,rationale='offline fixture'))
    for name in ('proposal','authorize','sell'):
        setattr(fake,name,Mock(side_effect=AssertionError('order/account boundary reached')))
    actual=orch.collect_forex_votes
    async def with_explicit_numeric_fixtures(*args,**kwargs):
        collected=await actual(*args,**kwargs)
        assert len(client.calls)==6  # Six real wrappers, including explicit news fixture.
        numeric=('analyst_technical','analyst_volatility','entry_timer','timemachine','analyst_context_score')
        now=100.
        for name in numeric[:numeric_count]:
            row=record(direction,confidence=.9);row['scope']=dict(kwargs['trusted_scope'])
            collected['records'][name]=row
            collected['received_mono'][name]=now
        collected['envelope']=build_directional_vote(collected['records'],
            trusted_scope=kwargs['trusted_scope'],eligible_symbols=kwargs['eligible_symbols'],
            received_mono=collected['received_mono'],now_mono=now,profile='forex_v1',trusted_stake=1)
        return collected
    orch.forex_monotonic=lambda:100.
    orch.collect_forex_votes=with_explicit_numeric_fixtures
    await orch.run_cycle()  # Actual selector, canonical journal and HOLD execution boundary.
    decision=json.loads(orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_decision'").fetchone()[0])
    # Bug 32: 6 direcionais LLM ja atingem o quorum5 mesmo sem numericos.
    expected=direction
    assert decision['result']==decision['reason']==expected
    assert decision['selector_version']=='forex_selection_v1_margin10_quorum5'
    assert len(decision['votes'])==11
    assert sum(v['status']=='available' for v in decision['votes'])==6+numeric_count
    assert all(v['action']==direction for v in decision['votes'] if v['status']=='available')
    assert all(v['weight_effective']==1.0 for v in decision['votes'])
    hold=json.loads(orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'").fetchone()[0])
    assert hold['result']=='HOLD' and hold['selector_result']==hold['reason']==expected
    assert not hold['execution_allowed'] and not decision['execution_allowed']
    assert len(client.calls)==6
    assert fake.buy.call_count==0 and orch.executor.execute.await_count==0
    assert orch._run_baseline_cycle.await_count==0
    assert all(getattr(fake,n).call_count==0 for n in ('proposal','authorize','sell'))
