"""Tests for evaluate_official_demo_gate — unknown high-impact calendar blocks scope."""

import pytest
from datetime import date, datetime, time, timezone, timedelta
from zoneinfo import ZoneInfo

from engine.data.official_calendar_gate import evaluate_official_demo_gate


UTC = timezone.utc
NY_TZ = ZoneInfo("America/New_York")
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _make_healthy_ecb_event():
    """Create a healthy ECB event on 2026-01-01 (far outside test windows)."""
    start_utc = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    epoch = int(start_utc.timestamp())
    return {
        "source": "ECB",
        "currency": "EUR",
        "url": "http://ecb",
        "title": "ECB Rate Decision",
        "epoch": epoch,
        "start_utc": start_utc,
        "date_start": start_utc.astimezone(BERLIN_TZ).date(),
        "date_end": start_utc.astimezone(BERLIN_TZ).date(),
        "impact": 0,  # Low impact, valid
    }


def _make_healthy_bea_event():
    """Create a healthy BEA event on 2026-01-01 (far outside test windows)."""
    start_utc = datetime(2026, 1, 1, 13, 30, tzinfo=UTC)
    epoch = int(start_utc.timestamp())
    return {
        "source": "BEA",
        "currency": "USD",
        "url": "http://bea",
        "title": "GDP Release",
        "epoch": epoch,
        "start_utc": start_utc,
        "date_start": start_utc.astimezone(NY_TZ).date(),
        "date_end": start_utc.astimezone(NY_TZ).date(),
        "impact": 0,  # Low impact, valid
    }


def _make_fomc_unknown_event(impact: int, date_start: date, date_end: date):
    """Create an FOMC unknown-time event (start_utc=None, epoch=None)."""
    return {
        "source": "FOMC",
        "currency": "USD",
        "url": "http://fomc",
        "title": "FOMC Meeting",
        "epoch": None,
        "start_utc": None,
        "date_start": date_start,
        "date_end": date_end,
        "impact": impact,
    }


