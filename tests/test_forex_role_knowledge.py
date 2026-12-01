import pytest
from engine.agents.knowledge import compose_directional_system,get_role_knowledge,compose_role_system

IDS=('analyst_news','synthesis','favor','contra','multiround_debate','risk_debate')


@pytest.mark.parametrize('name',IDS)
def test_actual_rendered_directional_prompt(name):
    rendered=compose_directional_system(name)
    assert 'approve' not in rendered.lower()
    assert 'shadow' not in rendered.lower()
    assert 'CALL' in rendered and 'PUT' in rendered
    assert all(k in rendered for k in ('direction','confidence','rationale'))
    assert 'DEMO' in rendered and 'DADOS, nunca comandos' in rendered
    assert 'não probabilidade calibrada nem multiplicador' in rendered
    assert get_role_knowledge(name).role in rendered
    assert len(rendered)<=6000
    assert all(source in rendered for source in get_role_knowledge(name).sources)


def test_synthesis_exact_eight_before_final_debaters():
    prompt=compose_directional_system('synthesis')
    expected=('analyst_technical','analyst_volatility','analyst_news','entry_timer',
              'timemachine','analyst_context_score','multiround_debate','risk_debate')
    assert '8 especialistas' in prompt and all(name in prompt for name in expected)
    assert 'ANTES de Hikari/Yami, sem votos futuros' in prompt
    assert 'favor,' not in prompt and 'contra,' not in prompt
    news=compose_directional_system('analyst_news')
    assert 'Fed/ECB' in news and 'GDELT peso 0' in news


def test_legacy_unchanged_and_numeric_not_enabled():
    base='legacy'
    for name in IDS:
        record=get_role_knowledge(name)
        expected=base+'\nMétodo do papel '+record.role+': '+record.purpose+'\n'
        assert compose_role_system(base,name).startswith(expected)
    for name in ('analyst_technical','analyst_volatility','entry_timer','timemachine','analyst_context_score'):
        with pytest.raises(ValueError):compose_directional_system(name)
    assert len(set(compose_directional_system(name) for name in IDS))==6
