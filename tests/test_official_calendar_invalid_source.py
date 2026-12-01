"""Tests for malformed calendar sources - per-source validation after currency filter."""

import pytest
from copy import deepcopy
from datetime import date, datetime, timezone

from engine.data.official_calendar_gate import evaluate_official_demo_gate


UTC = timezone.utc


NOW = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)


def _make_healthy_events():
    """Build healthy events for all three sources, dated 2026-01-01 (far outside window)."""
    ecb = {
        "source": "ECB",
        "currency": "EUR",
        "url": "https://example.test",
        "title": "ECB",
        "epoch": None,
        "start_utc": None,
        "date_start": date(2026, 1, 1),
        "date_end": date(2026, 1, 1),
        "impact": 0,
    }
    fomc = {
        "source": "FOMC",
        "currency": "USD",
        "url": "https://example.test",
        "title": "FOMC",
        "epoch": None,
        "start_utc": None,
        "date_start": date(2026, 1, 1),
        "date_end": date(2026, 1, 1),
        "impact": 0,
    }
    bea = {
        "source": "BEA",
        "currency": "USD",
        "url": "https://example.test",
        "title": "BEA",
        "epoch": None,
        "start_utc": None,
        "date_start": date(2026, 1, 1),
        "date_end": date(2026, 1, 1),
        "impact": 0,
    }
    return {"ECB": [ecb], "FOMC": [fomc], "BEA": [bea]}


@pytest.mark.parametrize("case", [
    "string",
    "list_none",
    "dict_empty",
    "invalid_json",
    "missing_start",
    "invalid_timezone",
    "non_list_int",
    "explicit_none",
])
def test_malformed_source_isolated(case):
    """Malformed source blocks relevant pair with source_invalid, irrelevant pair clears.
    No mutation of original events_by_source.
    """
    currencies = {"ECB": "EUR", "FOMC": "USD", "BEA": "USD"}
    healthy = _make_healthy_events()

    for source in ["ECB", "FOMC", "BEA"]:
        data = deepcopy(healthy)
        event = data[source][0]

        # Apply the malformed case to the first event of this source
        if case == "string":
            data[source] = "{broken"
        elif case == "list_none":
            data[source] = [None]
        elif case == "dict_empty":
            data[source] = [{}]
        elif case == "invalid_json":
            # JSON-invalid string as the list itself
            data[source] = "not valid json"
        elif case == "missing_start":
            # Note: event is a LIST element, so we pop from event dict
            event.pop("start_utc", None)
        elif case == "invalid_timezone":
            event["timezone"] = "Not/AZone"
        elif case == "non_list_int":
            data[source] = 123
        elif case == "explicit_none":
            # Explicit None start_utc (key present) - should remain valid unknown-time
            event["start_utc"] = None
            event["epoch"] = None
        else:
            raise ValueError(f"Unknown case: {case}")

        # Keep original for mutation check
        original = deepcopy(data)

        # Relevant pair (contains this source's currency)
        relevant_pair = "EURUSD" if currencies[source] in ("EUR", "USD") else "EURGBP"
        # Irrelevant pair (does NOT contain this source's currency)
        irrelevant_pair = "USDJPY" if source == "ECB" else "EURGBP"

        # For invalid_timezone, also test inside iteration with timezone=None
        if case == "invalid_timezone":
            # Restore timezone to None and re-test
            data_tz_none = deepcopy(healthy)
            data_tz_none[source][0]["timezone"] = None
            original_tz_none = deepcopy(data_tz_none)

            result_rel_tz = evaluate_official_demo_gate(relevant_pair, NOW, data_tz_none)
            result_irr_tz = evaluate_official_demo_gate(irrelevant_pair, NOW, data_tz_none)

            assert result_rel_tz["block_new_entries"] is True
            assert result_rel_tz["status"] == "blocked"
            assert len(result_rel_tz["reasons"]) == 1
            assert result_rel_tz["reasons"][0]["code"] == "source_invalid"
            assert result_rel_tz["reasons"][0]["source"] == source
            assert "timezone must be a valid IANA zone" in result_rel_tz["reasons"][0]["error"]
            assert result_irr_tz["block_new_entries"] is False, f"{source} timezone=None irrelevant should clear"
            assert result_irr_tz["status"] == "clear"
            assert result_irr_tz["reasons"] == []
            assert data_tz_none == original_tz_none, f"{source} timezone=None mutated input"
            # Continue to main assertions below which test the INVALID timezone case

        result_relevant = evaluate_official_demo_gate(relevant_pair, NOW, data)
        result_irrelevant = evaluate_official_demo_gate(irrelevant_pair, NOW, data)

        if case == "explicit_none":
            # Explicit None start_utc is valid - should clear
            assert result_relevant["block_new_entries"] is False, f"{source} {case}: relevant should clear"
            assert result_relevant["status"] == "clear"
            assert result_relevant["reasons"] == []
        else:
            # All other cases: relevant pair blocked with source_invalid
            assert result_relevant["block_new_entries"] is True, f"{source} {case}: relevant should block"
            assert result_relevant["status"] == "blocked"
            invalid_reasons = [
                r for r in result_relevant["reasons"]
                if r["code"] == "source_invalid" and r["source"] == source
            ]
            assert len(invalid_reasons) == 1, f"{source} {case}: expected exactly one source_invalid"
            assert invalid_reasons[0]["currency"] == currencies[source]

            # Check specific error messages
            err = invalid_reasons[0]["error"]
            if case == "missing_start":
                assert "start_utc key is required" in err
            elif case == "invalid_timezone":
                assert "timezone must be a valid IANA zone" in err
            elif case in ("non_list_int", "string", "invalid_json"):
                assert "must be a list" in err
            # list_none, dict_empty also produce "event must be a dict" or similar

        # Irrelevant pair always clears with no reasons
        assert result_irrelevant["block_new_entries"] is False, f"{source} {case}: irrelevant should clear"
        assert result_irrelevant["status"] == "clear"
        assert result_irrelevant["reasons"] == []

        # No mutation
        assert data == original, f"{source} {case}: original events_by_source was mutated"
