"""Normalize official calendar events from ECB, FOMC, BEA parsers to canonical form.

Pure function, no I/O, no network, stdlib only.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from engine.data.fed_policy import compute_statement_time


# Valid source -> expected currency mapping
_SOURCE_CURRENCY = {
    "ECB": "EUR",
    "FOMC": "USD",
    "BEA": "USD",
}


def _is_finite_number(value: Any) -> bool:
    """Check if value is a finite int/float (not bool)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value != float("inf") and value != float("-inf")


def _validate_epoch_start_utc(epoch: Any, start_utc: Any) -> None:
    """Validate epoch and start_utc consistency.

    Both must be known or both unknown. If known, they must represent the same instant.
    Accepts:
      - Both int/float (ECB style: equal UTC seconds)
      - epoch int/float + start_utc aware datetime UTC (FOMC style when known)
    """
    epoch_known = epoch is not None
    start_utc_known = start_utc is not None

    if epoch_known != start_utc_known:
        raise ValueError("epoch and start_utc must both be known or both be None")

    if not epoch_known:
        return  # Both None, valid

    # Both known - validate types and consistency
    if not _is_finite_number(epoch):
        raise ValueError("epoch must be finite int/float, not bool")

    # Case 1: Both are int/float (ECB style)
    if _is_finite_number(start_utc):
        if epoch != start_utc:
            raise ValueError("epoch and start_utc represent different instants")
        return

    # Case 2: start_utc is datetime
    if not isinstance(start_utc, datetime):
        raise ValueError("start_utc must be aware datetime or int/float when epoch is known")

    if start_utc.tzinfo is None or start_utc.tzinfo.utcoffset(start_utc) is None:
        raise ValueError("start_utc must be timezone-aware")

    # Check they represent the same instant (EXACT equality, no tolerance)
    try:
        epoch_dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as e:
        raise ValueError(f"epoch out of range: {e}")

    if epoch_dt.timestamp() != start_utc.timestamp():
        raise ValueError("epoch and start_utc represent different instants")


def _normalize_ecb_event(event: dict) -> dict:
    """Normalize a single ECB event."""
    out = deepcopy(event)

    # Validate required fields
    if not isinstance(out.get("title"), str) or not out["title"]:
        raise ValueError("ECB event missing nonempty title")
    if out.get("currency") != "EUR":
        raise ValueError("ECB event currency must be EUR")
    if out.get("source") != "ECB":
        raise ValueError("ECB event source must be ECB")
    if not isinstance(out.get("url"), str) or not out["url"]:
        raise ValueError("ECB event missing nonempty url")

    # ECB: epoch and start_utc are equal int UTC seconds
    epoch = out.get("epoch")
    start_utc = out.get("start_utc")
    _validate_epoch_start_utc(epoch, start_utc)

    # Convert start_utc to aware UTC datetime if known
    if epoch is not None:
        out["start_utc"] = datetime.fromtimestamp(epoch, tz=timezone.utc)
        # Preserve epoch as original numeric value
        out["epoch"] = epoch

    # Canonical date from row.date (datetime.date in Europe/Berlin) - REJECT datetime
    raw_date = out.get("date")
    if isinstance(raw_date, datetime):
        raise ValueError("ECB event date must be date, not datetime")
    if isinstance(raw_date, date):
        out["date_start"] = raw_date
        out["date_end"] = raw_date
    else:
        raise ValueError("ECB event missing valid date (must be date, not datetime)")

    return out


def _normalize_fomc_event(event: dict) -> dict:
    """Normalize a single FOMC event."""
    out = deepcopy(event)

    # Validate required fields
    if not isinstance(out.get("title"), str) or not out["title"]:
        raise ValueError("FOMC event missing nonempty title")
    if out.get("currency") != "USD":
        raise ValueError("FOMC event currency must be USD")
    if out.get("source") != "FOMC":
        raise ValueError("FOMC event source must be FOMC")
    if not isinstance(out.get("url"), str) or not out["url"]:
        raise ValueError("FOMC event missing nonempty url")

    # FOMC: epoch/start_utc may be None (unknown) or both known
    epoch = out.get("epoch")
    start_utc = out.get("start_utc")
    _validate_epoch_start_utc(epoch, start_utc)

    # Convert start_utc to aware UTC datetime if known
    if epoch is not None:
        out["start_utc"] = datetime.fromtimestamp(epoch, tz=timezone.utc)
        out["epoch"] = epoch

    # Canonical dates from date_start/date_end (datetime.date or ISO string YYYY-MM-DD)
    date_start = out.get("date_start")
    date_end = out.get("date_end")

    if isinstance(date_start, datetime):
        raise ValueError("FOMC event date_start must be valid ISO date YYYY-MM-DD")
    if isinstance(date_start, date):
        out["date_start"] = date_start
    elif isinstance(date_start, str):
        # Parse ISO date string - reject compact YYYYMMDD
        try:
            parsed = date.fromisoformat(date_start)
            if parsed.isoformat() != date_start:
                raise ValueError
            out["date_start"] = parsed
        except ValueError:
            raise ValueError("FOMC event date_start must be valid ISO date YYYY-MM-DD")
    else:
        raise ValueError("FOMC event missing valid date_start")

    if isinstance(date_end, datetime):
        raise ValueError("FOMC event date_end must be valid ISO date YYYY-MM-DD")
    if isinstance(date_end, date):
        out["date_end"] = date_end
    elif isinstance(date_end, str):
        try:
            parsed = date.fromisoformat(date_end)
            if parsed.isoformat() != date_end:
                raise ValueError
            out["date_end"] = parsed
        except ValueError:
            raise ValueError("FOMC event date_end must be valid ISO date YYYY-MM-DD")
    else:
        raise ValueError("FOMC event missing valid date_end")

    if out["date_start"] > out["date_end"]:
        raise ValueError("FOMC date_start must not be after date_end")

    # Handle unknown timestamps: call fed_policy if eligible
    if epoch is None and start_utc is None:
        kind = out.get("kind")
        scheduled = out.get("scheduled")
        policy_result = compute_statement_time(
            out["date_start"],
            out["date_end"],
            kind=kind,
            scheduled=scheduled,
        )
        if policy_result["time_status"] == "policy_derived":
            out["epoch"] = policy_result["epoch"]
            out["start_utc"] = policy_result["start_utc"]
            out["time_status"] = policy_result["time_status"]
            out["time_source"] = policy_result["time_source"]
            # Preserve policy source_url as time_source_url without overwriting event.url
            out["time_source_url"] = policy_result["source_url"]
        else:
            # Ineligible: keep epoch/start_utc None, set time_status="time_unknown"
            out["time_status"] = "time_unknown"

    return out


