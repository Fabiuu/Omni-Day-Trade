# Testes do gate de calendario no engine: fixture Forex Factory (cache >=1h), bloqueio high-impact, liberacao fora da janela, falha segura sem cache, e disponibilidade de tzdata (requisito do engine no Windows).
import json
from zoneinfo import ZoneInfo

from engine.data.ff_calendar import parse_ff_calendar, high_impact_window
from engine.agents.forex_context_roles import tokei_context

EVENTS = [
    {"title": "CPI m/m", "country": "USD", "date": "2026-11-18T07:10:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
    {"title": "ECB Press Conference", "country": "EUR", "date": "2026-11-20T08:30:00-05:00", "impact": "High", "forecast": "", "previous": ""},
    {"title": "FOMC Member Speaks", "country": "USD", "date": "2026-11-18T07:10:00-05:00", "impact": "Low", "forecast": "", "previous": ""}
]

AS_OF_OUT = 1794999600   # 2026-11-18T11:00:00Z, FORA da janela do CPI (12:10Z com before_min=30 -> janela comeca 11:40Z)
AS_OF_IN  = 1795003500   # 2026-11-18T12:05:00Z, DENTRO da janela [11:40Z, 12:40Z]

EVENTS_JSON = json.dumps(EVENTS)


def _parsed():
    result = parse_ff_calendar(EVENTS_JSON, AS_OF_IN)
    assert result is not None
    return result


def test_tzdata_available_for_engine_windows():
    # ZoneInfo("America/New_York") loads without exception (mandatory on Windows)
    tz = ZoneInfo("America/New_York")
    assert tz is not None


def test_parse_fixture_cache():
    parsed = _parsed()
    assert isinstance(parsed, list)
    assert len(parsed) == 3
    for ev in parsed:
        assert "epoch" in ev
        assert "impact" in ev
        assert "currency" in ev
    # USD High event epoch == 1795003800 (2026-11-18T12:10:00Z = 07:10 EST)
    usd_high = [ev for ev in parsed if ev["currency"] == "USD" and ev["impact"] == "High"]
    assert len(usd_high) == 1
    assert usd_high[0]["epoch"] == 1795003800.0


def test_blocks_entry_inside_high_impact_window():
    parsed = _parsed()
    ctx = tokei_context(
        enabled=True,
        events=parsed,
        symbol="frxEURUSD",
        as_of_epoch=AS_OF_IN,
        broker_market_open=True,
        before_min=30,
        after_min=30
    )
    assert ctx["block_new_entries"] is True
    assert ctx["reason_code"] == "high_impact_news"
    assert ctx["matching_event_count"] == 1


def test_allows_entry_outside_window():
    parsed = _parsed()
    ctx = tokei_context(
        enabled=True,
        events=parsed,
        symbol="frxEURUSD",
        as_of_epoch=AS_OF_OUT,
        broker_market_open=True,
        before_min=30,
        after_min=30
    )
    assert ctx["block_new_entries"] is False
    assert ctx["reason_code"] == "clear"
    assert ctx["matching_event_count"] == 0


def test_fails_safe_when_feed_down_without_cache():
    # events=None
    ctx_none = tokei_context(
        enabled=True,
        events=None,
        symbol="frxEURUSD",
        as_of_epoch=AS_OF_IN,
        broker_market_open=True,
        before_min=30,
        after_min=30
    )
    assert ctx_none["block_new_entries"] is True
    assert ctx_none["reason_code"] == "calendar_unknown"

    # events=[]
    ctx_empty = tokei_context(
        enabled=True,
        events=[],
        symbol="frxEURUSD",
        as_of_epoch=AS_OF_IN,
        broker_market_open=True,
        before_min=30,
        after_min=30
    )
    assert ctx_empty["block_new_entries"] is True
    assert ctx_empty["reason_code"] == "calendar_unknown"

    # high_impact_window(None, ...) is None (fail-closed at data layer)
    hw = high_impact_window(None, "frxEURUSD", AS_OF_IN, before_min=30, after_min=30)
    assert hw is None


def test_stale_cache_is_not_clearance():
    parsed = _parsed()
    stale_events = []
    for ev in parsed:
        ev_copy = dict(ev)
        ev_copy["source"] = "stale_cache"
        stale_events.append(ev_copy)

    ctx = tokei_context(
        enabled=True,
        events=stale_events,
        symbol="frxEURUSD",
        as_of_epoch=AS_OF_IN,
        broker_market_open=True,
        before_min=30,
        after_min=30
    )
    assert ctx["block_new_entries"] is True
    assert ctx["reason_code"] == "calendar_unknown"


def test_invalid_payload_fail_closed():
    # not json
    assert parse_ff_calendar("not json", AS_OF_IN) is None
    # empty array
    assert parse_ff_calendar("[]", AS_OF_IN) is None
    # events outside the week (AS_OF_IN + 14 days)
    assert parse_ff_calendar(EVENTS_JSON, AS_OF_IN + 14 * 86400) is None
