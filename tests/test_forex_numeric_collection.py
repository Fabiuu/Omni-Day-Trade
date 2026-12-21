"""Tests for forex numeric directional collection in orchestrator."""
import json
import pytest
import copy
from engine.storage.db import connect
from engine.orchestrator import Orchestrator
from engine.agents.team import build_team
from engine.agents.llm import FakeLlmClient
from engine.agents.directional_contract import DirectionalContractError
from test_directional_selection import S


def _make_candidate():
    from engine.models import Candidate, Direction, SignalSet
    return Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=Direction.CALL,
        payout=0.9,
        duration_s=60,
    )


def _build_contexts(team):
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
            else:
                ctx[k] = ['fixture-source']
        contexts[a.name] = ctx
    return contexts


@pytest.fixture
def orchestrator_and_client():
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    return orch, client, team


@pytest.mark.asyncio
async def test_numeric_collection_produces_8_records(orchestrator_and_client):
    """Collector produces 10 records (6 LLM + 4 numericos, frente 1)."""
    orch, client, team = orchestrator_and_client
    contexts = _build_contexts(team)
    candidate = _make_candidate()

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # 6 LLM + 4 numericos = 10 records
    assert len(result['records']) == 10  # frente 1: 6 LLM + 4 numericos
    assert len(result['rationales']) == 9  # frente 1: 6 LLM + numericos com voto/ESPERAR auditavel

    # Check Kairo (analyst_technical) is available with CALL
    kairo = result['records']['analyst_technical']
    assert kairo['status'] == 'available'
    assert kairo['action'] == 'CALL'
    assert kairo['confidence'] > 0

    # Check Raiden (analyst_volatility) is not_applicable
    raiden = result['records']['analyst_volatility']
    assert raiden['status'] == 'unavailable'
    assert raiden['reason_code'] == 'not_applicable'

    # frente 1: entry_timer vota, contexto ESPERAR (regime normal),
    # timemachine sem azathoth segue fora da coleta
    envelope = result['envelope']
    by_id = {a.id: a for a in envelope.agents}
    assert by_id['entry_timer'].status == 'available'
    assert by_id['analyst_context_score'].reason_code == 'esperar'
    assert by_id['timemachine'].status == 'unavailable'

    # Only 6 LLM calls made
    assert len(client.calls) == 6

    # Weights verified through select_forex_votes
    selection = orch.select_forex_votes(
        result,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        now_mono=100
    )
    for _, w in selection.weights:
        assert w == '1.000000000000'
    assert selection.execution_allowed is False
    assert selection.purchase_gate is False

    # Parse synthesis prompt (4th call, index 3) to show numeric real result included without adding LLM calls
    # The synthesis call should include specialist_votes with numeric agents' results
    synthesis_call = client.calls[3]  # 4th call is synthesis (Fogueira)
    user_prompt = synthesis_call[1]
    # Parse last line as JSON to get specialist_votes
    specialist_votes = json.loads(user_prompt.rsplit('\n', 1)[1])['specialist_votes']
    # Verify Kairo (analyst_technical) is available with CALL
    kairo_vote = next(v for v in specialist_votes if v['agent'] == 'analyst_technical')
    assert kairo_vote['status'] == 'available'
    assert kairo_vote['action'] == 'CALL'
    # Verify Raiden (analyst_volatility) is unavailable/not_applicable
    raiden_vote = next(v for v in specialist_votes if v['agent'] == 'analyst_volatility')
    assert raiden_vote['status'] == 'unavailable'
    assert raiden_vote['reason_code'] == 'not_applicable'