def _normalize_bea_event(event: dict) -> dict:
    """Normalize a single BEA event."""
    out = deepcopy(event)

    # Validate required fields
    if not isinstance(out.get("title"), str) or not out["title"]:
        raise ValueError("BEA event missing nonempty title")
    if out.get("currency") != "USD":
        raise ValueError("BEA event currency must be USD")
    if out.get("source") != "BEA":
        raise ValueError("BEA event source must be BEA")
    if not isinstance(out.get("url"), str) or not out["url"]:
        raise ValueError("BEA event missing nonempty url")

    # BEA: epoch and start_utc are BOTH known (int + aware datetime) or BOTH None
    epoch = out.get("epoch")
    start_utc = out.get("start_utc")
    _validate_epoch_start_utc(epoch, start_utc)

    # Normalize start_utc to aware UTC datetime if known
    if epoch is not None:
        # epoch is the source of truth
        out["start_utc"] = datetime.fromtimestamp(epoch, tz=timezone.utc)
        out["epoch"] = epoch

    # Canonical dates from date_start/date_end (ISO strings or date) - reject compact
    date_start = out.get("date_start")
    date_end = out.get("date_end")

    if isinstance(date_start, datetime):
        raise ValueError("BEA event date_start must be valid ISO date YYYY-MM-DD")
    if isinstance(date_start, date):
        out["date_start"] = date_start
    elif isinstance(date_start, str):
        try:
            parsed = date.fromisoformat(date_start)
            if parsed.isoformat() != date_start:
                raise ValueError
            out["date_start"] = parsed
        except ValueError:
            raise ValueError("BEA event date_start must be valid ISO date YYYY-MM-DD")
    else:
        raise ValueError("BEA event missing valid date_start")

    if isinstance(date_end, datetime):
        raise ValueError("BEA event date_end must be valid ISO date YYYY-MM-DD")
    if isinstance(date_end, date):
        out["date_end"] = date_end
    elif isinstance(date_end, str):
        try:
            parsed = date.fromisoformat(date_end)
            if parsed.isoformat() != date_end:
                raise ValueError
            out["date_end"] = parsed
        except ValueError:
            raise ValueError("BEA event date_end must be valid ISO date YYYY-MM-DD")
    else:
        raise ValueError("BEA event missing valid date_end")

    if out["date_start"] > out["date_end"]:
        raise ValueError("BEA date_start must not be after date_end")

    return out


def normalize_official_events(source: str, events: list[dict] | None) -> list[dict] | None:
    """Normalize official calendar events to canonical form.

    Args:
        source: One of "ECB", "FOMC", "BEA".
        events: List of event dicts from the corresponding parser, or None.

    Returns:
        List of normalized event dicts with canonical fields, or None if no data.

    Raises:
        ValueError: If source is unknown, events is malformed, or validation fails.
    """
    # Validate source
    if source not in _SOURCE_CURRENCY:
        raise ValueError(f"unknown source: {source}")

    # None or empty list -> None (no data)
    if events is None:
        return None
    if not isinstance(events, list):
        raise ValueError("events must be a list or None")
    if len(events) == 0:
        return None

    # Validate nonempty list of dicts
    for i, event in enumerate(events):
        if not isinstance(event, dict):
            raise ValueError(f"event at index {i} is not a dict")

    # Dispatch to source-specific normalizer
    if source == "ECB":
        normalizer = _normalize_ecb_event
    elif source == "FOMC":
        normalizer = _normalize_fomc_event
    elif source == "BEA":
        normalizer = _normalize_bea_event
    else:
        raise ValueError(f"unknown source: {source}")

    # Normalize each event (deepcopy inside normalizer)
    normalized = []
    for event in events:
        normalized.append(normalizer(event))

    return normalized
