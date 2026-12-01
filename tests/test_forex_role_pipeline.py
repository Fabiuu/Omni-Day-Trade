import pytest
from engine.agents.forex_role_pipeline import prepare_role_readings, apply_role_confidence
from engine.data.ff_calendar import FF_CALENDAR_URL


def test_readings_are_nondirectional_and_confidence_is_separate():
    now = 1795089600
    event = dict(title='CPI', currency='USD', impact='High', forecast='2', previous='1',
                 sourceURL=FF_CALENDAR_URL, source='forex_factory', epoch=now)
    usd = {'available': True, 'label': 'PROXY', 'return': 0.01,
           'as_of_epoch': now, 'previous_epoch': now-60}
    args = dict(enabled=True, events=[event], symbol='frxEURUSD', as_of_epoch=now,
                broker_market_open=True, usd_context=usd, max_age_s=120)
    view = prepare_role_readings(**args)
    assert view['block_new_entries'] is True
    assert set(view['readings']) == {'entry_timer', 'analyst_context_score'}
    for reading in view['readings'].values():
        assert reading['direction'] is None
        assert reading['calibrated'] is False
        assert 'proposed_direction' not in reading
        assert 'confidence' not in reading
    assert view['readings']['analyst_context_score']['usd_return'] == 0.01
    assert view['readings']['analyst_context_score']['reason'] == 'context_available'
    clear = prepare_role_readings(**(args | {'as_of_epoch': now+1801}))
    assert clear['block_new_entries'] is False
    assert clear['readings']['analyst_context_score']['available'] is False
    disabled = prepare_role_readings(**(args | {'enabled': False, 'events': None, 'usd_context': None}))
    assert disabled['block_new_entries'] is False
    for reading in disabled['readings'].values():
        assert reading['enabled'] is False
    result = apply_role_confidence(enabled=True, usd_context=usd, symbol='frxEURUSD',
                                   direction='CALL', confidence=0.6, max_adjustment=0.05,
                                   as_of_epoch=now, max_age_s=120)
    assert result['adjusted_confidence'] == pytest.approx(0.55)
    assert result['direction'] is None
    assert result['proposed_direction'] == 'CALL'
    assert usd['return'] == 0.01
    assert event['epoch'] == now
