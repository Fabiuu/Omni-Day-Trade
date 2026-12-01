"""Tests for evaluate_official_demo_gate — BEA required for USD pairs."""

import pytest
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from engine.data.official_calendar_gate import evaluate_official_demo_gate


UTC = timezone.utc
NY_TZ = ZoneInfo("America/New_York")
BERLIN_TZ = ZoneInfo("Europe/Berlin")


def _make_ecb_event(start_utc: datetime | None = None, impact: int = 3, date_start: date | None = None, date_end: date | None = None, epoch: int | None = None):
    """Helper to create a normalized ECB event."""
    if start_utc is not None:
        if epoch is None:
            epoch = int(start_utc.timestamp())
        return {
            "source": "ECB",
            "currency": "EUR",
            "url": "http://ecb",
            "title": "ECB Event",
            "epoch": epoch,
            "start_utc": start_utc,
            "date_start": date_start or start_utc.astimezone(BERLIN_TZ).date(),
            "date_end": date_end or start_utc.astimezone(BERLIN_TZ).date(),
            "impact": impact,
        }
    else:
        d = date_start or date(2026, 1, 15)
        return {
            "source": "ECB",
            "currency": "EUR",
            "url": "http://ecb",
            "title": "ECB Event",
            "epoch": None,
            "start_utc": None,
            "date_start": d,
            "date_end": date_end or d,
            "impact": impact,
        }


def _make_fomc_event(start_utc: datetime | None = None, impact: int = 3, date_start: date | None = None, date_end: date | None = None, epoch: int | None = None):
    """Helper to create a normalized FOMC event."""
    if start_utc is not None:
        if epoch is None:
            epoch = int(start_utc.timestamp())
        return {
            "source": "FOMC",
            "currency": "USD",
            "url": "http://fomc",
            "title": "FOMC Meeting",
            "epoch": epoch,
            "start_utc": start_utc,
            "date_start": date_start or start_utc.astimezone(NY_TZ).date(),
            "date_end": date_end or start_utc.astimezone(NY_TZ).date(),
            "impact": impact,
        }
    else:
        d = date_start or date(2026, 1, 28)
        return {
            "source": "FOMC",
            "currency": "USD",
            "url": "http://fomc",
            "title": "FOMC Meeting",
            "epoch": None,
            "start_utc": None,
            "date_start": d,
            "date_end": date_end or d,
            "impact": impact,
        }


# Healthy events dated 2026-01-01 (far outside any window from now=2026-01-15)
BENIGN_ECB = _make_ecb_event(start_utc=datetime(2026, 1, 1, 10, 0, tzinfo=UTC))
BENIGN_FOMC = _make_fomc_event(start_utc=datetime(2026, 1, 1, 19, 0, tzinfo=UTC))

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize("bea_events", [
    pytest.param(None, id="BEA_None"),
    pytest.param([], id="BEA_empty_list"),
    pytest.param("OMITTED", id="BEA_key_omitted"),
])
def test_bea_missing_blocks_eurusd_not_eurgbp(bea_events):
    """BEA missing (None/[]/omitted) blocks EURUSD (USD pair) but not EURGBP (no USD)."""
    # Build events_by_source with healthy ECB/FOMC, varying BEA
    events_by_source = {"ECB": [BENIGN_ECB], "FOMC": [BENIGN_FOMC]}
    if bea_events != "OMITTED":
        events_by_source["BEA"] = bea_events

    # EURUSD: has USD -> requires BEA -> blocked with source_unavailable
    result_eurusd = evaluate_official_demo_gate("EURUSD", NOW, events_by_source)
    assert result_eurusd["block_new_entries"] is True, f"EURUSD should block for {bea_events}"
    assert result_eurusd["status"] == "blocked"
    codes = [r["code"] for r in result_eurusd["reasons"]]
    assert "source_unavailable" in codes, f"EURUSD missing source_unavailable for {bea_events}"
    # Verify the unavailable source is BEA
    bea_reasons = [r for r in result_eurusd["reasons"] if r["code"] == "source_unavailable" and r["source"] == "BEA"]
    assert len(bea_reasons) == 1, f"EURUSD should have BEA source_unavailable for {bea_events}"

    # EURGBP: no USD -> BEA irrelevant -> clear
    result_eurgbp = evaluate_official_demo_gate("EURGBP", NOW, events_by_source)
    assert result_eurgbp["block_new_entries"] is False, f"EURGBP should clear for {bea_events}"
    assert result_eurgbp["status"] == "clear"

