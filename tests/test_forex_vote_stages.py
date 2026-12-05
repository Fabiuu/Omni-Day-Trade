import json,sqlite3
from datetime import datetime,timezone
import pytest
from engine.orchestrator import Orchestrator
from engine.agents.team import build_team
from engine.agents.llm import FakeLlmClient
from engine.agents.directional_contract import DirectionalContractError
from test_directional_selection import S


def setup(memory=True,builder=True,forex_stake_usd=None):
    client=FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"synthesis-fixture"}')
    team=build_team(client,'fake',profile='forex_v1',directional_enabled=True,memory_enabled=memory)
    conn=sqlite3.connect(':memory:') if builder else None
    orch=Orchestrator(conn=conn,agents=list(reversed(team)),memory_account_ref='fixture-account',clock=lambda:datetime.fromtimestamp(300,timezone.utc),forex_stake_usd=forex_stake_usd)
    if builder:
        scope=dict(broker='deriv',product='options',contract_family='rise_fall',asset_class='forex',symbol='frxEURUSD',environment='demo',duration_s=900,granularity_s=60,provenance_class='demo_analysis')
        orch.memory_ledger.clock=lambda:100
        orch.memory_ledger.capture_decision(operation_id='eligible',scope=scope,snapshot={'direction':'CALL'},votes=[],decided_ts=100)
        orch.memory_ledger.bind_operation_account(operation_id='eligible',account_ref='fixture-account',environment='demo')
    contexts={a.name:{k:({'rsi':50} if k=='indicators' else ['fixture-source']) for k in a.source_keys} for a in team if hasattr(a,'source_keys')}
    for ctx in contexts.values():ctx.update(memory_package={'attack':'future-memory-marker'},synthesis_vote={'attack':'future-vote-marker'},specialist_votes=['future-specialist-marker'])
    return orch,client,contexts


@pytest.mark.asyncio
@pytest.mark.parametrize('memory,builder',[(True,True),(False,False)])
async def test_stages_prompt_order_and_numeric_absence(memory,builder):
    orch,client,contexts=setup(memory,builder)
    async def forbidden(*args):raise AssertionError('legacy/numeric called')
    for a in orch.agents:
        if not hasattr(a,'analyze_direction'):a.analyze=forbidden
    result=await orch.collect_forex_votes(None,trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),contexts=contexts,monotonic=lambda:100)
    assert len(client.calls)==6
    systems=[c[0] for c in client.calls]
    assert all(label in systems[i] for i,label in enumerate(('Fumi','Pesar argumentos','Pesar lentes','Fogueira','Hikari','Yami')))
    fogueira=json.loads(client.calls[3][1].rsplit('\n',1)[1])['specialist_votes']
    assert len(fogueira)==8 and sum(r['status']=='available' for r in fogueira)==3
    assert sum(r['status']=='unavailable' for r in fogueira)==5
    for _,user,_ in client.calls[4:]:assert json.loads(user.rsplit('\n',1)[1])['synthesis_vote']['agent']=='synthesis'
    for _,user,_ in client.calls:
        assert 'future-' not in user
        assert ('memory_package' in user) is memory
    assert len(result['envelope'].agents)==11
    assert sum(a.status=='available' for a in result['envelope'].agents)==6
    assert len(result['records'])==6 and len(result['rationales'])==6


@pytest.mark.asyncio
async def test_zero_sources_zero_calls_and_memory_unavailable_closed():
    for memory,builder in ((False,False),(True,False)):
        orch,client,_=setup(memory,builder)
        view=await orch.collect_forex_votes(None,trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),contexts={},monotonic=lambda:100)
        assert client.calls==[] and all(a.status=='unavailable' for a in view['envelope'].agents)


@pytest.mark.asyncio
async def test_invalid_scope_and_context_rejected_before_provider():
    orch,client,contexts=setup(False,False)
    with pytest.raises(DirectionalContractError):
        await orch.collect_forex_votes(None,trusted_scope=dict(S,environment='real'),eligible_symbols=frozenset(['frxEURUSD']),contexts=contexts)
    with pytest.raises(ValueError):
        await orch.collect_forex_votes(None,trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),contexts={'unknown':{}})
    assert client.calls==[]
