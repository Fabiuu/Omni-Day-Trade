"""Tests for Azathoth (forex_monte_carlo_vote) team opt-in."""
import copy
import pytest
from engine.agents.base import NumericDirectionalAgent
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.orchestrator import Orchestrator
from engine.models import Candidate, Direction, SignalSet
from test_directional_selection import S


LLM = {'analyst_news', 'synthesis', 'favor', 'contra', 'multiround_debate', 'risk_debate'}
NUMERIC = set(AGENT_IDS) - LLM
# frente 1: os 4 numericos votam (tecnico, volatilidade,
# entry_timer, contexto); timemachine entra com azathoth.
NUMERIC_DIRECTIONAL = {'analyst_technical', 'analyst_volatility',
                       'entry_timer', 'analyst_context_score'}
OTHER_NUMERIC = NUMERIC - NUMERIC_DIRECTIONAL
WRAPPED_AGENTS = LLM | NUMERIC_DIRECTIONAL  # agents that have .inner


def test_default_azathoth_off():
    """Default azathoth_directional_enabled=False keeps 2 numeric directionals only."""
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, numeric_directional_enabled=True,
                      azathoth_directional_enabled=False)
    assert len(team) == 11 and set(a.name for a in team) == set(AGENT_IDS)
    # 2 NumericDirectionalAgents (technical, volatility)
    numeric_dir = {a.name for a in team if isinstance(a, NumericDirectionalAgent)}
    assert numeric_dir == NUMERIC_DIRECTIONAL
    # timemachine is plain unwrapped
    tm = next(a for a in team if a.name == 'timemachine')
    assert not isinstance(tm, NumericDirectionalAgent)
    assert not hasattr(tm, 'analyze_direction')
    assert client.calls == []


def test_azathoth_enabled_adds_third_numeric():
    """azathoth_directional_enabled=True adds timemachine as 3rd numeric directional."""
    client = FakeLlmClient()
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, numeric_directional_enabled=True,
                      azathoth_directional_enabled=True)
    assert len(team) == 11 and set(a.name for a in team) == set(AGENT_IDS)
    # 3 NumericDirectionalAgents (technical, volatility, timemachine)
    numeric_dir = {a.name for a in team if isinstance(a, NumericDirectionalAgent)}
    assert numeric_dir == NUMERIC_DIRECTIONAL | {'timemachine'}
    # timemachine wrapped with correct source_keys
    tm = next(a for a in team if a.name == 'timemachine')
    assert isinstance(tm, NumericDirectionalAgent)
    assert tm.source_keys == ('returns', 'duration_s', 'granularity_s', 'gross_payout')
    assert client.calls == []


@pytest.mark.parametrize('value', [None, 0, 1, 'true', {}, []])
def test_azathoth_strict_bool(value):
    """azathoth_directional_enabled must be strict bool."""
    with pytest.raises(ValueError, match='azathoth_directional_enabled must be bool'):
        build_team(FakeLlmClient(), 'fake', profile='forex_v1',
                   directional_enabled=True, numeric_directional_enabled=True,
                   azathoth_directional_enabled=value)


def test_azathoth_requires_numeric_directional():
    """azathoth_directional_enabled=True requires numeric_directional_enabled=True."""
    with pytest.raises(ValueError, match='azathoth_directional_enabled requires numeric_directional_enabled=True'):
        build_team(FakeLlmClient(), 'fake', profile='forex_v1',
                   directional_enabled=True, numeric_directional_enabled=False,
                   azathoth_directional_enabled=True)


def test_azathoth_requires_forex_v1():
    """azathoth_directional_enabled=True requires profile=forex_v1 (via numeric)."""
    with pytest.raises(ValueError, match='numeric_directional_enabled requires profile=forex_v1'):
        build_team(FakeLlmClient(), 'fake', profile='legacy',
                   directional_enabled=True, numeric_directional_enabled=True,
                   azathoth_directional_enabled=True)


def _make_candidate():
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=Direction.CALL,
        payout=0.9,
        duration_s=900,
    )


def _build_contexts(team, azathoth=False):
    """Build contexts from agent.source_keys for each wrapper."""
    contexts = {}
    for a in team:
        if not hasattr(a, 'source_keys'):
            continue
        ctx = {}
        for k in a.source_keys:
            if k == 'indicators':
                ctx[k] = {'ema_20': 1.1, 'ema_50': 1.0, 'macd_hist': 0.01, 'adx_14': 30.0, 'rsi_14': 55.0}
            elif k == 'close':
                ctx[k] = 1.1
            elif k == 'regime':
                ctx[k] = 'normal'
            elif k == 'forex_news_packet':
                ctx[k] = ['fixture-news']
            elif k == 'specialist_votes':
                ctx[k] = []
            elif k == 'synthesis_vote':
                ctx[k] = {'agent': 'synthesis', 'status': 'available', 'action': 'CALL', 'confidence': 0.9, 'rationale': 'fixture'}
            elif k == 'returns':
                # 30 positive returns ~ 0.001 each, sum over 15 steps ~ 0.015 > 0 => CALL
                ctx[k] = [0.001] * 30
            elif k == 'duration_s':
                ctx[k] = 900
            elif k == 'granularity_s':
                ctx[k] = 60
            elif k == 'gross_payout':
                ctx[k] = 1.9  # breakeven = 1/1.9 ≈ 0.526, threshold = 0.556
            else:
                ctx[k] = ['fixture-source']
        contexts[a.name] = ctx
    return contexts