# Healthy BEA event dated 2026-01-01 (far outside any window from now=2026-01-15)
BENIGN_BEA = _make_fomc_event(start_utc=datetime(2026, 1, 1, 13, 30, tzinfo=UTC))
BENIGN_BEA["source"] = "BEA"
BENIGN_BEA["currency"] = "USD"
BENIGN_BEA["url"] = "http://bea"
BENIGN_BEA["title"] = "BEA Release"


@pytest.mark.parametrize("fomc_events", [
    pytest.param(None, id="FOMC_None"),
    pytest.param([], id="FOMC_empty_list"),
    pytest.param("OMITTED", id="FOMC_key_omitted"),
])
def test_fomc_missing_blocks_eurusd_not_eurgbp(fomc_events):
    """FOMC missing (None/[]/omitted) blocks EURUSD (USD pair) but not EURGBP (no USD)."""
    # Build events_by_source with healthy ECB/BEA, varying FOMC
    events_by_source = {"ECB": [BENIGN_ECB], "BEA": [BENIGN_BEA]}
    if fomc_events != "OMITTED":
        events_by_source["FOMC"] = fomc_events

    # EURUSD: has USD -> requires FOMC -> blocked with source_unavailable
    result_eurusd = evaluate_official_demo_gate("EURUSD", NOW, events_by_source)
    assert result_eurusd["block_new_entries"] is True, f"EURUSD should block for {fomc_events}"
    assert result_eurusd["status"] == "blocked"
    codes = [r["code"] for r in result_eurusd["reasons"]]
    assert "source_unavailable" in codes, f"EURUSD missing source_unavailable for {fomc_events}"
    # Verify the unavailable source is FOMC
    fomc_reasons = [r for r in result_eurusd["reasons"] if r["code"] == "source_unavailable" and r["source"] == "FOMC"]
    assert len(fomc_reasons) == 1, f"EURUSD should have FOMC source_unavailable for {fomc_events}"

    # EURGBP: no USD -> FOMC irrelevant -> clear
    result_eurgbp = evaluate_official_demo_gate("EURGBP", NOW, events_by_source)
    assert result_eurgbp["block_new_entries"] is False, f"EURGBP should clear for {fomc_events}"
    assert result_eurgbp["status"] == "clear"


@pytest.mark.parametrize("ecb_events", [
    pytest.param(None, id="ECB_None"),
    pytest.param([], id="ECB_empty_list"),
    pytest.param("OMITTED", id="ECB_key_omitted"),
])
def test_ecb_missing_blocks_eurusd_not_usdjpy(ecb_events):
    """ECB missing (None/[]/omitted) blocks EURUSD (EUR pair) but not USDJPY (no EUR)."""
    # Build events_by_source with healthy FOMC/BEA, varying ECB
    events_by_source = {"FOMC": [BENIGN_FOMC], "BEA": [BENIGN_BEA]}
    if ecb_events != "OMITTED":
        events_by_source["ECB"] = ecb_events

    # EURUSD: has EUR -> requires ECB -> blocked with source_unavailable
    result_eurusd = evaluate_official_demo_gate("EURUSD", NOW, events_by_source)
    assert result_eurusd["block_new_entries"] is True, f"EURUSD should block for {ecb_events}"
    assert result_eurusd["status"] == "blocked"
    codes = [r["code"] for r in result_eurusd["reasons"]]
    assert "source_unavailable" in codes, f"EURUSD missing source_unavailable for {ecb_events}"
    # Verify the unavailable source is ECB
    ecb_reasons = [r for r in result_eurusd["reasons"] if r["code"] == "source_unavailable" and r["source"] == "ECB"]
    assert len(ecb_reasons) == 1, f"EURUSD should have ECB source_unavailable for {ecb_events}"

    # USDJPY: no EUR -> ECB irrelevant -> clear
    result_usdjpy = evaluate_official_demo_gate("USDJPY", NOW, events_by_source)
    assert result_usdjpy["block_new_entries"] is False, f"USDJPY should clear for {ecb_events}"
    assert result_usdjpy["status"] == "clear"
