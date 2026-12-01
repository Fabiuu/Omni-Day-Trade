import ast,json,inspect
from dataclasses import replace
import pytest
from engine.agents.synthesis import build_forex_specialist_packet as packet
from engine.agents import synthesis
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.agents.directional_contract import DirectionalContractError,AGENT_IDS
from test_forex_directional_contract import build
from test_directional_contract import record

IDS=('analyst_technical','analyst_volatility','analyst_news','entry_timer','timemachine','analyst_context_score','multiround_debate','risk_debate')


def test_exact_eight_available_and_absent_rows_no_mutation():
    env=build({'analyst_news':record('PUT'),'multiround_debate':record('CALL'),'risk_debate':record('CALL')})
    rationales={k:k+'-fixture' for k in ('analyst_news','multiround_debate','risk_debate')}
    rows=packet(env,rationales)
    assert tuple(r['agent'] for r in rows)==IDS
    assert len([r for r in rows if r['status']=='available'])==3
    assert rows[2]['action']=='PUT' and rows[2]['rationale']=='analyst_news-fixture'
    assert all(r['action'] is None and r['confidence'] is None and r['rationale']=='' for r in rows if r['status']!='available')
    assert len(rationales)==3 and len(env.agents)==11
    assert len(json.dumps(rows))<8000


def test_stale_is_explicit_not_freshened():
    env=build({'analyst_news':record('PUT'),'risk_debate':record('CALL')},received_mono={'analyst_news':69,'risk_debate':99})
    rows=packet(env,{'risk_debate':'fresh'})
    assert rows[2]['status']=='stale' and rows[2]['action'] is None and rows[2]['rationale']==''


@pytest.mark.parametrize('rationales',[{'favor':'future'},{'synthesis':'future'},{'unknown':'x'},[],{'analyst_news':True},{'analyst_news':'x'*501},{},{'analyst_news':'  '}])
def test_bad_rationales_rejected(rationales):
    with pytest.raises(DirectionalContractError):packet(build({'analyst_news':record('CALL')}),rationales)


def test_bad_envelope_and_unavailable_rationale():
    env=build({})
    for value in ({},replace(env,profile='legacy'),replace(env,agents=env.agents[:10]),replace(env,agents=(env.agents[0],)*11)):
        with pytest.raises(DirectionalContractError):packet(value,{})
    with pytest.raises(DirectionalContractError):packet(env,{'analyst_news':'invented'})


def test_no_numeric_implementation_imports():
    tree=ast.parse(inspect.getsource(synthesis))
    for node in ast.walk(tree):
        if isinstance(node,ast.ImportFrom):
            assert node.module not in ('engine.agents.analysts','engine.agents.timemachine')
        if isinstance(node,ast.Import):
            assert all(a.name not in ('engine.agents.analysts','engine.agents.timemachine') for a in node.names)


@pytest.mark.asyncio
async def test_actual_callput_prompt_and_all_missing_zero_fake_calls():
    client=FakeLlmClient('{"direction":"CALL","confidence":0.6,"rationale":"fixture"}')
    fogueira=next(a for a in build_team(client,'fake',profile='forex_v1',directional_enabled=True) if a.name=='synthesis')
    empty=packet(build({}),{})
    view=await fogueira.analyze_direction(None,{'specialist_votes':empty})
    assert view['status']=='unavailable' and client.calls==[]
    env=build({'analyst_news':record('CALL')})
    rows=packet(env,{'analyst_news':'evidence-fixture'})
    view=await fogueira.analyze_direction(None,{'specialist_votes':rows,'symbol':'frxEURUSD','duration_s':900})
    assert view['direction']=='CALL' and len(client.calls)==1
    system,user,model=client.calls[0]
    data=json.loads(user.rsplit('\n',1)[1])['specialist_votes']
    assert tuple(r['agent'] for r in data)==IDS
    assert sum(r['status']=='unavailable' for r in data)==7
    assert data[2]['status']=='available'
    assert all(r['agent'] not in ('favor','contra','synthesis') for r in data)
    assert 'evidence-fixture' in user and 'approve' not in system and 'shadow' not in system
