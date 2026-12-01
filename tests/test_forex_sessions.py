"""Tests for engine.data.forex_sessions.forex_session_context."""

import pytest
from zoneinfo import ZoneInfoNotFoundError

from engine.data.forex_sessions import forex_session_context


@pytest.mark.parametrize("epoch", [0.5, -0.5])
def test_forex_session_context_valid_epoch(epoch):
    """Valid epoch (float) returns non-None with matching as_of_epoch without truncation."""
    result = forex_session_context(epoch)
    assert result is not None
    assert result["as_of_epoch"] == epoch


@pytest.mark.parametrize("bad", [True, None, float("nan"), float("inf"), 10**100])
def test_forex_session_context_invalid_epoch(bad):
    """Invalid epoch types/values return None."""
    assert forex_session_context(bad) is None


def test_forex_session_context_zoneinfo_unavailable(monkeypatch):
    """ZoneInfoNotFoundError for any zone returns None."""
    def failing_zoneinfo(name):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr("engine.data.forex_sessions.ZoneInfo", failing_zoneinfo)
    assert forex_session_context(0) is None


def test_forex_session_context_year_9999_overflow():
    """Epoch causing Sydney localtime overflow (year 9999) returns None."""
    # 253402300799 is near year 9999 boundary
    assert forex_session_context(253402300799) is None

from itertools import combinations
from datetime import datetime

from engine.data.forex_sessions import _SESSIONS


# Exact active-session test cases: (description, iso_timestamp_utc, expected_active_sessions, expected_overlaps, expected_london_ny)
_EXACT_SESSION_CASES = [
    # Sydney summer (DST in effect)
    ("sydney_summer_open", "2026-11-22T20:00:00+00:00", ("sydney",), (), False),
    ("sydney_summer_close", "2026-11-23T05:00:00+00:00", ("tokyo",), (), False),
    # Sydney winter (standard time)
    ("sydney_winter_open", "2026-07-05T21:00:00+00:00", ("sydney",), (), False),
    ("sydney_winter_close", "2026-07-06T06:00:00+00:00", ("tokyo",), (), False),
    # Tokyo session overlaps
    ("tokyo_0000_overlap", "2026-11-23T00:00:00+00:00", ("sydney", "tokyo"), (("sydney", "tokyo"),), False),
    ("tokyo_0900_london", "2026-11-23T09:00:00+00:00", ("london",), (), False),
    # London–New York winter (standard time)
    ("london_ny_winter_overlap", "2026-11-23T13:00:00+00:00", ("london", "new_york"), (("london", "new_york"),), True),
    ("london_ny_winter_ny_only", "2026-11-23T17:00:00+00:00", ("new_york",), (), False),
    # London–New York summer (DST in effect)
    ("london_ny_summer_overlap", "2026-07-06T12:00:00+00:00", ("london", "new_york"), (("london", "new_york"),), True),
    ("london_ny_summer_ny_only", "2026-07-06T16:00:00+00:00", ("new_york",), (), False),
    # Spring/autumn mismatch weeks (both show london+new_york overlap)
    ("spring_mismatch", "2026-03-16T12:00:00+00:00", ("london", "new_york"), (("london", "new_york"),), True),
    ("autumn_mismatch", "2026-10-26T12:00:00+00:00", ("london", "new_york"), (("london", "new_york"),), True),
    # Saturday (weekend) — no sessions
    ("saturday_empty", "2026-11-21T12:00:00+00:00", (), (), False),
]


@pytest.mark.parametrize("desc,iso_ts,exp_active,exp_overlaps,exp_london_ny", _EXACT_SESSION_CASES)
def test_forex_session_context_exact_active_sessions(desc, iso_ts, exp_active, exp_overlaps, exp_london_ny):
    """Parametrized exact active-session tests using datetime.fromisoformat UTC timestamps."""
    epoch = datetime.fromisoformat(iso_ts).timestamp()
    result = forex_session_context(epoch)

    assert result is not None, f"{desc}: expected non-None result"
    # as_of_epoch matches input (no truncation)
    assert result["as_of_epoch"] == epoch, f"{desc}: as_of_epoch mismatch"
    # Exact active_sessions tuple
    assert result["active_sessions"] == exp_active, f"{desc}: active_sessions mismatch"
    # Exact overlaps tuple
    assert result["overlaps"] == exp_overlaps, f"{desc}: overlaps mismatch"
    # London–New York overlap boolean
    assert result["london_new_york_overlap"] == exp_london_ny, f"{desc}: london_new_york_overlap mismatch"
    # Overlaps must equal combinations of active sessions taken 2 at a time in _SESSIONS order
    session_order = {name: i for i, (name, _, _, _) in enumerate(_SESSIONS)}
    expected_overlaps = tuple(
        (a, b) if session_order[a] < session_order[b] else (b, a)
        for a, b in combinations(exp_active, 2)
    )
    assert result["overlaps"] == expected_overlaps, f"{desc}: overlaps != combinations(active,2)"
    # Metadata dict present with expected keys, no direction keys
    meta = result["meta"]
    assert isinstance(meta, dict), f"{desc}: meta not a dict"
    assert "note" in meta, f"{desc}: meta missing 'note'"
    # No direction/trading keys in meta
    for forbidden in ("direction", "signal", "call", "put", "entry", "exit", "score", "timing"):
        assert forbidden not in meta, f"{desc}: meta contains forbidden key '{forbidden}'"