@pytest.mark.asyncio
async def test_azathoth_integration_produces_9_records():
    """Integration: collect_forex_votes with Azathoth produces 11 records (frente 1: os 11 votam)."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        azathoth_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team, azathoth=True)
    candidate = _make_candidate()

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # 6 LLM + 5 numericos = 11 records
    assert len(result['records']) == 11  # frente 1: os 11 votam
    # frente 1: rationales dos votos e dos ESPERAR auditaveis
    assert len(result['rationales']) == 10

    # Kairo (analyst_technical) available with CALL
    kairo = result['records']['analyst_technical']
    assert kairo['status'] == 'available'
    assert kairo['action'] == 'CALL'
    assert kairo['confidence'] > 0

    # Raiden (analyst_volatility) not_applicable (filter only)
    raiden = result['records']['analyst_volatility']
    assert raiden['status'] == 'unavailable'
    assert raiden['reason_code'] == 'not_applicable'

    # Azathoth (timemachine) available with explicit CALL
    azathoth = result['records']['timemachine']
    assert azathoth['status'] == 'available'
    assert azathoth['action'] == 'CALL'
    assert azathoth['confidence'] is not None
    assert 0 <= azathoth['confidence'] <= 0.9
    assert 'MC:' in result['rationales']['timemachine'] and 'pwin=' in result['rationales']['timemachine']

    # frente 1: entry_timer vota; contexto ESPERAR (regime normal)
    envelope = result['envelope']
    by_id = {a.id: a for a in envelope.agents}
    assert by_id['entry_timer'].status == 'available'
    assert by_id['analyst_context_score'].reason_code == 'esperar'

    # Only 6 LLM calls made
    assert len(client.calls) == 6

    # Verify synthesis prompt includes numeric agents' results
    import json
    synthesis_call = client.calls[3]  # 4th call is synthesis
    user_prompt = synthesis_call[1]
    specialist_votes = json.loads(user_prompt.rsplit('\n', 1)[1])['specialist_votes']
    # Verify Kairo available with CALL
    kairo_vote = next(v for v in specialist_votes if v['agent'] == 'analyst_technical')
    assert kairo_vote['status'] == 'available'
    assert kairo_vote['action'] == 'CALL'
    # Verify Raiden unavailable/not_applicable
    raiden_vote = next(v for v in specialist_votes if v['agent'] == 'analyst_volatility')
    assert raiden_vote['status'] == 'unavailable'
    assert raiden_vote['reason_code'] == 'not_applicable'
    # Verify Azathoth available with CALL
    azathoth_vote = next(v for v in specialist_votes if v['agent'] == 'timemachine')
    assert azathoth_vote['status'] == 'available'
    assert azathoth_vote['action'] == 'CALL'


@pytest.mark.asyncio
async def test_missing_mc_source_returns_unavailable_missing_still_9_records():
    """Missing MC source returns unavailable/missing, still 11 records, no fabrication."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        azathoth_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team, azathoth=True)
    candidate = _make_candidate()

    # Remove returns from timemachine context
    contexts['timemachine'].pop('returns', None)

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # Still 11 records (no fabrication)
    assert len(result['records']) == 11  # frente 1: os 11 votam

    # Azathoth unavailable/missing
    azathoth = result['records']['timemachine']
    assert azathoth['status'] == 'unavailable'
    assert azathoth['reason_code'] == 'missing'

    # 6 LLM calls unchanged
    assert len(client.calls) == 6


@pytest.mark.asyncio
async def test_no_legacy_mc_call_and_context_immutable():
    """Patch inner MC.analyze async forbidden to prove wrapper not delegate; context immutable."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        azathoth_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team, azathoth=True)
    candidate = _make_candidate()

    # Store original contexts for mutation check
    original_contexts = copy.deepcopy(contexts)

    # Forbid legacy MC.analyze to prove numeric wrapper doesn't delegate
    async def forbidden(*args, **kwargs):
        raise AssertionError('legacy MC.analyze must not be called')
    
    for a in orch.agents:
        if a.name == 'timemachine' and hasattr(a, 'inner'):
            a.inner.analyze = forbidden

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # Context not mutated
    assert contexts == original_contexts

    # Azathoth still works via numeric wrapper (not legacy analyze)
    azathoth = result['records']['timemachine']
    assert azathoth['status'] == 'available'
    assert azathoth['action'] == 'CALL'

    # 6 LLM calls only
    assert len(client.calls) == 6


@pytest.mark.asyncio
async def test_candidate_opposite_does_not_flip_mc():
    """Candidate opposite doesn't flip MC (MC ignores candidate.direction)."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        azathoth_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team, azathoth=True)
    
    # Test with CALL candidate
    cand_call = _make_candidate()
    result_call = await orch.collect_forex_votes(
        cand_call,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )
    
    # Test with PUT candidate (same contexts, positive returns)
    cand_put = Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=Direction.PUT,
        payout=0.9,
        duration_s=900,
    )
    result_put = await orch.collect_forex_votes(
        cand_put,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # MC result must be identical (ignores candidate.direction)
    mc_call = result_call['records']['timemachine']
    mc_put = result_put['records']['timemachine']
    assert mc_call == mc_put
    assert mc_call['action'] == 'CALL'  # Positive returns => CALL regardless of candidate


@pytest.mark.asyncio
async def test_source_gross_payout_only_never_net():
    """Source gross_payout only (never net ambiguous payout key)."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        azathoth_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    
    # Context with legacy 'payout' key (net) instead of 'gross_payout'
    contexts = _build_contexts(team, azathoth=True)
    contexts['timemachine'].pop('gross_payout', None)
    contexts['timemachine']['payout'] = 0.9  # Legacy net payout key
    
    candidate = _make_candidate()

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # MC should be unavailable/missing (gross_payout required, not payout)
    azathoth = result['records']['timemachine']
    assert azathoth['status'] == 'unavailable'
    assert azathoth['reason_code'] == 'missing'

    # 6 LLM calls unchanged
    assert len(client.calls) == 6
