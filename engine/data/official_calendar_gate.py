"""Official calendar demo gate — pure evaluation function.

Evaluates whether new entries should be blocked based on official calendar events
(ECB, FOMC, BEA) for a given currency pair and time.

Pure function, no I/O, no network, stdlib only.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from engine.data.fed_demo_window import evaluate_demo_statement_window


# Valid sources and their expected currencies
_SOURCE_CURRENCY = {
    "ECB": "EUR",
    "FOMC": "USD",
    "BEA": "USD",
}

# Sources grouped by currency
_CURRENCY_SOURCES = {
    "EUR": ["ECB"],
    "USD": ["FOMC", "BEA"],
}

# Source local timezones for unknown-time events
_SOURCE_TZ = {
    "ECB": ZoneInfo("Europe/Berlin"),
    "FOMC": ZoneInfo("America/New_York"),
    "BEA": ZoneInfo("America/New_York"),
}

# Valid impact range
_VALID_IMPACTS = {0, 1, 2, 3}


def _is_finite_number(value: Any) -> bool:
    """Check if value is a finite int/float (not bool)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value != float("inf") and value != float("-inf")


def _validate_epoch_start_utc(epoch: Any, start_utc: Any) -> None:
    """Validate epoch and start_utc consistency.

    Both must be known or both unknown. If known, they must represent the same instant.
    Accepts:
      - Both int/float (ECB style: equal UTC seconds)
      - epoch int/float + start_utc aware datetime UTC (FOMC/BEA style when known)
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


def _validate_pair(pair: str) -> tuple[str, str]:
    """Validate and parse currency pair.

    Returns (base, quote) as 3-letter uppercase strings.
    Raises ValueError if invalid.
    """
    if not isinstance(pair, str):
        raise ValueError("pair must be a string")

    # Strip optional frx prefix
    clean_pair = pair.upper()
    if clean_pair.startswith("FRX"):
        clean_pair = clean_pair[3:]

    if len(clean_pair) != 6:
        raise ValueError("pair must be 6 uppercase letters (e.g., EURUSD)")

    if not clean_pair.isalpha():
        raise ValueError("pair must contain only letters")

    base = clean_pair[:3]
    quote = clean_pair[3:]
    return base, quote


def _validate_aware_utc(dt: datetime, field_name: str) -> None:
    """Validate datetime is timezone-aware (can be any timezone, will convert to UTC)."""
    if not isinstance(dt, datetime):
        raise ValueError(f"{field_name} must be a datetime")
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_events_by_source(events_by_source: dict) -> None:
    """Validate events_by_source structure and keys."""
    if not isinstance(events_by_source, dict):
        raise ValueError("events_by_source must be a dict")

    # Check for unsupported keys
    for key in events_by_source:
        if key not in _SOURCE_CURRENCY:
            raise ValueError(f"unsupported source: {key}")


    # Note: per-source data validation (list type, event dict type) is deferred
    # to the main loop after currency relevance filtering. This ensures that
    # malformed data for irrelevant sources (not in the pair's currencies)
    # does not cause validation errors.


def _validate_event_structure(event: dict, source: str) -> None:
    """Validate a single normalized event's structure.

    Raises ValueError with descriptive message if malformed.
    """
    expected_currency = _SOURCE_CURRENCY[source]

    # Check source
    if event.get("source") != source:
        raise ValueError(f"event source mismatch: expected {source}, got {event.get('source')}")

    # Check currency
    if event.get("currency") != expected_currency:
        raise ValueError(f"event currency mismatch: expected {expected_currency}, got {event.get('currency')}")

    # Validate required keys exist
    if "start_utc" not in event:
        raise ValueError("start_utc key is required")
    if "epoch" not in event:
        raise ValueError("epoch key is required")

    # Validate start_utc: must be aware datetime or None
    start_utc = event.get("start_utc")
    if start_utc is not None:
        _validate_aware_utc(start_utc, "start_utc")

    # Validate epoch/start_utc consistency (both known or both None, and match if known)
    epoch = event.get("epoch")
    _validate_epoch_start_utc(epoch, start_utc)

    # Validate date_start and date_end: must be date objects (not datetime)
    date_start = event.get("date_start")
    date_end = event.get("date_end")

    if not isinstance(date_start, date) or isinstance(date_start, datetime):
        raise ValueError("date_start must be a date, not datetime")
    if not isinstance(date_end, date) or isinstance(date_end, datetime):
        raise ValueError("date_end must be a date, not datetime")

    # Non-inverted
    if date_start > date_end:
        raise ValueError("date_start must not be after date_end")

    # Validate impact: int 0..3, not bool
    impact = event.get("impact")
    if not isinstance(impact, int) or isinstance(impact, bool) or impact not in _VALID_IMPACTS:
        raise ValueError("impact must be int in 0..3")

    # Validate timezone if explicitly present: must be valid IANA ZoneInfo
    if "timezone" in event:
        tz_value = event["timezone"]
        try:
            ZoneInfo(tz_value)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise ValueError(f"timezone must be a valid IANA zone, got {tz_value!r}")


def _check_known_time_event(event: dict, now_utc: datetime, pair: str, base: str, quote: str, source: str) -> dict | None:
    """Check a known-time event (has start_utc).

    Returns reason dict if blocks, None if clear.
    """
    start_utc = event["start_utc"]
    # Use evaluate_demo_statement_window for the -15min/+30min window check
    window_result = evaluate_demo_statement_window(now_utc, start_utc)

    if window_result["block_new_entries"]:
        return {
            "code": "known_time_window",
            "source": source,
            "currency": event["currency"],
            "title": event.get("title", ""),
            "event_start_utc": start_utc.isoformat(),
            "window_start": window_result["window_start"].isoformat() if window_result["window_start"] else None,
            "window_end": window_result["window_end"].isoformat() if window_result["window_end"] else None,
        }
    return None


def _check_unknown_time_event(event: dict, now_utc: datetime, pair: str, base: str, quote: str, source: str) -> dict | None:
    """Check an unknown-time event (start_utc is None).

    Only blocks if impact == 3 (high) and now falls within date_start..date_end
    in the source's local timezone.

    Returns reason dict if blocks, None if clear.
    """
    impact = event.get("impact", 0)

    # Only high impact (3) blocks for unknown time
    if impact != 3:
        return None

    date_start = event["date_start"]
    date_end = event["date_end"]

    # Convert now to source's local timezone
    source_tz = _SOURCE_TZ[source]
    now_local = now_utc.astimezone(source_tz)
    now_local_date = now_local.date()

    # Check if now_local_date falls within [date_start, date_end] inclusive
    if date_start <= now_local_date <= date_end:
        return {
            "code": "unknown_time_high_impact",
            "source": source,
            "currency": event["currency"],
            "title": event.get("title", ""),
            "date_start": date_start.isoformat(),
            "date_end": date_end.isoformat(),
            "source_local_date": now_local_date.isoformat(),
        }
    return None


def _has_healthy_data(events: list[dict] | None) -> bool:
    """Check if a source has healthy (non-empty) data."""
    return events is not None and len(events) > 0


def evaluate_official_demo_gate(
    pair: str,
    now: datetime,
    events_by_source: dict[str, list[dict] | None],
) -> dict:
    """Evaluate whether new entries should be blocked based on official calendar events.

    Args:
        pair: Currency pair (e.g., "EURUSD", "frxEURUSD", "EURGBP").
        now: Current time (must be timezone-aware).
        events_by_source: Dict mapping source ("ECB", "FOMC", "BEA") to normalized
            event lists (output from normalize_official_events) or None.

    Returns:
        Dict with keys:
        - scope: Always "DEMO"
        - pair: The input pair (normalized to uppercase, no frx prefix)
        - block_new_entries: True if any reason blocks, False otherwise
        - status: "blocked" if block_new_entries else "clear"
        - reasons: List of reason dicts (empty if clear)

    Raises:
        ValueError: If inputs are invalid (naive datetime, bad pair format,
            unsupported source, malformed event structure).
    """
    # Validate now is timezone-aware
    _validate_aware_utc(now, "now")
    now_utc = now.astimezone(timezone.utc)

    # Validate and normalize pair
    base, quote = _validate_pair(pair)
    normalized_pair = base + quote

    # Validate events_by_source structure
    _validate_events_by_source(events_by_source)

    # Determine currencies in the pair
    pair_currencies = {base, quote}

    # Determine required sources for this pair (all sources for each currency in pair)
    required_sources = []
    for currency in pair_currencies:
        sources_for_currency = _CURRENCY_SOURCES.get(currency, [])
        required_sources.extend(sources_for_currency)

    # Check each required source in deterministic order (ECB, FOMC, BEA)
    reasons = []
    for source in ["ECB", "FOMC", "BEA"]:
        if source not in required_sources:
            continue
        events = events_by_source.get(source)
        expected_currency = _SOURCE_CURRENCY[source]

        # Check if this required source has healthy data
        if events is None or (isinstance(events, list) and not events):
            reasons.append({
                "code": "source_unavailable",
                "source": source,
                "currency": expected_currency,
            })
            continue  # Continue checking other sources to log all reasons

        # Validate per-source data type (only for relevant sources)
        if not isinstance(events, list):
            reasons.append({
                "code": "source_invalid",
                "source": source,
                "currency": expected_currency,
                "error": f"events for {source} must be a list, got {type(events).__name__}",
            })
            continue  # Continue checking other required sources

        # Validate and process each event for this source
        for event in events:
            # Explicit non-dict check before deepcopy/_validate_event_structure
            if not isinstance(event, dict):
                reasons.append({
                    "code": "source_invalid",
                    "source": source,
                    "currency": expected_currency,
                    "error": f"event must be a dict, got {type(event).__name__}",
                })
                continue  # Skip this event, continue checking others

            # Deepcopy to avoid mutation (events already normalized, but defensive)
            event_copy = deepcopy(event)

            # Validate event structure
            try:
                _validate_event_structure(event_copy, source)
            except ValueError as e:
                # Malformed relevant data -> block with source_invalid
                reasons.append({
                    "code": "source_invalid",
                    "source": source,
                    "currency": expected_currency,
                    "error": str(e),
                })
                continue  # Skip this event, continue checking others

            # Check if event currency matches pair
            event_currency = event_copy["currency"]
            if event_currency != base and event_currency != quote:
                # Event currency not in pair - not relevant, skip
                continue

            # Known time event
            if event_copy.get("start_utc") is not None:
                reason = _check_known_time_event(event_copy, now_utc, normalized_pair, base, quote, source)
                if reason:
                    reasons.append(reason)
            # Unknown time event
            else:
                reason = _check_unknown_time_event(event_copy, now_utc, normalized_pair, base, quote, source)
                if reason:
                    reasons.append(reason)

    block_new_entries = len(reasons) > 0
    status = "blocked" if block_new_entries else "clear"

    return {
        "scope": "DEMO",
        "pair": normalized_pair,
        "block_new_entries": block_new_entries,
        "status": status,
        "reasons": reasons,
    }


def official_gate_from_context(symbol, now_epoch, official_calendar_context,
                               *, block_unavailable=False):
    """Ponte do runner: contexto preparado (ECB/FOMC/BEA cru) -> leitura
    do gate para o guard de entradas. Nunca levanta.

    None = nenhum contexto oficial no pacote (legado, nada muda).
    Evento forte na janela, fonte invalida ou excecao = bloqueia
    (fail-closed). Fonte ausente so bloqueia com block_unavailable=True
    (o guard FF segue valendo por conta propria)."""
    if official_calendar_context is None:
        return None
    try:
        if type(official_calendar_context) is not dict:
            raise ValueError('official_calendar_context must be a dict')
        from engine.data.official_calendar_normalize import (
            normalize_official_events)
        now = datetime.fromtimestamp(now_epoch, tz=timezone.utc)
        norm = {src: normalize_official_events(src, ev)
                for src, ev in official_calendar_context.items()}
        res = evaluate_official_demo_gate(symbol, now, norm)
        reasons = [r for r in res['reasons']
                   if block_unavailable or r.get('code') != 'source_unavailable']
        codes = sorted({str(r.get('code')) for r in reasons})
        return {'block_new_entries': bool(reasons),
                'reason_code': 'official_calendar' if reasons else 'clear',
                'codes': codes, 'sources': sorted(norm)}
    except Exception:
        return {'block_new_entries': True,
                'reason_code': 'official_calendar_invalid',
                'codes': ['exception'], 'sources': []}
