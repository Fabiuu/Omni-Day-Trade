"""Offline opt-in membership, not directional execution or invocation order."""
import pytest

from engine.agents.base import ShadowAgent
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.knowledge import get_role_knowledge
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team


def test_legacy_unchanged():
    client = FakeLlmClient()
    default = build_team(client, "fake")
    explicit = build_team(client, "fake", profile="legacy")
    assert [a.name for a in default] == [a.name for a in explicit]
    assert len(default) == 9
    assert sum(getattr(a, "shadow", False) for a in default) == 7
    assert len(client.calls) == 0


def test_forex_eleven_active_isolated_instances():
    client = FakeLlmClient()
    forex = build_team(client, "fake", profile="forex_v1")
    by_id = {a.name: a for a in forex}
    assert len(forex) == len(by_id) == 11
    assert set(by_id) == set(AGENT_IDS)
    for name in AGENT_IDS:
        agent = by_id[name]
        assert getattr(agent, "shadow", False) is False
        assert not isinstance(agent, ShadowAgent)
        assert agent.role_knowledge == get_role_knowledge(name)
    assert by_id["multiround_debate"].rounds == 2
    assert by_id["multiround_debate"].max_calls == 8
    assert by_id["risk_debate"].rounds == 1
    legacy = build_team(client, "fake")
    assert sum(getattr(a, "shadow", False) for a in legacy) == 7
    for wrapper in legacy:
        original = wrapper.inner if isinstance(wrapper, ShadowAgent) else wrapper
        assert by_id[original.name] is not original
        if isinstance(wrapper, ShadowAgent) and hasattr(type(original), "shadow"):
            assert type(original).shadow is True
    assert len(client.calls) == 0


def test_custom_budgets_memory_and_unknown_profile():
    client = FakeLlmClient()
    memory = object()
    team = {a.name: a for a in build_team(
        client, "fake", profile="forex_v1", debate_rounds=3,
        debate_max_calls=12, risk_debate_rounds=2,
        risk_debate_max_calls=8, memory_store=memory,
    )}
    debate, risk = team["multiround_debate"], team["risk_debate"]
    assert (debate.rounds, debate.max_calls) == (3, 12)
    assert (risk.rounds, risk.max_calls) == (2, 8)
    assert debate.memory_store is memory
    with pytest.raises(ValueError):
        build_team(client, "fake", profile="forex_v2")
    assert len(client.calls) == 0
