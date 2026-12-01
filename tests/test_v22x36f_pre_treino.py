"""Item 13a/b (decisão registrada): playbook M15 + checklist nos 6 LLMs, flag."""
import pytest

from engine.agents.knowledge import (FINGPT_NEWS_LINE, PLAYBOOK_M15,
                                     compose_directional_system)
from engine.agents.team import build_team
from engine.agents.base import DirectionalAgent
from tests.test_forex_team_directional_optin import FakeLlmClient

PAPEIS = ('analyst_news', 'synthesis', 'favor', 'contra',
          'multiround_debate', 'risk_debate')


def test_default_off_byte_identico():
    for papel in PAPEIS:
        assert compose_directional_system(papel) == \
            compose_directional_system(papel, incluir_pre_treino=False)
        assert 'Método consolidado M15' not in compose_directional_system(papel)


def test_on_tem_playbook_e_checklist():
    for papel in PAPEIS:
        prompt = compose_directional_system(papel, incluir_pre_treino=True)
        assert 'Método consolidado M15' in prompt
        assert PLAYBOOK_M15[0] in prompt
        assert 'Checklist do papel' in prompt
        assert len(prompt) <= 6000


def test_fingpt_so_no_fumi():
    fumi = compose_directional_system('analyst_news', incluir_pre_treino=True)
    assert FINGPT_NEWS_LINE in fumi
    for papel in PAPEIS:
        if papel != 'analyst_news':
            assert FINGPT_NEWS_LINE not in \
                compose_directional_system(papel, incluir_pre_treino=True)


def test_team_passa_flag():
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, pre_treino_enabled=True)
    direcionais = [a for a in team if isinstance(a, DirectionalAgent)]
    assert len(direcionais) == 6
    assert all('Método consolidado M15' in a.system_prompt
               for a in direcionais)
    team_off = build_team(client, 'fake', profile='forex_v1',
                          directional_enabled=True)
    assert all('Método consolidado M15' not in a.system_prompt
               for a in team_off if isinstance(a, DirectionalAgent))
