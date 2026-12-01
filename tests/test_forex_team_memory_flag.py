import pytest
from engine.agents.team import build_team
from engine.agents.base import DirectionalAgent
from engine.agents.llm import FakeLlmClient
from test_forex_directional_memory_prompt import package


@pytest.mark.asyncio
@pytest.mark.parametrize('kwargs',[{}, {'memory_enabled':True}, {'memory_enabled':False}])
async def test_team_memory_default_on_and_explicit_off_actual_prompts(kwargs):
    client=FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"fixture"}')
    team=build_team(client,'fake',profile='forex_v1',directional_enabled=True,**kwargs)
    pkg,ids=package()
    wrapped=[a for a in team if isinstance(a,DirectionalAgent)]
    assert len(wrapped)==6
    for a in wrapped:
        assert a.memory_enabled is kwargs.get('memory_enabled',True)
        context={k:{'rsi':50} if k=='indicators' else ['fixture'] for k in a.source_keys}
        context.update(symbol='frxEURUSD',duration_s=900,memory_package=pkg,weight_learning=False)
        assert (await a.analyze_direction(None,context))['direction']=='CALL'
    assert len(client.calls)==6
    for _,user,_ in client.calls:
        assert (ids[0] in user) is kwargs.get('memory_enabled',True)
        assert all(i not in user for i in ids[1:])
        if kwargs.get('memory_enabled') is False:assert 'memory_package' not in user


@pytest.mark.parametrize('value',[None,1,'true'])
def test_bad_memory_flag(value):
    with pytest.raises(ValueError):build_team(FakeLlmClient(),'fake',profile='forex_v1',memory_enabled=value)


def test_legacy_and_directional_off_not_wrapped():
    for kwargs in ({},{'profile':'forex_v1'},{'profile':'forex_v1','memory_enabled':False}):
        assert not any(isinstance(a,DirectionalAgent) for a in build_team(FakeLlmClient(),'fake',**kwargs))
