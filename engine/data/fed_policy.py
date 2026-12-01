"""FOMC statement time policy — pure function, no I/O.

Computes the FOMC statement release time (14:00 ET on the last day of a
regular 2-day meeting) as an aware UTC datetime and Unix epoch.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

SOURCE_URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20250905a.htm"
NY_TZ = ZoneInfo("America/New_York")
UTC_TZ = timezone.utc

# 14:00 ET on the last day -> UTC depends on DST
STATEMENT_HOUR_NY = 14
STATEMENT_MINUTE = 0


def _is_consecutive_two_days(start: date, end: date) -> bool:
    """Return True iff end is exactly one calendar day after start."""
    return (end - start).days == 1


def compute_statement_time(
    date_start: date,
    date_end: date,
    *,
    kind: str | None = None,
    scheduled: bool | None = None,
) -> dict:
    """
    Compute FOMC statement release time for a regular 2-day meeting.

    Eligible only when:
      - kind == "regular"
      - scheduled is True
      - date_end is exactly one day after date_start (consecutive 2-day meeting)

    Returns a dict with:
      - epoch: int (Unix seconds, UTC) or None if ineligible
      - start_utc: aware datetime in UTC or None if ineligible
      - time_source: "fed_policy"
      - time_status: "policy_derived" if eligible, else "time_unknown"
      - source_url: constant Fed press release URL

    Never mutates inputs. No HTTP. No system clock.
    """
    # Validate types (documented, tested)
    if not isinstance(date_start, date):
        raise ValueError("date_start must be a date")
    if not isinstance(date_end, date):
        raise ValueError("date_end must be a date")
    if isinstance(date_start, datetime):
        raise ValueError("date_start must be a date, not datetime")
    if isinstance(date_end, datetime):
        raise ValueError("date_end must be a date, not datetime")
    if kind is not None and not isinstance(kind, str):
        raise ValueError("kind must be str or None")
    if scheduled is not None and not isinstance(scheduled, bool):
        raise ValueError("scheduled must be bool or None")

    # Eligibility checks
    eligible = (
        kind == "regular"
        and scheduled is True
        and _is_consecutive_two_days(date_start, date_end)
    )

    if not eligible:
        return {
            "epoch": None,
            "start_utc": None,
            "time_source": "fed_policy",
            "time_status": "time_unknown",
            "source_url": SOURCE_URL,
        }

    # Build 14:00 ET on the LAST day (date_end) in America/New_York
    # then convert to UTC
    ny_dt = datetime(
        date_end.year,
        date_end.month,
        date_end.day,
        STATEMENT_HOUR_NY,
        STATEMENT_MINUTE,
        tzinfo=NY_TZ,
    )
    utc_dt = ny_dt.astimezone(UTC_TZ)
    epoch = int(utc_dt.timestamp())

    return {
        "epoch": epoch,
        "start_utc": utc_dt,
        "time_source": "fed_policy",
        "time_status": "policy_derived",
        "source_url": SOURCE_URL,
    }
