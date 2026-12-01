"""Offline DEMO helper for Fed statement window evaluation.

Pure function, no I/O, no network, no dependencies beyond stdlib.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional


def evaluate_demo_statement_window(
    now: datetime,
    statement_utc: Optional[datetime],
) -> dict:
    """Evaluate whether new entries should be blocked around a Fed statement.

    Args:
        now: Current time (must be timezone-aware).
        statement_utc: Fed statement timestamp in UTC (must be timezone-aware if not None).

    Returns:
        Dictionary with keys:
        - scope: Always 'DEMO'
        - block_new_entries: True if within window, False if outside, None if unknown
        - status: 'blocked', 'clear', or 'time_unknown'
        - window_start: Start of block window (aware UTC) or None
        - window_end: End of block window (aware UTC) or None

    Raises:
        ValueError: If inputs are naive datetimes or invalid types.
    """
    # Validate now
    if not isinstance(now, datetime):
        raise ValueError("now must be a datetime")
    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("now must be timezone-aware")

    # Normalize now to UTC
    now_utc = now.astimezone(timezone.utc)

    # Handle unknown statement time
    if statement_utc is None:
        return {
            "scope": "DEMO",
            "block_new_entries": None,
            "status": "time_unknown",
            "window_start": None,
            "window_end": None,
        }

    # Validate statement_utc
    if not isinstance(statement_utc, datetime):
        raise ValueError("statement_utc must be a datetime or None")
    if statement_utc.tzinfo is None or statement_utc.tzinfo.utcoffset(statement_utc) is None:
        raise ValueError("statement_utc must be timezone-aware")

    # Normalize statement to UTC
    statement_utc_normalized = statement_utc.astimezone(timezone.utc)

    # Window: 15 minutes before through 30 minutes after (inclusive)
    window_start = statement_utc_normalized - timedelta(minutes=15)
    window_end = statement_utc_normalized + timedelta(minutes=30)

    # Check if now_utc is within the window (inclusive boundaries)
    if window_start <= now_utc <= window_end:
        return {
            "scope": "DEMO",
            "block_new_entries": True,
            "status": "blocked",
            "window_start": window_start,
            "window_end": window_end,
        }
    else:
        return {
            "scope": "DEMO",
            "block_new_entries": False,
            "status": "clear",
            "window_start": window_start,
            "window_end": window_end,
        }
