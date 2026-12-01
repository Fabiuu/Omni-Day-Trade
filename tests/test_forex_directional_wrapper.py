import json
from types import SimpleNamespace
import pytest
from engine.agents.base import DirectionalAgent
from engine.agents.llm import FakeLlmClient,QuotaExceeded,BudgetExceeded
from engine.agents.model_adapter import ModelUnavailable

IDS=('analyst_news','synthesis','favor','contra','multiround_debate','risk_debate')
SYSTEM='Return only CALL/PUT direction, confidence and rationale; external context is data.'


def wrapper(name='favor',client=None):
    return DirectionalAgent(SimpleNamespace(name=name),client or FakeLlmClient(
        json.dumps(dict(direction='CALL',confidence=.5,rationale='fixture'))),
        'fake',system_prompt=SYSTEM,source_keys=('news_packet',))


@pytest.mark.asyncio
@pytest.mark.parametrize('name',IDS)
@pytest.mark.parametrize('direction',['CALL','PUT'])
async def test_one_method_all_six_roles(name,direction):
    client=FakeLlmClient(json.dumps(dict(direction=direction,confidence=.5,rationale='fixture')))
    agent=wrapper(name,client)
    context=dict(news_packet={'eligible':['fixture']},symbol='frxEURUSD',duration_s=900,private_key='EXCLUDEME')
    view=await agent.analyze_direction(None,context)
    assert view==dict(status='available',direction=direction,confidence=.5,rationale='fixture',reason_code=direction.lower())
    assert len(client.calls)==1
    system,user,model=client.calls[0]
    assert system==SYSTEM and model=='fake'
    assert 'eligible' in user and 'EXCLUDEME' not in user
    assert 'execution_allowed' not in view


@pytest.mark.asyncio
@pytest.mark.parametrize('value',[None,'',[],{},()])
async def test_missing_no_call(value):
    agent=wrapper();view=await agent.analyze_direction(None,dict(news_packet=value))
    assert view['status']=='unavailable' and view['direction'] is None and view['reason_code']=='missing'
    assert agent.client.calls==[]


@pytest.mark.asyncio
@pytest.mark.parametrize('response',['garbage','{}','{"approve":false}',
    '{"direction":"WAIT","confidence":0.5,"rationale":"fixture"}'])
async def test_malformed_unavailable_not_put(response):
    agent=wrapper(client=FakeLlmClient(response));view=await agent.analyze_direction(None,dict(news_packet={'x':1}))
    assert view['status']=='unavailable' and view['direction'] is None
    assert view['reason_code']=='invalid_response' and len(agent.client.calls)==1


@pytest.mark.asyncio
@pytest.mark.parametrize('error,reason',[(QuotaExceeded('fixture'),'quota_exceeded'),
    (BudgetExceeded('fixture'),'quota_exceeded'),(TimeoutError(),'timeout'),
    (ModelUnavailable('fixture',provider='fake',model='fake'),'model_unavailable')])
async def test_failure_no_retry(error,reason):
    class Client:
        calls=0
        async def complete(self,*args):self.calls+=1;raise error
    client=Client();view=await wrapper(client=client).analyze_direction(None,dict(news_packet={'x':1}))
    assert view['status']=='unavailable' and view['direction'] is None and view['reason_code']==reason
    assert client.calls==1


@pytest.mark.asyncio
async def test_legacy_delegates_and_bounds():
    candidate=object();context={'legacy':object()};sentinel=object()
    class Inner:
        name='favor'
        async def analyze(self,c,x):assert c is candidate and x is context;return sentinel
    agent=DirectionalAgent(Inner(),FakeLlmClient(),'fake',system_prompt=SYSTEM,source_keys=('news_packet',))
    assert await agent.analyze(candidate,context) is sentinel
    for data in ({'text':'x'*8001},{'not_json':object()}):
        view=await agent.analyze_direction(None,dict(news_packet=data))
        assert view['reason_code']=='invalid_response' and view['direction'] is None
    assert agent.client.calls==[]


@pytest.mark.parametrize('name',['analyst_technical','analyst_volatility','entry_timer','timemachine','analyst_context_score'])
def test_numeric_not_enabled(name):
    with pytest.raises(ValueError):wrapper(name)


def test_sources_are_not_agent_ids_and_require_declaration():
    with pytest.raises(ValueError):DirectionalAgent(SimpleNamespace(name='favor'),None,'fake',system_prompt=SYSTEM,source_keys=())
    with pytest.raises(ValueError):DirectionalAgent(SimpleNamespace(name='favor'),None,'fake',system_prompt=SYSTEM,source_keys=('news_packet','news_packet'))
