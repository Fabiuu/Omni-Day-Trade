import json
import pytest
from test_forex_vote_stages import setup
from test_directional_selection import S
from engine.data.ff_calendar import FF_CALENDAR_URL


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['disabled', 'blocked', 'clear'])
async def test_context_roles_optin_guard_and_prompts(mode):
    orch, client, contexts = setup(False, False)
    for ctx in contexts.values():
        ctx['role_readings'] = {'attack': 'forged-role-marker'}
    now = 1795089600
    event = dict(title='CPI', currency='USD', impact='High', forecast='2', previous='1',
                 sourceURL=FF_CALENDAR_URL, source='forex_factory', epoch=now)
    inputs = dict(events=[event], as_of_epoch=now if mode == 'blocked' else now+1801,
                  broker_market_open=True, usd_context=None, max_age_s=120)
    result = await orch.collect_forex_votes(None, trusted_scope=dict(S),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=contexts,
        monotonic=lambda: 100, context_roles_enabled=mode != 'disabled',
        context_role_inputs=inputs)
    assert 'entry_timer' not in result['records']
    assert 'analyst_context_score' not in result['records']
    if mode == 'blocked':
        assert result['block_new_entries'] is True
        assert client.calls == []
        assert result['records'] == {}
        assert result['role_readings']['entry_timer']['reason_code'] == 'high_impact_news'
    else:
        assert len(client.calls) == 6
        assert len(result['records']) == 6
        for _, user, _ in client.calls:
            assert 'forged-role-marker' not in user
            payload = json.loads(user.rsplit('\n', 1)[1])
            if mode == 'clear':
                readings = payload['role_readings']
                assert set(readings) == {'entry_timer', 'analyst_context_score'}
                assert all(r['direction'] is None for r in readings.values())
            else:
                assert 'role_readings' not in payload
        if mode == 'disabled':
            # contrato a3f93e8c: agent_errors sempre presente (vazio sem erro)
            # 30ec8ced (v22x37h): fase e pilha (so funcao:arquivo:linha) por agente
            assert set(result) == {'records', 'received_mono', 'rationales', 'envelope', 'agent_errors', 'agent_error_fases', 'agent_error_stacks'}
        else:
            assert result['block_new_entries'] is False
