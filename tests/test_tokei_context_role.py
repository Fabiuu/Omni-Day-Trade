import pytest
from datetime import datetime
from engine.agents.forex_context_roles import tokei_context
from engine.data.ff_calendar import FF_CALENDAR_URL

EVENT_EPOCH = datetime.fromisoformat('2026-11-19T12:00:00+00:00').timestamp()


@pytest.fixture
def base_event():
    return {
        'title': 'CPI',
        'currency': 'USD',
        'impact': 'High',
        'forecast': '2',
        'previous': '1',
        'sourceURL': FF_CALENDAR_URL,
        'source': 'forex_factory',
        'epoch': EVENT_EPOCH,
    }


@pytest.mark.parametrize(
    "offset,currency,impact,broker,events_missing,enabled,expected_block,expected_reason",
    [
        (-901, 'USD', 'High', True, False, True, False, 'clear'),
        (-900, 'USD', 'High', True, False, True, True, 'high_impact_news'),
        (-1, 'USD', 'High', True, False, True, True, 'high_impact_news'),
        (0, 'USD', 'High', True, False, True, True, 'high_impact_news'),
        (1800, 'USD', 'High', True, False, True, True, 'high_impact_news'),
        (1801, 'USD', 'High', True, False, True, False, 'clear'),
        (0, 'JPY', 'High', True, False, True, False, 'clear'),
        (0, 'USD', 'Medium', True, False, True, False, 'clear'),
        (0, 'USD', 'High', False, False, True, True, 'market_closed'),
        (0, 'USD', 'High', None, False, True, True, 'broker_unknown'),
        (0, 'USD', 'High', 1, False, True, True, 'inconclusive'),
        (0, 'USD', 'High', True, True, True, True, 'calendar_unknown'),
        (0, 'USD', 'High', True, True, False, False, 'disabled'),
    ],
)
def test_tokei_context_role(
    base_event,
    offset,
    currency,
    impact,
    broker,
    events_missing,
    enabled,
    expected_block,
    expected_reason,
):
    event = base_event.copy()
    event['currency'] = currency
    event['impact'] = impact

    events = None if events_missing else [event]

    result = tokei_context(
        enabled=enabled,
        events=events,
        symbol='frxEURUSD',
        as_of_epoch=EVENT_EPOCH + offset,
        broker_market_open=broker,
        before_min=15,
        after_min=30,
    )

    assert result['direction'] is None
    assert result['role'] == 'guard'
    assert result['calibrated'] is False
    assert result['block_new_entries'] is expected_block
    assert result['reason_code'] == expected_reason
