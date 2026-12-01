"""Tests for NumericDirectionalAgent contract."""
from types import SimpleNamespace
import pytest
from engine.agents.base import NumericDirectionalAgent

NUMERIC_IDS = ('analyst_technical', 'analyst_volatility', 'entry_timer', 'timemachine', 'analyst_context_score')
LEGACY_IDS = ('analyst_news', 'synthesis', 'favor', 'contra', 'multiround_debate', 'risk_debate')


def make_agent(name, fn=lambda c, ctx: dict(direction='CALL', confidence=0.7, rationale='fixture')):
    return NumericDirectionalAgent(SimpleNamespace(name=name), fn, source_keys=('indicators',))


@pytest.mark.parametrize('name', NUMERIC_IDS)
def test_constructor_accepts_numeric_roles(name):
    agent = make_agent(name)
    assert agent.name == name and agent.shadow is False


@pytest.mark.parametrize('name', LEGACY_IDS)
def test_constructor_rejects_legacy_roles(name):
    with pytest.raises(ValueError, match='numeric directional role not enabled'):
        make_agent(name)


def test_constructor_rejects_non_callable():
    with pytest.raises(ValueError, match='direction_fn must be callable'):
        NumericDirectionalAgent(SimpleNamespace(name='analyst_technical'), 'x', source_keys=('x',))


def test_constructor_rejects_coroutine_function():
    async def coro(c, ctx): pass
    with pytest.raises(ValueError, match='direction_fn must not be a coroutine function'):
        NumericDirectionalAgent(SimpleNamespace(name='analyst_technical'), coro, source_keys=('x',))


@pytest.mark.parametrize('keys', [(), ('x', 'x'), ('',), (1,), (None,)])
def test_constructor_rejects_bad_source_keys(keys):
    with pytest.raises(ValueError, match='explicit unique source keys required'):
        NumericDirectionalAgent(SimpleNamespace(name='analyst_technical'), lambda c, ctx: {}, source_keys=keys)


def test_constructor_rejects_missing_name_attr():
    with pytest.raises(ValueError, match='numeric directional role not enabled'):
        NumericDirectionalAgent(SimpleNamespace(), lambda c, ctx: {}, source_keys=('x',))


def test_constructor_rejects_invalid_name_attr():
    with pytest.raises(ValueError, match='numeric directional role not enabled'):
        NumericDirectionalAgent(SimpleNamespace(name=123), lambda c, ctx: {}, source_keys=('x',))


@pytest.mark.parametrize('value', [None, '', [], {}, ()])
@pytest.mark.asyncio
async def test_missing_source_returns_unavailable(value):
    agent = make_agent('analyst_technical')
    view = await agent.analyze_direction(None, dict(indicators=value))
    assert view == dict(status='unavailable', direction=None, confidence=None, rationale='', reason_code='missing')


@pytest.mark.parametrize('context', [None, 'not dict', 123, [], object()])
@pytest.mark.asyncio
async def test_non_dict_context_returns_invalid(context):
    agent = make_agent('analyst_technical')
    view = await agent.analyze_direction(None, context)
    assert view['status'] == 'unavailable' and view['reason_code'] == 'invalid_response'


@pytest.mark.asyncio
async def test_call_put_directions():
    for d in ('CALL', 'PUT'):
        agent = make_agent('analyst_technical', lambda c, ctx: dict(direction=d, confidence=0.5, rationale='ok'))
        view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
        assert view == dict(status='available', direction=d, confidence=0.5, rationale='ok', reason_code=d.lower())


@pytest.mark.asyncio
async def test_none_result_returns_not_applicable():
    agent = make_agent('analyst_technical', lambda c, ctx: None)
    view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
    assert view == dict(status='unavailable', direction=None, confidence=None, rationale='', reason_code='not_applicable')


@pytest.mark.asyncio
async def test_legacy_analyze_delegates_to_inner():
    class Inner:
        name = 'analyst_technical'
        async def analyze(self, c, ctx):
            return SimpleNamespace(agent_name='inner', approve=True, confidence=0.5, rationale='legacy')

    agent = NumericDirectionalAgent(Inner(), lambda c, ctx: {}, source_keys=('indicators',))
    result = await agent.analyze(None, dict(legacy='data'))
    assert result.agent_name == 'inner' and result.approve is True


