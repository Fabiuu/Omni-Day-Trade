"""Tests for parse_bea_calendar (offline BEA parser)."""

import pytest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from engine.data.bea_calendar import parse_bea_calendar
from engine.data.fed_demo_window import evaluate_demo_statement_window
from pathlib import Path


# Load small fixture (10 rows, year 2026)
SMALL_FIXTURE = Path("tests/fixtures/bea_calendar.html").read_text(encoding="utf-8")
# Full fixture: read raw bytes for exact SHA, also keep text for parsing
FULL_FIXTURE_BYTES = Path("tests/fixtures/bea-full-20261118.html").read_bytes()
FULL_FIXTURE = FULL_FIXTURE_BYTES.decode("utf-8")


class TestBEACalendarParser:
    """Test the BEA calendar parser against fixtures and synthetic cases."""

    def test_small_fixture_10_events(self):
        """Small fixture yields exactly 10 events."""
        events = parse_bea_calendar(SMALL_FIXTURE)
        assert len(events) == 10

    def test_first_event_exact_15utc(self):
        """First event Nov 18 10:00 AM NY → 15:00 UTC (EST in Nov, DST ended Nov 1 2026)."""
        events = parse_bea_calendar(SMALL_FIXTURE)
        first = events[0]
        assert first["title"] == "Outdoor Recreation Economic Statistics, U.S. and States, 2025"
        assert first["date_start"] == "2026-11-18"
        assert first["date_end"] == "2026-11-18"
        assert first["time_status"] == "scheduled"
        assert first["time_source"] == "bea_schedule"
        assert first["source"] == "BEA"
        assert first["currency"] == "USD"
        assert first["url"] == "https://www.bea.gov/news/schedule"
        assert first["impact"] == 0
        expected_utc = datetime(2026, 11, 18, 15, 0, 0, tzinfo=timezone.utc)
        assert first["start_utc"] == expected_utc
        assert first["epoch"] == int(expected_utc.timestamp())

    def test_nov25_two_events_1330utc(self):
        """Nov 25 has two events at 8:30 AM NY → 13:30 UTC (EST)."""
        events = parse_bea_calendar(SMALL_FIXTURE)
        nov25_events = [e for e in events if e["date_start"] == "2026-11-25"]
        assert len(nov25_events) == 2
        for e in nov25_events:
            assert e["time_status"] == "scheduled"
            expected_utc = datetime(2026, 11, 25, 13, 30, 0, tzinfo=timezone.utc)
            assert e["start_utc"] == expected_utc
            assert e["epoch"] == int(expected_utc.timestamp())
        titles = {e["title"] for e in nov25_events}
        expected_titles = {
            "GDP (Second Estimate) and Corporate Profits, 3rd Quarter 2026",
            "Personal Income and Outlays, October 2026",
        }
        assert titles == expected_titles

    def test_distinct_titles_preserved(self):
        """All 10 titles are distinct and preserved exactly."""
        events = parse_bea_calendar(SMALL_FIXTURE)
        titles = [e["title"] for e in events]
        assert len(titles) == len(set(titles))  # All distinct
        # Check first and last
        assert titles[0] == "Outdoor Recreation Economic Statistics, U.S. and States, 2025"
        assert titles[-1] == "Personal Income and Outlays, November 2026"

    def test_full_fixture_sha_and_10_events(self):
        """Full fixture has expected SHA and yields exactly 10 same events."""
        import hashlib
        sha256 = hashlib.sha256(FULL_FIXTURE_BYTES).hexdigest()
        assert sha256 == "dc0700427f66c7d65a828c4e149ad93155e9fddc925344bcb59fc6adcb2663f8"
        events = parse_bea_calendar(FULL_FIXTURE)
        assert len(events) == 10
        # Verify same events as small fixture
        small_events = parse_bea_calendar(SMALL_FIXTURE)
        for a, b in zip(events, small_events):
            assert a["title"] == b["title"]
            assert a["date_start"] == b["date_start"]
            assert a["start_utc"] == b["start_utc"]

    @pytest.mark.parametrize("time_str,month,day,expected_utc_hour,expected_utc_min", [
        # Summer (EDT, UTC-4): 12:00 AM → 04:00 UTC, 12:00 PM → 16:00 UTC
        ("12:00 AM", 7, 15, 4, 0),
        ("12:00 PM", 7, 15, 16, 0),
        ("8:30 AM", 7, 15, 12, 30),
        ("10:00 AM", 7, 15, 14, 0),
        # Winter (EST, UTC-5): 12:00 AM → 05:00 UTC, 12:00 PM → 17:00 UTC
        ("12:00 AM", 1, 15, 5, 0),
        ("12:00 PM", 1, 15, 17, 0),
        ("8:30 AM", 1, 15, 13, 30),
        ("10:00 AM", 1, 15, 15, 0),
    ])
    def test_synthetic_am_pm_dst(self, time_str, month, day, expected_utc_hour, expected_utc_min):
        """Synthetic HTML with various AM/PM times in summer/winter DST."""
        # Derive English month name from datetime to match fixture input
        month_name = datetime(2026, month, day).strftime("%B")
        html = f"""
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr class="scheduled-releases-type-press">
        <td class="scheduled-date no-wrap"><div class="release-date">{month_name} {day}</div><small class="text-muted">{time_str}</small></td>
        <td></td>
        <td class="release-title">Test Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        e = events[0]
        assert e["time_status"] == "scheduled"
        assert e["start_utc"].hour == expected_utc_hour
        assert e["start_utc"].minute == expected_utc_min
        assert e["start_utc"].tzinfo == timezone.utc

    def test_class_tokens_and_nested_tags(self):
        """Parser tolerates extra class tokens and nested tags."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr class="scheduled-releases-type-press extra-class">
        <td class="scheduled-date no-wrap other"><div class="release-date extra">November 18</div><small class="text-muted extra">10:00 AM</small></td>
        <td class="views-field"><div class="icon-letter"><span class="caps">N</span><span class="tail">ews</span></div></td>
        <td class="release-title views-field">Test & Event <b>bold</b></td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        # Parser correctly extracts text content, stripping nested tags
        assert events[0]["title"] == "Test & Event bold"
        assert events[0]["time_status"] == "scheduled"

    def test_html_entities_preserved(self):
        """HTML entities in title are decoded to characters."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">8:30 AM</small></td>
        <td></td>
        <td class="release-title">GDP &amp; Profits &lt;Q3&gt; &copy; 2026</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        # Parser correctly decodes HTML entities
        assert events[0]["title"] == "GDP & Profits <Q3> © 2026"

    def test_missing_time_unknown(self):
        """Missing time → epoch/start_utc=None, time_status='time_unknown'."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div></td>
        <td></td>
        <td class="release-title">No Time Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        e = events[0]
        assert e["epoch"] is None
        assert e["start_utc"] is None
        assert e["time_status"] == "time_unknown"

    def test_tbd_time_unknown(self):
        """TBD time → time_status='time_unknown'."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">TBD</small></td>
        <td></td>
        <td class="release-title">TBD Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        assert events[0]["time_status"] == "time_unknown"
        assert events[0]["epoch"] is None
        assert events[0]["start_utc"] is None

    def test_malformed_time_unknown(self):
        """Malformed time → time_status='time_unknown'."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">not a time</small></td>
        <td></td>
        <td class="release-title">Bad Time Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 1
        assert events[0]["time_status"] == "time_unknown"

    def test_missing_year_skipped(self):
        """Rows without known year header are skipped."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Schedule</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">8:30 AM</small></td>
        <td></td>
        <td class="release-title">No Year Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 0

    def test_invalid_date_skipped(self):
        """Invalid date format is skipped, no crash."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">NotADate</div><small class="text-muted">8:30 AM</small></td>
        <td></td>
        <td class="release-title">Bad Date Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 0

    def test_missing_title_skipped(self):
        """Missing title is skipped, no crash."""
        html = """
        <table id="release-schedule-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">8:30 AM</small></td>
        <td></td>
        <td class="release-title"></td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 0

    def test_unrelated_table_ignored(self):
        """Tables without id=release-schedule-table are ignored."""
        html = """
        <table id="other-table">
        <thead><tr><th>Year 2026</th><th></th><th>Release</th></tr></thead>
        <tbody>
        <tr>
        <td class="scheduled-date"><div class="release-date">November 18</div><small class="text-muted">8:30 AM</small></td>
        <td></td>
        <td class="release-title">Other Table Event</td>
        </tr>
        </tbody>
        </table>
        """
        events = parse_bea_calendar(html)
        assert len(events) == 0

    def test_empty_html_returns_empty(self):
        """Empty or no-table HTML returns empty list."""
        assert parse_bea_calendar("") == []
        assert parse_bea_calendar("<div>no table</div>") == []
        assert parse_bea_calendar("<table><tr><td>no id</td></tr></table>") == []

    def test_integration_with_fed_demo_window(self):
        """Parsed UTC fed into evaluate_demo_statement_window: boundary blocked, unknown passes None."""
        events = parse_bea_calendar(SMALL_FIXTURE)
        # First event: Nov 18 10:00 AM NY → 15:00 UTC
        statement_utc = events[0]["start_utc"]
        assert statement_utc is not None

        # Inside window (15 min before to 30 min after) → blocked
        from datetime import timedelta
        now_inside = statement_utc - timedelta(minutes=10)
        result = evaluate_demo_statement_window(now_inside, statement_utc)
        assert result["block_new_entries"] is True
        assert result["status"] == "blocked"

        # Outside window → clear
        now_outside = statement_utc + timedelta(minutes=31)
        result = evaluate_demo_statement_window(now_outside, statement_utc)
        assert result["block_new_entries"] is False
        assert result["status"] == "clear"

        # Event with unknown time → statement_utc=None → time_unknown
        unknown_event = [e for e in events if e["time_status"] == "time_unknown"]
        # Small fixture has all times, but test the None path
        now = datetime(2026, 11, 18, 15, 0, 0, tzinfo=timezone.utc)
        result = evaluate_demo_statement_window(now, None)
        assert result["block_new_entries"] is None
        assert result["status"] == "time_unknown"
