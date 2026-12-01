"""Regression test for evaluate_demo_statement_window boundary calculation."""

from datetime import datetime, timedelta, timezone

from engine.data.fed_demo_window import evaluate_demo_statement_window


def test_statement_window_boundaries():
    """Verify DEMO statement window boundaries: -15min to +30min inclusive."""
    # Fixed aware UTC datetime for the statement
    statement_utc = datetime(2026, 1, 28, 19, 0, tzinfo=timezone.utc)

    test_cases = [
        # (offset from statement, expected block_new_entries, description)
        (timedelta(minutes=-15, microseconds=-1), False, "-15min 1 microsecond before"),
        (timedelta(minutes=-15), True, "-15min exactly"),
        (timedelta(minutes=30), True, "+30min exactly"),
        (timedelta(minutes=30, microseconds=1), False, "+30min 1 microsecond after"),
    ]

    for offset, expected_blocked, desc in test_cases:
        now = statement_utc + offset
        result = evaluate_demo_statement_window(now, statement_utc)

        # Assert scope is DEMO
        assert result["scope"] == "DEMO", f"{desc}: scope should be DEMO"

        # Assert block_new_entries matches expected
        assert result["block_new_entries"] == expected_blocked, f"{desc}: block_new_entries should be {expected_blocked}"

        # Assert status matches expected
        expected_status = "blocked" if expected_blocked else "clear"
        assert result["status"] == expected_status, f"{desc}: status should be {expected_status}"

        # Assert window boundaries are correct
        expected_start = statement_utc - timedelta(minutes=15)
        expected_end = statement_utc + timedelta(minutes=30)
        assert result["window_start"] == expected_start, f"{desc}: window_start mismatch"
        assert result["window_end"] == expected_end, f"{desc}: window_end mismatch"
