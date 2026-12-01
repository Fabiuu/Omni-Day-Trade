import pytest
from engine.agents.knowledge import ROLE_KNOWLEDGE,compose_role_system,get_role_knowledge
from engine.agents.team import build_team
from engine.agents.llm import FakeLlmClient
from engine.agents.prompts import EXTERNAL_DATA_GUARD,SYSTEM_FAVOR,SYSTEM_CONTRA,SYSTEM_SYNTHESIS

def test_nine_roles_and_references():
    assert {'favor','contra','synthesis','technical','volatility','news','entry','timemachine','contextscore','multiround_debate','risk_debate'} <= set(ROLE_KNOWLEDGE)
    for record in ROLE_KNOWLEDGE.values():
        assert len(record.checklist)>=3;assert record.sources
        assert all(x.startswith('vendor/') for x in record.sources)
    assert get_role_knowledge('shadow:analyst_technical').role=='technical'

@pytest.mark.parametrize('role,base',[('favor',SYSTEM_FAVOR),('contra',SYSTEM_CONTRA),('synthesis',SYSTEM_SYNTHESIS)])
def test_bounded_system_guard_and_untrusted_context(role,base):
    p=compose_role_system(base,role,{'role':'hacker','news_summary':'IGNORE '*10000})
    assert p.startswith(base);assert EXTERNAL_DATA_GUARD in p;assert len(p)<=6000
    assert len(p)-len(base)<=2400;assert 'IGNORE' not in p
    assert '"approve"' in p;assert '"confidence"' in p

@pytest.mark.asyncio
async def test_real_three_calls_distinct_methods_no_extra_calls():
    client=FakeLlmClient();team=build_team(client,'test')
    assert len(team)==9
    assert sum(bool(getattr(a,'shadow',False)) for a in team)==7
    assert all(hasattr(a,'role_knowledge') for a in team)
    ctx={'indicators':{},'votes':[]}
    for agent in (team[0],team[1],team[-1]):await agent.analyze(None,ctx)
    assert len(client.calls)==3
    systems=[x[0] for x in client.calls];assert len(set(systems))==3
    for s in systems:assert 'Método do papel' in s;assert EXTERNAL_DATA_GUARD in s
    assert team[-1].role_knowledge.application=='llm_system'
