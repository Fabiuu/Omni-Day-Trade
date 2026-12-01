"""Tests for evaluate_demo_statement_window (DEMO offline helper)."""

import pytest
from datetime import datetime, timedelta, timezone

from engine.data.fed_demo_window import evaluate_demo_statement_window


class TestFedDemoWindow:
    """Test the Fed statement window evaluation for DEMO mode."""

    # Fixed statement time for testing (arbitrary, not a real Fed meeting)
    STATEMENT = datetime(2026, 1, 15, 19, 0, 0, tzinfo=timezone.utc)
    WINDOW_START = STATEMENT - timedelta(minutes=15)
    WINDOW_END = STATEMENT + timedelta(minutes=30)

    @pytest.mark.parametrize("offset_minutes,expected_blocked", [
        (-15, True),   # Exactly at window start (15 min before)
        (-14, True),   # Inside window
        (-1, True),    # Just before statement
        (0, True),     # Exactly at statement instant
        (1, True),     # Just after statement
        (29, True),    # Inside window
        (30, True),    # Exactly at window end (30 min after)
        (31, False),   # Just after window end
        (-16, False),  # Just before window start
    ])
    def test_boundary_cases(self, offset_minutes, expected_blocked):
        """Test exact boundaries: blocked inclusively from -15 to +30 minutes."""
        now = self.STATEMENT + timedelta(minutes=offset_minutes)
        result = evaluate_demo_statement_window(now, self.STATEMENT)
        assert result["scope"] == "DEMO"
        assert result["block_new_entries"] == expected_blocked
        assert result["status"] == ("blocked" if expected_blocked else "clear")
        assert result["window_start"] == self.WINDOW_START
        assert result["window_end"] == self.WINDOW_END

    def test_microsecond_before_window_start_unblocked(self):
        """One microsecond before window start should be unblocked."""
        now = self.WINDOW_START - timedelta(microseconds=1)
        result = evaluate_demo_statement_window(now, self.STATEMENT)
        assert result["block_new_entries"] is False
        assert result["status"] == "clear"

    def test_microsecond_after_window_end_unblocked(self):
        """One microsecond after window end should be unblocked."""
        now = self.WINDOW_END + timedelta(microseconds=1)
        result = evaluate_demo_statement_window(now, self.STATEMENT)
        assert result["block_new_entries"] is False
        assert result["status"] == "clear"

    def test_statement_instant_blocked(self):
        """The exact statement instant must be blocked."""
        result = evaluate_demo_statement_window(self.STATEMENT, self.STATEMENT)
        assert result["block_new_entries"] is True
        assert result["status"] == "blocked"

    def test_across_utc_day_boundary(self):
        """Window crossing UTC midnight works correctly."""
        # Statement at 23:50 UTC, window spans midnight
        statement = datetime(2026, 1, 15, 23, 50, 0, tzinfo=timezone.utc)
        window_start = statement - timedelta(minutes=15)  # 23:35
        window_end = statement + timedelta(minutes=30)    # 00:20 next day

        # Before window
        now = datetime(2026, 1, 15, 23, 34, 59, tzinfo=timezone.utc)
        result = evaluate_demo_statement_window(now, statement)
        assert result["block_new_entries"] is False

        # At window start
        now = window_start
        result = evaluate_demo_statement_window(now, statement)
        assert result["block_new_entries"] is True

        # After midnight, still in window
        now = datetime(2026, 1, 16, 0, 10, 0, tzinfo=timezone.utc)
        result = evaluate_demo_statement_window(now, statement)
        assert result["block_new_entries"] is True

        # At window end (next day)
        now = window_end
        result = evaluate_demo_statement_window(now, statement)
        assert result["block_new_entries"] is True

        # After window end
        now = window_end + timedelta(seconds=1)
        result = evaluate_demo_statement_window(now, statement)
        assert result["block_new_entries"] is False

    def test_non_utc_timezone_same_instant(self):
        """Same instant expressed in non-UTC timezone works correctly."""
        # Statement in UTC
        statement_utc = datetime(2026, 1, 15, 19, 0, 0, tzinfo=timezone.utc)
        # Same instant in US/Eastern (UTC-5 in winter)
        from datetime import timezone as dt_timezone
        eastern = dt_timezone(timedelta(hours=-5))
        statement_eastern = datetime(2026, 1, 15, 14, 0, 0, tzinfo=eastern)
        now_eastern = datetime(2026, 1, 15, 14, 10, 0, tzinfo=eastern)  # 10 min after

        result = evaluate_demo_statement_window(now_eastern, statement_eastern)
        assert result["block_new_entries"] is True
        assert result["status"] == "blocked"
        # Window times should be normalized to UTC
        assert result["window_start"].tzinfo == timezone.utc
        assert result["window_end"].tzinfo == timezone.utc

    def test_unknown_statement_time(self):
        """statement_utc=None yields block_new_entries=None, status='time_unknown'."""
        now = datetime(2026, 1, 15, 19, 0, 0, tzinfo=timezone.utc)
        result = evaluate_demo_statement_window(now, None)
        assert result["scope"] == "DEMO"
        assert result["block_new_entries"] is None
        assert result["status"] == "time_unknown"
        assert result["window_start"] is None
        assert result["window_end"] is None

    def test_naive_now_raises(self):
        """Naive datetime for now raises ValueError."""
        now = datetime(2026, 1, 15, 19, 0, 0)  # No timezone
        with pytest.raises(ValueError, match="now must be timezone-aware"):
            evaluate_demo_statement_window(now, self.STATEMENT)

    def test_naive_statement_raises(self):
        """Naive datetime for statement_utc raises ValueError."""
        now = datetime(2026, 1, 15, 19, 0, 0, tzinfo=timezone.utc)
        statement = datetime(2026, 1, 15, 19, 0, 0)  # No timezone
        with pytest.raises(ValueError, match="statement_utc must be timezone-aware"):
            evaluate_demo_statement_window(now, statement)

    def test_wrong_type_now_raises(self):
        """Non-datetime for now raises ValueError."""
        with pytest.raises(ValueError, match="now must be a datetime"):
            evaluate_demo_statement_window("not a datetime", self.STATEMENT)

    def test_wrong_type_statement_raises(self):
        """Non-datetime for statement_utc raises ValueError."""
        now = datetime(2026, 1, 15, 19, 0, 0, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match="statement_utc must be a datetime or None"):
            evaluate_demo_statement_window(now, "not a datetime")

    def test_none_now_raises(self):
        """None for now raises ValueError."""
        with pytest.raises(ValueError, match="now must be a datetime"):
            evaluate_demo_statement_window(None, self.STATEMENT)
