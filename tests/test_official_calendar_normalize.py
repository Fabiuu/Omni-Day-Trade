"""Tests for normalize_official_events — pure hand-dicts and existing fixtures via parsers."""

import pytest
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from engine.data.official_calendar_normalize import normalize_official_events
from engine.data.economic_calendar import parse_ecb_statistical_calendar, parse_fomc_calendar
from engine.data.bea_calendar import parse_bea_calendar
from pathlib import Path


# Fixtures
ECB_FIXTURE = Path("tests/fixtures/ecb-stats-calendar.html").read_text(encoding="utf-8")
FOMC_FIXTURE = Path("tests/fixtures/fomc-full-20261118.html").read_text(encoding="utf-8")
BEA_FIXTURE = Path("tests/fixtures/bea_calendar.html").read_text(encoding="utf-8")


class TestNormalizeNoneAndEmpty:
    """None and empty list return None (no data)."""

    @pytest.mark.parametrize("source", ["ECB", "FOMC", "BEA"])
    def test_none_returns_none(self, source):
        assert normalize_official_events(source, None) is None

    @pytest.mark.parametrize("source", ["ECB", "FOMC", "BEA"])
    def test_empty_list_returns_none(self, source):
        assert normalize_official_events(source, []) is None


class TestUnknownSource:
    """Unknown source raises ValueError."""

    def test_unknown_source_raises(self):
        with pytest.raises(ValueError, match="unknown source"):
            normalize_official_events("UNKNOWN", [{"title": "x"}])


class TestInputValidation:
    """Input must be list of dicts; malformed raises ValueError."""

    @pytest.mark.parametrize("source", ["ECB", "FOMC", "BEA"])
    def test_not_a_list_raises(self, source):
        with pytest.raises(ValueError, match="events must be a list"):
            normalize_official_events(source, "not a list")

    @pytest.mark.parametrize("source", ["ECB", "FOMC", "BEA"])
    def test_non_dict_element_raises(self, source):
        with pytest.raises(ValueError, match="not a dict"):
            normalize_official_events(source, [{"title": "x"}, "not a dict"])