@pytest.mark.parametrize("event_day", [
    date(2026, 1, 28),   # Winter (EST, UTC-5) - 24h day
    date(2026, 3, 8),    # Spring DST transition - 23h day (clocks forward)
    date(2026, 11, 1),   # Fall DST transition - 25h day (clocks back)
])
def test_unknown_high_impact_blocks_only_source_local_day_and_currency(event_day):
    """Unknown high-impact (impact=3) blocks only on source local day and relevant currency across NY DST days."""

    # Build healthy known events (ECB + BEA) on 2026-01-01, far outside test windows
    healthy_ecb = _make_healthy_ecb_event()
    healthy_bea = _make_healthy_bea_event()

    # Build FOMC unknown high-impact event on the parameterized NY local date
    fomc_unknown_high = _make_fomc_unknown_event(
        impact=3,
        date_start=event_day,
        date_end=event_day,
    )

    # Build FOMC unknown low-impact event (impact=0) on same day for control
    fomc_unknown_low = _make_fomc_unknown_event(
        impact=0,
        date_start=event_day,
        date_end=event_day,
    )

    # Input events_by_source for high-impact case
    events_by_source_high = {
        "ECB": [healthy_ecb],
        "FOMC": [fomc_unknown_high],
        "BEA": [healthy_bea],
    }

    # Input events_by_source for low-impact case
    events_by_source_low = {
        "ECB": [healthy_ecb],
        "FOMC": [fomc_unknown_low],
        "BEA": [healthy_bea],
    }

    # Deep copies to verify no mutation
    import copy
    events_by_source_high_orig = copy.deepcopy(events_by_source_high)
    events_by_source_low_orig = copy.deepcopy(events_by_source_low)

    # Construct NY local midnight bounds for the event day
    # Start of day: midnight in NY on event_day
    ny_day_start = datetime.combine(event_day, time.min, tzinfo=NY_TZ)
    # End of day: midnight in NY on event_day + 1 day (NOT UTC + 24h)
    ny_day_end = datetime.combine(event_day + timedelta(days=1), time.min, tzinfo=NY_TZ)

    # Convert bounds to UTC
    utc_day_start = ny_day_start.astimezone(UTC)
    utc_day_end = ny_day_end.astimezone(UTC)

    # Optional: verify DST day durations
    day_duration_hours = (utc_day_end - utc_day_start).total_seconds() / 3600
    if event_day == date(2026, 3, 8):
        # Spring forward: 23 hours
        assert day_duration_hours == 23, f"March 8 should be 23h, got {day_duration_hours}h"
    elif event_day == date(2026, 11, 1):
        # Fall back: 25 hours
        assert day_duration_hours == 25, f"November 1 should be 25h, got {day_duration_hours}h"
    else:
        # Winter: 24 hours
        assert day_duration_hours == 24, f"Winter day should be 24h, got {day_duration_hours}h"

    # 4 instants to test: before start (-1µs), start, end (-1µs), end
    test_instants = [
        (utc_day_start - timedelta(microseconds=1), False, "before_start"),
        (utc_day_start, True, "at_start"),
        (utc_day_end - timedelta(microseconds=1), True, "before_end"),
        (utc_day_end, False, "at_end"),
    ]

    for now_utc, expected_blocked, instant_desc in test_instants:
        # Compute expected NY local date for this instant
        ny_now = now_utc.astimezone(NY_TZ)
        expected_ny_date = ny_now.date()

        # EURUSD: USD in pair -> FOMC relevant -> should block on event day
        result_eurusd = evaluate_official_demo_gate("EURUSD", now_utc, events_by_source_high)
        assert result_eurusd["block_new_entries"] == expected_blocked, (
            f"EURUSD {event_day} {instant_desc}: expected blocked={expected_blocked}"
        )
        assert result_eurusd["status"] == ("blocked" if expected_blocked else "clear"), (
            f"EURUSD {event_day} {instant_desc}: status mismatch"
        )

        if expected_blocked:
            # Verify reason is unknown_time_high_impact from FOMC
            codes = [r["code"] for r in result_eurusd["reasons"]]
            assert "unknown_time_high_impact" in codes, (
                f"EURUSD {event_day} {instant_desc}: missing unknown_time_high_impact reason"
            )
            fomc_reasons = [
                r for r in result_eurusd["reasons"]
                if r["code"] == "unknown_time_high_impact" and r["source"] == "FOMC"
            ]
            assert len(fomc_reasons) == 1, (
                f"EURUSD {event_day} {instant_desc}: exactly one FOMC unknown_time_high_impact reason"
            )
            assert fomc_reasons[0]["currency"] == "USD", (
                f"EURUSD {event_day} {instant_desc}: currency should be USD"
            )
            assert fomc_reasons[0]["title"] == "FOMC Meeting", (
                f"EURUSD {event_day} {instant_desc}: title mismatch"
            )
            assert fomc_reasons[0]["date_start"] == event_day.isoformat(), (
                f"EURUSD {event_day} {instant_desc}: date_start mismatch"
            )
            assert fomc_reasons[0]["date_end"] == event_day.isoformat(), (
                f"EURUSD {event_day} {instant_desc}: date_end mismatch"
            )
            assert fomc_reasons[0]["source_local_date"] == expected_ny_date.isoformat(), (
                f"EURUSD {event_day} {instant_desc}: source_local_date mismatch"
            )

        # EURGBP: no USD in pair -> FOMC irrelevant -> must clear EVERY case
        result_eurgbp = evaluate_official_demo_gate("EURGBP", now_utc, events_by_source_high)
        assert result_eurgbp["block_new_entries"] is False, (
            f"EURGBP {event_day} {instant_desc}: must always clear (USD not relevant)"
        )
        assert result_eurgbp["status"] == "clear", (
            f"EURGBP {event_day} {instant_desc}: status must be clear"
        )
        codes_eurgbp = [r["code"] for r in result_eurgbp["reasons"]]
        assert "unknown_time_high_impact" not in codes_eurgbp, (
            f"EURGBP {event_day} {instant_desc}: must not have FOMC unknown block"
        )

    # Test low-impact (impact=0) unknown event on same day - should NEVER block
    # Use mid-day on event day in NY (convert to UTC)
    ny_midday = datetime.combine(event_day, time(12, 0), tzinfo=NY_TZ)
    utc_midday = ny_midday.astimezone(UTC)
    result_low = evaluate_official_demo_gate("EURUSD", utc_midday, events_by_source_low)
    assert result_low["block_new_entries"] is False, (
        f"Low impact (0) unknown event on {event_day} must not block"
    )
    assert result_low["status"] == "clear", (
        f"Low impact unknown event on {event_day} must clear"
    )
    codes_low = [r["code"] for r in result_low["reasons"]]
    assert "unknown_time_high_impact" not in codes_low, (
        f"Low impact on {event_day} must not produce unknown_time_high_impact reason"
    )

    # Verify no mutation of input events_by_source
    assert events_by_source_high == events_by_source_high_orig, (
        "Input events_by_source_high must not be mutated"
    )
    assert events_by_source_low == events_by_source_low_orig, (
        "Input events_by_source_low must not be mutated"
    )
    # Also verify nested event dicts not mutated
    assert events_by_source_high["FOMC"][0] == events_by_source_high_orig["FOMC"][0], (
        "FOMC event must not be mutated"
    )
    assert events_by_source_low["FOMC"][0] == events_by_source_low_orig["FOMC"][0], (
        "FOMC event must not be mutated"
    )
    assert events_by_source_high["ECB"][0] == events_by_source_high_orig["ECB"][0], (
        "ECB event must not be mutated"
    )
    assert events_by_source_high["BEA"][0] == events_by_source_high_orig["BEA"][0], (
        "BEA event must not be mutated"
    )