@pytest.mark.asyncio
async def test_awaitable_result_closed_and_rejected():
    agent = make_agent('analyst_technical', lambda c, ctx: (lambda: (yield from []))())
    view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
    assert view['status'] == 'unavailable' and view['reason_code'] == 'invalid_response'


@pytest.mark.parametrize('bad', [
    dict(direction='WAIT', confidence=0.5, rationale='bad'),
    dict(direction='CALL', confidence=True, rationale='bool'),
    dict(direction='CALL', confidence=float('nan'), rationale='nan'),
    dict(direction='CALL', confidence=-0.1, rationale='neg'),
    dict(direction='CALL', confidence=1.1, rationale='over'),
    dict(direction='CALL', confidence=0.5, rationale='x' * 501),
    'not a dict',
])
@pytest.mark.asyncio
async def test_invalid_response_rejected(bad):
    agent = make_agent('analyst_technical', lambda c, ctx: bad)
    view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
    assert view['status'] == 'unavailable' and view['reason_code'] == 'invalid_response'


@pytest.mark.asyncio
async def test_exception_in_direction_fn_returns_invalid():
    agent = make_agent('analyst_technical', lambda c, ctx: (_ for _ in ()).throw(RuntimeError('boom')))
    view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
    assert view['status'] == 'unavailable' and view['reason_code'] == 'invalid_response'

@pytest.mark.asyncio
async def test_sync_fn_returns_coroutine_is_closed_and_rejected():
    """Sync direction_fn returning a coroutine must be closed and yield invalid_response."""
    import inspect
    async def coro_fn(c, ctx):
        return dict(direction='CALL', confidence=0.7, rationale='coro')
    # Create the coroutine object once
    co = coro_fn(None, {})
    assert inspect.iscoroutine(co)
    # Sync lambda returning the *same* coroutine object
    agent = make_agent('analyst_technical', lambda c, ctx: co)
    view = await agent.analyze_direction(None, dict(indicators={'x': 1}))
    assert view['status'] == 'unavailable'
    assert view['reason_code'] == 'invalid_response'
    # Coroutine must have been closed by the agent
    assert inspect.getcoroutinestate(co) == inspect.CORO_CLOSED


@pytest.mark.asyncio
async def test_projection_captures_only_declared_sources():
    """Projection includes only declared source keys plus symbol/duration; no memory, secrets, client, model; inner.analyze not called."""
    from types import SimpleNamespace
    captured = {}
    inner_called = {'flag': False}
    class Inner:
        name = 'analyst_technical'
        async def analyze(self, c, ctx):
            inner_called['flag'] = True
            return SimpleNamespace(agent_name='inner', approve=True, confidence=0.5, rationale='legacy')
    # direction_fn captures the projected dict for inspection
    def capture_fn(candidate, projected):
        captured['projected'] = projected
        return dict(direction='CALL', confidence=0.6, rationale='ok')
    inner = Inner()
    agent = NumericDirectionalAgent(inner, capture_fn, source_keys=('indicators', 'regime'))
    # Context with declared keys, allowed extras, and forbidden extras
    context = dict(
        indicators={'rsi': 55},
        regime='trending',
        symbol='frxEURUSD',
        duration_s=900,
        memory_package={'secret': 'exclude-me'},
        api_key='EXCLUDEME',
        client='fake-client',
        model='fake-model',
        extra_field='noise',
    )
    view = await agent.analyze_direction(None, context)
    # Verify result is available
    assert view['status'] == 'available'
    assert view['direction'] == 'CALL'
    # Verify projection captured exactly the allowed keys
    proj = captured['projected']
    assert set(proj.keys()) == {'indicators', 'regime', 'symbol', 'duration_s'}
    assert proj['indicators'] == {'rsi': 55}
    assert proj['regime'] == 'trending'
    assert proj['symbol'] == 'frxEURUSD'
    assert proj['duration_s'] == 900
    # Forbidden keys must be absent
    assert 'memory_package' not in proj
    assert 'api_key' not in proj
    assert 'client' not in proj
    assert 'model' not in proj
    assert 'extra_field' not in proj
    # inner.analyze must NOT have been called
    assert inner_called['flag'] is False
    # agent has no client/model attributes (numeric agent)
    assert not hasattr(agent, 'client')
    assert not hasattr(agent, 'model')