class TestSourceCurrencyValidation:
    """Source/currency must match expected."""

    def test_ecb_wrong_currency_raises(self):
        events = [{
            "title": "Test", "epoch": 1000, "start_utc": 1000,
            "currency": "USD", "source": "ECB", "url": "http://ecb",
            "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="currency must be EUR"):
            normalize_official_events("ECB", events)

    def test_ecb_wrong_source_raises(self):
        events = [{
            "title": "Test", "epoch": 1000, "start_utc": 1000,
            "currency": "EUR", "source": "FOMC", "url": "http://ecb",
            "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="source must be ECB"):
            normalize_official_events("ECB", events)

    def test_fomc_wrong_currency_raises(self):
        events = [{
            "title": "Test", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "currency": "EUR", "source": "FOMC", "url": "http://fomc",
            "epoch": None, "start_utc": None
        }]
        with pytest.raises(ValueError, match="currency must be USD"):
            normalize_official_events("FOMC", events)

    def test_bea_wrong_currency_raises(self):
        events = [{
            "title": "Test", "date_start": "2026-01-01", "date_end": "2026-01-01",
            "currency": "EUR", "source": "BEA", "url": "http://bea",
            "epoch": None, "start_utc": None
        }]
        with pytest.raises(ValueError, match="currency must be USD"):
            normalize_official_events("BEA", events)


class TestRequiredFields:
    """Validate nonempty title, url."""

    def test_ecb_missing_title_raises(self):
        events = [{"epoch": 1000, "start_utc": 1000, "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)}]
        with pytest.raises(ValueError, match="nonempty title"):
            normalize_official_events("ECB", events)

    def test_ecb_empty_title_raises(self):
        events = [{"title": "", "epoch": 1000, "start_utc": 1000, "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)}]
        with pytest.raises(ValueError, match="nonempty title"):
            normalize_official_events("ECB", events)

    def test_ecb_missing_url_raises(self):
        events = [{"title": "Test", "epoch": 1000, "start_utc": 1000, "currency": "EUR", "source": "ECB", "date": date(2026, 1, 1)}]
        with pytest.raises(ValueError, match="nonempty url"):
            normalize_official_events("ECB", events)

    def test_fomc_missing_title_raises(self):
        events = [{"date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28), "currency": "USD", "source": "FOMC", "url": "http://fomc"}]
        with pytest.raises(ValueError, match="nonempty title"):
            normalize_official_events("FOMC", events)

    def test_bea_missing_url_raises(self):
        events = [{"title": "Test", "date_start": "2026-01-01", "date_end": "2026-01-01", "currency": "USD", "source": "BEA", "epoch": None, "start_utc": None}]
        with pytest.raises(ValueError, match="nonempty url"):
            normalize_official_events("BEA", events)


class TestECBNormalization:
    """ECB: epoch/start_utc equal int UTC seconds, date -> date_start/date_end."""

    def test_ecb_basic_normalization(self):
        events = [{
            "title": "ECB Meeting", "epoch": 1770000000, "start_utc": 1770000000,
            "currency": "EUR", "source": "ECB", "url": "http://ecb",
            "date": date(2026, 1, 15), "timezone": "Europe/Berlin",
            "status": "confirmed", "impact": 3
        }]
        result = normalize_official_events("ECB", events)
        assert len(result) == 1
        e = result[0]
        assert e["title"] == "ECB Meeting"
        assert e["epoch"] == 1770000000
        assert isinstance(e["start_utc"], datetime)
        assert e["start_utc"].tzinfo == timezone.utc
        assert e["start_utc"].timestamp() == 1770000000
        assert e["date_start"] == date(2026, 1, 15)
        assert e["date_end"] == date(2026, 1, 15)
        assert e["currency"] == "EUR"
        assert e["source"] == "ECB"
        # Original fields preserved
        assert e["timezone"] == "Europe/Berlin"
        assert e["status"] == "confirmed"
        assert e["impact"] == 3

    def test_ecb_epoch_start_utc_mismatch_raises(self):
        events = [{
            "title": "Test", "epoch": 1000, "start_utc": 2000,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="different instants"):
            normalize_official_events("ECB", events)

    def test_ecb_one_known_one_none_raises(self):
        events = [{
            "title": "Test", "epoch": 1000, "start_utc": None,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="both be known or both be None"):
            normalize_official_events("ECB", events)

    def test_ecb_nonfinite_epoch_raises(self):
        events = [{
            "title": "Test", "epoch": float("inf"), "start_utc": float("inf"),
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="finite"):
            normalize_official_events("ECB", events)

    def test_ecb_bool_epoch_raises(self):
        events = [{
            "title": "Test", "epoch": True, "start_utc": True,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="finite"):
            normalize_official_events("ECB", events)

    def test_ecb_naive_start_utc_raises(self):
        events = [{
            "title": "Test", "epoch": 1000, "start_utc": datetime(2026, 1, 1),
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 1)
        }]
        with pytest.raises(ValueError, match="timezone-aware"):
            normalize_official_events("ECB", events)

    def test_ecb_original_not_mutated(self):
        original = [{
            "title": "Test", "epoch": 1770000000, "start_utc": 1770000000,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 15)
        }]
        normalize_official_events("ECB", original)
        # Original should have int start_utc, not datetime
        assert original[0]["start_utc"] == 1770000000
        assert isinstance(original[0]["start_utc"], int)

    def test_ecb_datetime_date_rejected(self):
        """ECB date must be date, not datetime."""
        events = [{
            "title": "Test", "epoch": 1770000000, "start_utc": 1770000000,
            "currency": "EUR", "source": "ECB", "url": "http://ecb",
            "date": datetime(2026, 1, 15, 10, 0)
        }]
        with pytest.raises(ValueError, match="must be date, not datetime"):
            normalize_official_events("ECB", events)

    def test_ecb_exact_equality_required(self):
        """Epoch and start_utc must match exactly, even 0.5s difference rejected."""
        # Create a datetime and compute exact epoch
        dt = datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
        exact_epoch = int(dt.timestamp())
        # Off by 1 second
        events = [{
            "title": "Test", "epoch": exact_epoch + 1, "start_utc": exact_epoch,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 15)
        }]
        with pytest.raises(ValueError, match="different instants"):
            normalize_official_events("ECB", events)


class TestFOMCNormalization:
    """FOMC: date_start/date_end as date, unknown epoch/start_utc -> time_unknown unless policy_derived."""

    def test_fomc_basic_unknown_time(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "timezone": "America/New_York",
            "time_status": "unknown", "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "status": "tentative", "impact": 3
        }]
        result = normalize_official_events("FOMC", events)
        assert len(result) == 1
        e = result[0]
        assert e["date_start"] == date(2026, 1, 27)
        assert e["date_end"] == date(2026, 1, 28)
        assert e["epoch"] is None
        assert e["start_utc"] is None
        assert e["time_status"] == "time_unknown"  # Normal meetings lack kind/scheduled -> time_unknown
        assert e["currency"] == "USD"
        # Original fields preserved
        assert e["timezone"] == "America/New_York"
        assert e["status"] == "tentative"
        assert e["impact"] == 3

    def test_fomc_date_string_iso_parsed(self):
        events = [{
            "title": "FOMC meeting", "date_start": "2026-01-27", "date_end": "2026-01-28",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc"
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["date_start"] == date(2026, 1, 27)
        assert result[0]["date_end"] == date(2026, 1, 28)

    def test_fomc_compact_date_rejected(self):
        """Compact YYYYMMDD must be rejected."""
        events = [{
            "title": "FOMC meeting", "date_start": "20260127", "date_end": "20260128",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc"
        }]
        with pytest.raises(ValueError, match="valid ISO date"):
            normalize_official_events("FOMC", events)

    def test_fomc_date_inverted_raises(self):
        events = [{
            "title": "Test", "date_start": date(2026, 1, 28), "date_end": date(2026, 1, 27),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC", "url": "http://fomc"
        }]
        with pytest.raises(ValueError, match="date_start must not be after date_end"):
            normalize_official_events("FOMC", events)

    def test_fomc_known_epoch_zero_valid(self):
        """epoch=0 is valid if both epoch and start_utc given and consistent."""
        events = [{
            "title": "Test", "date_start": date(1970, 1, 1), "date_end": date(1970, 1, 1),
            "epoch": 0, "start_utc": datetime(1970, 1, 1, tzinfo=timezone.utc),
            "currency": "USD", "source": "FOMC", "url": "http://fomc"
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["epoch"] == 0
        assert result[0]["start_utc"] == datetime(1970, 1, 1, tzinfo=timezone.utc)

    def test_fomc_known_timestamps_preserved_not_overridden(self):
        """Known FOMC timestamps remain validated, not overridden by policy."""
        # Build datetime and compute matching epoch
        dt = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc)
        epoch = int(dt.timestamp())
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": epoch, "start_utc": dt,
            "currency": "USD", "source": "FOMC", "url": "http://fomc",
            "kind": "regular", "scheduled": True,
            "time_status": "unknown"  # Original from parser
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["epoch"] == epoch
        assert result[0]["start_utc"] == dt
        # Policy NOT applied because timestamps already known
        assert result[0]["time_status"] == "unknown"  # Original preserved


class TestFOMCPolicyDerived:
    """FOMC: explicit eligible (regular+scheduled+consecutive) uses fed_policy for EST/EDT."""

    @pytest.mark.parametrize("date_start,date_end,expected_utc", [
        (date(2026, 1, 27), date(2026, 1, 28), datetime(2026, 1, 28, 19, 0, tzinfo=timezone.utc)),  # Winter EST
        (date(2026, 6, 16), date(2026, 6, 17), datetime(2026, 6, 17, 18, 0, tzinfo=timezone.utc)),  # Summer EDT
    ])
    def test_fomc_regular_scheduled_consecutive_policy_derived(self, date_start, date_end, expected_utc):
        events = [{
            "title": "FOMC meeting", "date_start": date_start, "date_end": date_end,
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "regular", "scheduled": True
        }]
        result = normalize_official_events("FOMC", events)
        e = result[0]
        assert e["epoch"] == int(expected_utc.timestamp())
        assert e["start_utc"] == expected_utc
        assert e["time_status"] == "policy_derived"
        assert e["time_source"] == "fed_policy"
        assert e["time_source_url"] == "https://www.federalreserve.gov/newsevents/pressreleases/monetary20250905a.htm"
        # event.url preserved
        assert e["url"] == "http://fomc"

    def test_fomc_non_regular_stays_unknown(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "unscheduled", "scheduled": True
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"
        assert result[0]["epoch"] is None

    def test_fomc_not_scheduled_stays_unknown(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "regular", "scheduled": False
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"

    def test_fomc_scheduled_none_stays_unknown(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "regular", "scheduled": None
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"

    def test_fomc_single_day_stays_unknown(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 28), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "regular", "scheduled": True
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"

    def test_fomc_notation_vote_stays_unknown(self):
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 28), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc", "kind": "notation_vote", "scheduled": True
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"

    def test_fomc_missing_kind_scheduled_stays_unknown(self):
        """Normal parser output lacks kind/scheduled -> time_unknown."""
        events = [{
            "title": "FOMC meeting", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC",
            "url": "http://fomc"
        }]
        result = normalize_official_events("FOMC", events)
        assert result[0]["time_status"] == "time_unknown"


class TestBEANormalization:
    """BEA: date strings -> date, epoch/start_utc normalized to UTC datetime."""

    def _make_bea_event(self, epoch=None, start_utc=None):
        """Helper that emits matching epoch+datetime or both None."""
        if epoch is None and start_utc is None:
            return {
                "title": "GDP Release", "date_start": "2026-01-15", "date_end": "2026-01-15",
                "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea",
                "time_status": "scheduled", "time_source": "bea_schedule", "impact": 0
            }
        elif epoch is not None and start_utc is not None:
            return {
                "title": "GDP Release", "date_start": "2026-01-15", "date_end": "2026-01-15",
                "epoch": epoch, "start_utc": start_utc, "currency": "USD", "source": "BEA", "url": "http://bea",
                "time_status": "scheduled", "time_source": "bea_schedule", "impact": 0
            }
        else:
            raise ValueError("Helper requires both epoch and start_utc or both None")

    def test_bea_basic_scheduled(self):
        dt = datetime(2026, 1, 15, 13, 30, tzinfo=timezone.utc)
        epoch = int(dt.timestamp())
        events = [self._make_bea_event(epoch=epoch, start_utc=dt)]
        result = normalize_official_events("BEA", events)
        e = result[0]
        assert e["date_start"] == date(2026, 1, 15)
        assert e["date_end"] == date(2026, 1, 15)
        assert e["epoch"] == epoch
        assert e["start_utc"] == dt
        assert e["time_status"] == "scheduled"

    def test_bea_date_string_parsed(self):
        events = [{
            "title": "Test", "date_start": "2026-06-15", "date_end": "2026-06-15",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        result = normalize_official_events("BEA", events)
        assert result[0]["date_start"] == date(2026, 6, 15)
        assert result[0]["date_end"] == date(2026, 6, 15)

    def test_bea_date_object_preserved(self):
        events = [{
            "title": "Test", "date_start": date(2026, 6, 15), "date_end": date(2026, 6, 15),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        result = normalize_official_events("BEA", events)
        assert result[0]["date_start"] == date(2026, 6, 15)

    def test_bea_datetime_date_rejected(self):
        """Date must be date or ISO string, not datetime. Provide valid timestamps first."""
        dt = datetime(2026, 6, 15, 13, 30, tzinfo=timezone.utc)
        epoch = int(dt.timestamp())
        events = [{
            "title": "Test", "date_start": datetime(2026, 6, 15), "date_end": datetime(2026, 6, 15),
            "epoch": epoch, "start_utc": dt, "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        with pytest.raises(ValueError, match="must be valid ISO date"):
            normalize_official_events("BEA", events)

    def test_bea_compact_date_rejected(self):
        """Compact YYYYMMDD must be rejected."""
        events = [{
            "title": "Test", "date_start": "20260615", "date_end": "20260615",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        with pytest.raises(ValueError, match="valid ISO date"):
            normalize_official_events("BEA", events)

    def test_bea_unknown_time_preserved(self):
        events = [{
            "title": "Test", "date_start": "2026-01-15", "date_end": "2026-01-15",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA",
            "url": "http://bea", "time_status": "time_unknown"
        }]
        result = normalize_official_events("BEA", events)
        assert result[0]["epoch"] is None
        assert result[0]["start_utc"] is None
        assert result[0]["time_status"] == "time_unknown"

    def test_bea_start_utc_aware_converted_to_utc(self):
        """If start_utc is aware but not UTC, convert to UTC and epoch must match."""
        ny_tz = ZoneInfo("America/New_York")
        dt_ny = datetime(2026, 1, 15, 8, 30, tzinfo=ny_tz)
        dt_utc = dt_ny.astimezone(timezone.utc)
        epoch = int(dt_utc.timestamp())
        events = [self._make_bea_event(epoch=epoch, start_utc=dt_ny)]
        result = normalize_official_events("BEA", events)
        e = result[0]
        assert e["start_utc"].tzinfo == timezone.utc
        assert e["start_utc"] == dt_utc
        assert e["epoch"] == epoch

    def test_bea_naive_start_utc_raises(self):
        events = [{
            "title": "Test", "date_start": "2026-01-15", "date_end": "2026-01-15",
            "epoch": 1000, "start_utc": datetime(2026, 1, 15, 8, 30),  # naive
            "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        with pytest.raises(ValueError, match="timezone-aware"):
            normalize_official_events("BEA", events)

    def test_bea_one_known_one_none_raises(self):
        """BEA requires both epoch and start_utc or both None."""
        events = [{
            "title": "Test", "date_start": "2026-01-15", "date_end": "2026-01-15",
            "epoch": 1000, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea"
        }]
        with pytest.raises(ValueError, match="both be known or both be None"):
            normalize_official_events("BEA", events)


class TestDeepCopyAndNoMutation:
    """Return deepcopy, original not mutated."""

    def test_ecb_nested_metadata_not_mutated(self):
        original = [{
            "title": "Test", "epoch": 1770000000, "start_utc": 1770000000,
            "currency": "EUR", "source": "ECB", "url": "http://ecb", "date": date(2026, 1, 15),
            "meta": {"nested": {"key": "value"}}
        }]
        result = normalize_official_events("ECB", original)
        result[0]["meta"]["nested"]["key"] = "mutated"
        assert original[0]["meta"]["nested"]["key"] == "value"

    def test_fomc_nested_metadata_not_mutated(self):
        original = [{
            "title": "Test", "date_start": date(2026, 1, 27), "date_end": date(2026, 1, 28),
            "epoch": None, "start_utc": None, "currency": "USD", "source": "FOMC", "url": "http://fomc",
            "meta": {"nested": {"key": "value"}}
        }]
        result = normalize_official_events("FOMC", original)
        result[0]["meta"]["nested"]["key"] = "mutated"
        assert original[0]["meta"]["nested"]["key"] == "value"

    def test_bea_nested_metadata_not_mutated(self):
        original = [{
            "title": "Test", "date_start": "2026-01-15", "date_end": "2026-01-15",
            "epoch": None, "start_utc": None, "currency": "USD", "source": "BEA", "url": "http://bea",
            "meta": {"nested": {"key": "value"}}
        }]
        result = normalize_official_events("BEA", original)
        result[0]["meta"]["nested"]["key"] = "mutated"
        assert original[0]["meta"]["nested"]["key"] == "value"


class TestFixturesViaParsers:
    """Real parser output normalization and UTC type equivalence."""

    def test_ecb_fixture_normalization(self):
        events = parse_ecb_statistical_calendar(ECB_FIXTURE)
        result = normalize_official_events("ECB", events)
        assert len(result) > 0
        for e in result:
            assert e["currency"] == "EUR"
            assert e["source"] == "ECB"
            assert isinstance(e["date_start"], date)
            assert isinstance(e["date_end"], date)
            assert e["date_start"] == e["date_end"]
            if e["epoch"] is not None:
                assert isinstance(e["start_utc"], datetime)
                assert e["start_utc"].tzinfo == timezone.utc
                assert e["start_utc"].timestamp() == e["epoch"]

    def test_fomc_fixture_normalization(self):
        events = parse_fomc_calendar(FOMC_FIXTURE)
        result = normalize_official_events("FOMC", events)
        assert len(result) > 0
        for e in result:
            assert e["currency"] == "USD"
            assert e["source"] == "FOMC"
            assert isinstance(e["date_start"], date)
            assert isinstance(e["date_end"], date)
            assert e["date_start"] <= e["date_end"]
            # All FOMC events from fixture have unknown epoch
            assert e["epoch"] is None
            assert e["start_utc"] is None
            # Parser sets time_status="unknown", normalizer converts to "time_unknown"
            assert e["time_status"] == "time_unknown"

    def test_bea_fixture_normalization(self):
        events = parse_bea_calendar(BEA_FIXTURE)
        result = normalize_official_events("BEA", events)
        assert len(result) == 10
        for e in result:
            assert e["currency"] == "USD"
            assert e["source"] == "BEA"
            assert isinstance(e["date_start"], date)
            assert isinstance(e["date_end"], date)
            assert e["date_start"] == e["date_end"]
            if e["time_status"] == "scheduled":
                assert isinstance(e["start_utc"], datetime)
                assert e["start_utc"].tzinfo == timezone.utc
                assert e["epoch"] == int(e["start_utc"].timestamp())
            else:
                assert e["epoch"] is None
                assert e["start_utc"] is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
