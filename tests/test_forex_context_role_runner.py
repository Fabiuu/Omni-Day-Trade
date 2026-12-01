import json
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
from engine.orchestrator import Orchestrator
from engine.data.ff_calendar import FF_CALENDAR_URL
from test_forex_run_cycle_gate import enabled


@pytest.mark.parametrize('args', [dict(forex_context_roles_enabled=1),
    dict(forex_context_roles_enabled=True), dict(forex_atlas_max_adjustment=True),
    dict(forex_atlas_max_adjustment=0.06)])
def test_role_configuration_fail_closed(args):
    with pytest.raises(ValueError):
        Orchestrator(**args)


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['blocked', 'clear', 'broken'])
async def test_runner_roles_guard_and_confidence_never_execute(mode):
    orch, client, fake = enabled()
    for agent in orch.agents:
        if hasattr(agent, 'memory_enabled'):
            agent.memory_enabled = False
    now = 1795089600
    orch.clock = lambda: datetime.fromtimestamp(now, timezone.utc)
    orch.forex_monotonic = lambda: 100
    orch.forex_context_roles_enabled = True
    orch.forex_atlas_max_adjustment = 0.05
    event = dict(title='CPI', currency='USD', impact='High', forecast='2', previous='1',
                 sourceURL=FF_CALENDAR_URL, source='forex_factory',
                 epoch=now if mode == 'blocked' else now-1801)
    usd = {'available': True, 'label': 'PROXY', 'return': 0.01,
           'as_of_epoch': now, 'previous_epoch': now-60}
    def provider(symbol):
        assert symbol == 'frxEURUSD'
        if mode == 'broken':
            raise RuntimeError('fixture')
        return dict(events=[event], broker_market_open=True, usd_context=usd, max_age_s=120)
    orch.forex_context_role_provider = provider
    orch.select_forex_votes = lambda *a, **k: SimpleNamespace(result='CALL')
    await orch.run_cycle()
    rows = orch.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'").fetchall()
    result = json.loads(rows[-1][0])
    if mode == 'clear':
        assert len(client.calls) == 6
        assert result['reason'] == 'CALL'
        assert result['consolidated_confidence_before'] == pytest.approx(0.5)
        assert result['consolidated_confidence'] == pytest.approx(0.45)
        assert result['atlas_adjustment'] == pytest.approx(-0.05)
        assert result['confidence_calibrated'] is False
    else:
        assert client.calls == []
        assert result['reason'] == ('tokei_blocked' if mode == 'blocked' else 'context_roles_unavailable')
    assert result['execution_allowed'] is False
    assert fake.buy.call_count == 0
    assert orch.executor.execute.await_count == 0
