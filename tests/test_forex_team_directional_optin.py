import pytest
from engine.agents.base import DirectionalAgent,ShadowAgent
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.knowledge import get_role_knowledge
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team

LLM={'analyst_news','synthesis','favor','contra','multiround_debate','risk_debate'}
NUMERIC=set(AGENT_IDS)-LLM


def test_default_legacy_and_forex_optin_off():
    client=FakeLlmClient()
    legacy=build_team(client,'fake')
    assert [a.name for a in legacy]==['favor','contra','shadow:analyst_technical','shadow:analyst_volatility',
        'shadow:analyst_news','shadow:entry_timer','shadow:timemachine','shadow:analyst_context_score','shadow:synthesis']
    for kwargs in ({},{'directional_enabled':False}):
        team=build_team(client,'fake',profile='forex_v1',**kwargs)
        assert len(team)==11 and set(a.name for a in team)==set(AGENT_IDS)
        assert not any(isinstance(a,(DirectionalAgent,ShadowAgent)) for a in team)
    assert client.calls==[]


def test_optin_six_only_after_unwrap_role_knowledge_preserved():
    client=FakeLlmClient()
    team=build_team(client,'fake',profile='forex_v1',directional_enabled=True)
    assert len(team)==11 and set(a.name for a in team)==set(AGENT_IDS)
    assert {a.name for a in team if isinstance(a,DirectionalAgent)}==LLM
    for a in team:
        assert a.shadow is False and a.role_knowledge==get_role_knowledge(a.name)
        if a.name in NUMERIC:
            assert not hasattr(a,'analyze_direction')
        else:
            assert not isinstance(a.inner,ShadowAgent) and a.inner.name==a.name
            assert a.inner.role_knowledge==a.role_knowledge
            assert 'approve' not in a.system_prompt.lower() and 'shadow' not in a.system_prompt.lower()
    assert client.calls==[]


@pytest.mark.parametrize('value',[None,0,1,'true',{},[]])
def test_strict_flag(value):
    with pytest.raises(ValueError):build_team(FakeLlmClient(),'fake',profile='forex_v1',directional_enabled=value)


def test_cannot_enable_legacy():
    with pytest.raises(ValueError):build_team(FakeLlmClient(),'fake',directional_enabled=True)


@pytest.mark.asyncio
async def test_missing_and_actual_fake_call_and_legacy_delegate():
    client=FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"evidencia"}')
    team=build_team(client,'fake',profile='forex_v1',directional_enabled=True)
    for a in team:
        if a.name in LLM:
            view=await a.analyze_direction(None,{'symbol':'frxEURUSD','duration_s':900})
            assert view['status']=='unavailable' and view['reason_code']=='missing'
    assert client.calls==[]
    news=next(a for a in team if a.name=='analyst_news')
    context={'symbol':'frxEURUSD','duration_s':900,'forex_news_packet':{'evidence':'fixture-fed'},'secret':'not-projected'}
    view=await news.analyze_direction(None,context)
    assert view['status']=='available' and view['direction']=='CALL'
    assert len(client.calls)==1
    assert 'fixture-fed' in str(client.calls) and 'not-projected' not in str(client.calls)
    sentinel=object()
    async def legacy(candidate,ctx):
        assert candidate is sentinel and ctx is context
        return sentinel
    news.inner.analyze=legacy
    assert await news.analyze(sentinel,context) is sentinel
