"""Tests for numeric directional agents in forex team opt-in."""
import pytest
from engine.agents.base import NumericDirectionalAgent, DirectionalAgent, ShadowAgent
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.knowledge import get_role_knowledge
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team

LLM = {'analyst_news', 'synthesis', 'favor', 'contra', 'multiround_debate', 'risk_debate'}
NUMERIC = set(AGENT_IDS) - LLM
# frente 1: os 4 numericos votam (tecnico, volatilidade,
# entry_timer, contexto); timemachine entra com azathoth.
NUMERIC_DIRECTIONAL = {'analyst_technical', 'analyst_volatility',
                       'entry_timer', 'analyst_context_score'}
OTHER_NUMERIC = NUMERIC - NUMERIC_DIRECTIONAL
WRAPPED_AGENTS = LLM | NUMERIC_DIRECTIONAL  # agents that have .inner


def test_default_legacy_and_forex_optin_off():
    client = FakeLlmClient()
    legacy = build_team(client, 'fake')
    assert [a.name for a in legacy] == ['favor', 'contra', 'shadow:analyst_technical', 'shadow:analyst_volatility',
        'shadow:analyst_news', 'shadow:entry_timer', 'shadow:timemachine', 'shadow:analyst_context_score', 'shadow:synthesis']
    for kwargs in ({}, {'directional_enabled': False}, {'directional_enabled': False, 'numeric_directional_enabled': False}):
        team = build_team(client, 'fake', profile='forex_v1', **kwargs)
        assert len(team) == 11 and set(a.name for a in team) == set(AGENT_IDS)
        assert not any(isinstance(a, (DirectionalAgent, ShadowAgent)) for a in team)
    assert client.calls == []


def test_optin_numeric_and_llm_directional_after_unwrap_role_knowledge_preserved():
    """Test with numeric_directional_enabled=True (explicit opt-in)."""
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1', directional_enabled=True, numeric_directional_enabled=True)
    assert len(team) == 11 and set(a.name for a in team) == set(AGENT_IDS)
    # 6 LLM DirectionalAgents
    assert {a.name for a in team if isinstance(a, DirectionalAgent)} == LLM
    # 2 NumericDirectionalAgents
    assert {a.name for a in team if isinstance(a, NumericDirectionalAgent)} == NUMERIC_DIRECTIONAL
    # Other 3 numeric agents unwrapped, no analyze_direction
    for a in team:
        assert a.shadow is False and a.role_knowledge == get_role_knowledge(a.name)
        if a.name in OTHER_NUMERIC:
            assert not hasattr(a, 'analyze_direction')
        elif a.name in NUMERIC_DIRECTIONAL:
            assert not isinstance(a.inner, ShadowAgent) and a.inner.name == a.name
            assert a.inner.role_knowledge == a.role_knowledge
        else:  # LLM DirectionalAgents
            assert not isinstance(a.inner, ShadowAgent) and a.inner.name == a.name
            assert a.inner.role_knowledge == a.role_knowledge
            assert 'approve' not in a.system_prompt.lower() and 'shadow' not in a.system_prompt.lower()
    assert client.calls == []


def test_directional_only_no_numeric_wrap():
    """directional_enabled=True without numeric_directional_enabled=True should NOT wrap numeric agents."""
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1', directional_enabled=True, numeric_directional_enabled=False)
    assert len(team) == 11 and set(a.name for a in team) == set(AGENT_IDS)
    # 6 LLM DirectionalAgents
    assert {a.name for a in team if isinstance(a, DirectionalAgent)} == LLM
    # NO NumericDirectionalAgents
    assert {a.name for a in team if isinstance(a, NumericDirectionalAgent)} == set()
    # All numeric agents are unwrapped plain agents (no analyze_direction)
    for a in team:
        if a.name in NUMERIC:
            assert not hasattr(a, 'analyze_direction')
            assert not isinstance(a, NumericDirectionalAgent)
    assert client.calls == []