# Session edge-case tests: parametrize over 4 sessions × 2 weekdays (Mon 2026-01-05, Mon 2026-07-06)
# For each session, compute local open/close epochs and assert presence/absence at boundaries.
# Also verify: as_of_epoch exact fraction preserved, overlaps == combinations(active,2),
# london_new_york_overlap bool correct, repeated calls deterministic, meta mutation isolation.

from itertools import combinations
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from engine.data.forex_sessions import forex_session_context, _SESSIONS


# Session params: (name, zone_iana, open_hour, close_hour)
_SESSION_PARAMS = [
    ("sydney", "Australia/Sydney", 7, 16),
    ("tokyo", "Asia/Tokyo", 9, 18),
    ("london", "Europe/London", 8, 17),
    ("new_york", "America/New_York", 8, 17),
]

# Test dates: two Mondays in 2026 (one winter, one summer for northern hemisphere)
_TEST_DATES = [
    ("2026-01-05", "winter_north"),   # Northern winter / Southern summer
    ("2026-07-06", "summer_north"),   # Northern summer / Southern winter
]


def _local_to_utc_epoch(date_str: str, zone_name: str, hour: int) -> float:
    """Convert local date+hour in given zone to UTC epoch (float)."""
    tz = ZoneInfo(zone_name)
    local_dt = datetime(int(date_str[:4]), int(date_str[5:7]), int(date_str[8:10]), hour, 0, 0, tzinfo=tz)
    return local_dt.timestamp()


@pytest.mark.parametrize("date_str,season_label", _TEST_DATES)
@pytest.mark.parametrize("sess_name,zone_name,open_h,close_h", _SESSION_PARAMS)
def test_forex_session_boundaries(date_str, season_label, sess_name, zone_name, open_h, close_h):
    """Assert session presence at boundaries: absent before open, present at open,
    present before close, absent at close. Also verify as_of_epoch exact fraction,
    overlaps==combinations(active,2), london_new_york_overlap bool."""
    open_epoch = _local_to_utc_epoch(date_str, zone_name, open_h)
    close_epoch = _local_to_utc_epoch(date_str, zone_name, close_h)

    # open - 0.5s: session should NOT be active yet
    res_before_open = forex_session_context(open_epoch - 0.5)
    assert res_before_open is not None, f"{sess_name} {date_str}: before open returned None"
    assert sess_name not in res_before_open["active_sessions"], \
        f"{sess_name} {date_str}: session unexpectedly active at open-0.5"

    # open: session SHOULD be active
    res_at_open = forex_session_context(open_epoch)
    assert res_at_open is not None, f"{sess_name} {date_str}: at open returned None"
    assert sess_name in res_at_open["active_sessions"], \
        f"{sess_name} {date_str}: session not active at open"

    # close - 0.5s: session SHOULD still be active
    res_before_close = forex_session_context(close_epoch - 0.5)
    assert res_before_close is not None, f"{sess_name} {date_str}: before close returned None"
    assert sess_name in res_before_close["active_sessions"], \
        f"{sess_name} {date_str}: session not active at close-0.5"

    # close: session should NOT be active (exclusive end)
    res_at_close = forex_session_context(close_epoch)
    assert res_at_close is not None, f"{sess_name} {date_str}: at close returned None"
    assert sess_name not in res_at_close["active_sessions"], \
        f"{sess_name} {date_str}: session still active at close (exclusive end)"

    # Verify as_of_epoch exact fraction preserved at open
    assert res_at_open["as_of_epoch"] == open_epoch, \
        f"{sess_name} {date_str}: as_of_epoch fraction not preserved"

    # Verify overlaps == combinations(active_sessions, 2) in _SESSIONS order at open
    session_order = {name: i for i, (name, _, _, _) in enumerate(_SESSIONS)}
    expected_overlaps = tuple(
        (a, b) if session_order[a] < session_order[b] else (b, a)
        for a, b in combinations(res_at_open["active_sessions"], 2)
    )
    assert res_at_open["overlaps"] == expected_overlaps, \
        f"{sess_name} {date_str}: overlaps != combinations(active,2)"

    # Verify london_new_york_overlap bool correct at open
    expected_lny = "london" in res_at_open["active_sessions"] and "new_york" in res_at_open["active_sessions"]
    assert res_at_open["london_new_york_overlap"] == expected_lny, \
        f"{sess_name} {date_str}: london_new_york_overlap bool incorrect"


def test_forex_session_context_deterministic_and_meta_isolation():
    """Repeated calls with same epoch return equal results; mutating first result's
    meta dict does not affect subsequent calls."""
    epoch = 1767657600.0  # 2026-01-05 00:00:00 UTC (Monday)

    r1 = forex_session_context(epoch)
    r2 = forex_session_context(epoch)

    assert r1 is not None and r2 is not None
    assert r1 == r2, "Repeated calls with same epoch not deterministic"

    # Mutate meta of first result
    r1["meta"]["mutated"] = True
    r1["meta"]["note"] = "changed"

    r3 = forex_session_context(epoch)
    assert r3 is not None
    # New call should be unaffected by mutation
    assert "mutated" not in r3["meta"], "Meta mutation leaked to subsequent call"
    assert r3["meta"]["note"] == r2["meta"]["note"], "Original meta note changed by mutation"
    # All other fields should still match
    assert r3["as_of_epoch"] == r2["as_of_epoch"]
    assert r3["active_sessions"] == r2["active_sessions"]
    assert r3["overlaps"] == r2["overlaps"]
    assert r3["london_new_york_overlap"] == r2["london_new_york_overlap"]