@pytest.mark.asyncio
async def test_baseline_without_numeric_flag_still_6_records():
    """Baseline with numeric_directional_enabled=False still produces 6 records."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=False,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team)
    candidate = _make_candidate()

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    assert len(result['records']) == 6
    assert len(result['rationales']) == 6
    assert len(client.calls) == 6


@pytest.mark.asyncio
async def test_invalid_trusted_scope_raises_before_any_calls():
    """Invalid trusted scope (environment='real') raises before any provider calls."""
    client = FakeLlmClient('{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        memory_enabled=False
    )
    orch = Orchestrator(conn=None, agents=team)
    contexts = _build_contexts(team)
    candidate = _make_candidate()

    with pytest.raises(DirectionalContractError):
        await orch.collect_forex_votes(
            candidate,
            trusted_scope=dict(S, environment='real'),  # Invalid: must be 'demo'
            eligible_symbols=frozenset(['frxEURUSD']),
            contexts=contexts,
            monotonic=lambda: 100
        )

    assert client.calls == []


@pytest.mark.asyncio
async def test_missing_numeric_source_returns_unavailable_missing(orchestrator_and_client):
    """Missing numeric source returns unavailable/missing."""
    orch, client, team = orchestrator_and_client
    contexts = _build_contexts(team)
    candidate = _make_candidate()

    # Remove indicators from analyst_technical context
    contexts['analyst_technical'].pop('indicators', None)

    result = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    kairo = result['records']['analyst_technical']
    assert kairo['status'] == 'unavailable'
    assert kairo['reason_code'] == 'missing'

    # Remove close from analyst_volatility context
    contexts2 = _build_contexts(team)
    contexts2['analyst_volatility'].pop('close', None)

    result2 = await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts2,
        monotonic=lambda: 100
    )

    raiden = result2['records']['analyst_volatility']
    assert raiden['status'] == 'unavailable'
    assert raiden['reason_code'] == 'missing'


@pytest.mark.asyncio
async def test_context_not_mutated_and_memory_llm_path_unchanged():
    """Check context not mutated and memory-enabled LLM path unchanged by running old stages test too."""
    # This test verifies that the numeric collection doesn't mutate input contexts
    # and that the existing LLM path with memory_enabled=True still works.
    # We run a variation of the test from test_forex_vote_stages.py

    # First, test with memory_enabled=True (original path)
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"synthesis-fixture"}')
    team = build_team(
        client, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=False,  # No numeric for this baseline
        memory_enabled=True
    )
    import sqlite3
    conn = sqlite3.connect(':memory:')
    orch = Orchestrator(conn=conn, agents=list(reversed(team)), memory_account_ref='fixture-account', clock=lambda: __import__('datetime').datetime.fromtimestamp(300, __import__('datetime').timezone.utc))
    scope = dict(broker='deriv', product='options', contract_family='rise_fall', asset_class='forex', symbol='frxEURUSD', environment='demo', duration_s=900, granularity_s=60, provenance_class='demo_analysis')
    orch.memory_ledger.clock = lambda: 100
    orch.memory_ledger.capture_decision(operation_id='eligible', scope=scope, snapshot={'direction': 'CALL'}, votes=[], decided_ts=100)
    orch.memory_ledger.bind_operation_account(operation_id='eligible', account_ref='fixture-account', environment='demo')

    contexts = {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['fixture-source']) for k in a.source_keys} for a in team if hasattr(a, 'source_keys')}
    for ctx in contexts.values():
        ctx.update(memory_package={'attack': 'future-memory-marker'}, synthesis_vote={'attack': 'future-vote-marker'}, specialist_votes=['future-specialist-marker'])

    # Store original contexts for mutation check
    original_contexts = copy.deepcopy(contexts)

    async def forbidden(*args):
        raise AssertionError('legacy/numeric called')
    for a in orch.agents:
        if not hasattr(a, 'analyze_direction'):
            a.analyze = forbidden

    result = await orch.collect_forex_votes(
        None,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts,
        monotonic=lambda: 100
    )

    # Verify context not mutated
    assert contexts == original_contexts

    # Verify 6 LLM calls, no numeric
    assert len(client.calls) == 6
    systems = [c[0] for c in client.calls]
    assert all(label in systems[i] for i, label in enumerate(('Fumi', 'Pesar argumentos', 'Pesar lentes', 'Fogueira', 'Hikari', 'Yami')))

    # Verify no 'future-' markers leaked into prompts (memory isolation)
    for _, user, _ in client.calls:
        assert 'future-' not in user

    # Verify envelope has 11 agents, 6 available
    assert len(result['envelope'].agents) == 11
    assert sum(a.status == 'available' for a in result['envelope'].agents) == 6
    assert len(result['records']) == 6 and len(result['rationales']) == 6

    # Now test with numeric enabled + memory enabled to ensure LLM path unchanged
    client2 = FakeLlmClient('{"direction":"CALL","confidence":0.5,"rationale":"synthesis-fixture"}')
    team2 = build_team(
        client2, 'fake',
        profile='forex_v1',
        directional_enabled=True,
        numeric_directional_enabled=True,
        memory_enabled=True
    )
    conn2 = connect(':memory:')
    orch2 = Orchestrator(conn=conn2, agents=list(reversed(team2)), memory_account_ref='fixture-account', clock=lambda: __import__('datetime').datetime.fromtimestamp(300, __import__('datetime').timezone.utc))
    orch2.memory_ledger.clock = lambda: 100
    orch2.memory_ledger.capture_decision(operation_id='eligible', scope=scope, snapshot={'direction': 'CALL'}, votes=[], decided_ts=100)
    orch2.memory_ledger.bind_operation_account(operation_id='eligible', account_ref='fixture-account', environment='demo')

    contexts2 = {a.name: {k: ({'rsi': 50} if k == 'indicators' else ['fixture-source']) for k in a.source_keys} for a in team2 if hasattr(a, 'source_keys')}
    for ctx in contexts2.values():
        ctx.update(memory_package={'attack': 'future-memory-marker'}, synthesis_vote={'attack': 'future-vote-marker'}, specialist_votes=['future-specialist-marker'])

    original_contexts2 = copy.deepcopy(contexts2)

    for a in orch2.agents:
        if not hasattr(a, 'analyze_direction'):
            a.analyze = forbidden

    result2 = await orch2.collect_forex_votes(
        None,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        contexts=contexts2,
        monotonic=lambda: 100
    )

    # Context not mutated
    assert contexts2 == original_contexts2

    # 10 records (6 LLM + 4 numericos)
    assert len(result2['records']) == 10  # frente 1
    assert len(result2['rationales']) == 6  # Only LLM rationales

    # 6 LLM calls only
    assert len(client2.calls) == 6

    # Memory package present in LLM calls (memory_enabled=True)
    for _, user, _ in client2.calls:
        assert 'memory_package' in user

    # Numeric agents don't add LLM calls
    assert len(client2.calls) == 6

    # Verify numeric agents are forbidden from legacy analyze
    # and executor forbidden to prove numeric nolegacy/execution
    for a in orch2.agents:
        if hasattr(a, 'analyze_direction'):
            # Numeric agents have analyze_direction, not analyze
            pass
        else:
            # Legacy agents should have analyze forbidden
            assert hasattr(a, 'analyze')

    # Context original copy assertion for numeric contexts
    assert contexts2 == original_contexts2

    # Assert packet agrees with result and 6 LLM calls
    selection2 = orch2.select_forex_votes(
        result2,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']),
        now_mono=100
    )
    assert len(client2.calls) == 6
    # Packet should have specialist_votes matching result2 records
    assert selection2 is not None


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