@pytest.mark.parametrize('value', [None, 0, 1, 'true', {}, []])
def test_strict_flag(value):
    with pytest.raises(ValueError):
        build_team(FakeLlmClient(), 'fake', profile='forex_v1', directional_enabled=value, numeric_directional_enabled=False)


@pytest.mark.parametrize('value', [None, 0, 1, 'true', {}, []])
def test_numeric_strict_flag(value):
    """numeric_directional_enabled must be strict bool."""
    with pytest.raises(ValueError):
        build_team(FakeLlmClient(), 'fake', profile='forex_v1', directional_enabled=False, numeric_directional_enabled=value)


def test_numeric_requires_directional():
    """numeric_directional_enabled=True requires directional_enabled=True."""
    with pytest.raises(ValueError, match='numeric_directional_enabled requires directional_enabled=True'):
        build_team(FakeLlmClient(), 'fake', profile='forex_v1', directional_enabled=False, numeric_directional_enabled=True)


def test_numeric_requires_forex_v1():
    """numeric_directional_enabled=True requires profile=forex_v1."""
    with pytest.raises(ValueError, match='numeric_directional_enabled requires profile=forex_v1'):
        build_team(FakeLlmClient(), 'fake', profile='legacy', directional_enabled=True, numeric_directional_enabled=True)


def test_cannot_enable_legacy():
    with pytest.raises(ValueError):
        build_team(FakeLlmClient(), 'fake', directional_enabled=True)


@pytest.mark.asyncio
async def test_numeric_analyze_direction_missing_and_not_applicable():
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1', directional_enabled=True, numeric_directional_enabled=True)
    # analyst_technical: missing indicators -> unavailable/missing
    tech = next(a for a in team if a.name == 'analyst_technical')
    view = await tech.analyze_direction(None, {'symbol': 'frxEURUSD', 'duration_s': 900})
    assert view['status'] == 'unavailable' and view['reason_code'] == 'missing'
    # analyst_volatility: missing indicators/close/regime -> unavailable/missing
    vol = next(a for a in team if a.name == 'analyst_volatility')
    view = await vol.analyze_direction(None, {'symbol': 'frxEURUSD', 'duration_s': 900})
    assert view['status'] == 'unavailable' and view['reason_code'] == 'missing'
    # With invalid indicators -> not_applicable (returns None from direction_fn)
    view = await tech.analyze_direction(None, {'symbol': 'frxEURUSD', 'duration_s': 900, 'indicators': {'ema_20': 1, 'ema_50': 2}})
    assert view['status'] == 'unavailable' and view['reason_code'] == 'not_applicable'
    # Volatility com inputs validos (filter only) -> abstain
    # (v22t, assistente item 4; pre-aprovado decisão registrada)
    view = await vol.analyze_direction(None, {'symbol': 'frxEURUSD', 'duration_s': 900, 'indicators': {'atr_14': 0.001}, 'close': 1.1, 'regime': 'normal'})
    assert view['status'] == 'unavailable' and view['reason_code'] == 'esperar'
    assert client.calls == []


@pytest.mark.asyncio
async def test_legacy_analyze_delegates_stable():
    """Wrapped agents (LLM + numeric directional) delegate analyze() to inner unchanged."""
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1', directional_enabled=True, numeric_directional_enabled=True)
    from types import SimpleNamespace
    sentinel = object()
    context = {'symbol': 'frxEURUSD', 'duration_s': 900, 'indicators': {}}
    for a in team:
        if a.name not in WRAPPED_AGENTS:
            continue  # other numeric agents have no .inner
        async def legacy(candidate, ctx, inner_name=a.name):
            assert candidate is sentinel and ctx is context
            return SimpleNamespace(agent_name=inner_name, approve=True, confidence=0.5, rationale='legacy')
        a.inner.analyze = legacy
        result = await a.analyze(sentinel, context)
        assert result.agent_name == a.name and result.approve is True

