"""Tests for engine.data.fed_policy.compute_statement_time."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from engine.data.fed_policy import compute_statement_time, SOURCE_URL


NY_TZ = ZoneInfo("America/New_York")
UTC_TZ = timezone.utc


def _utc_dt(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC_TZ)


class TestEligibleRegularTwoDay:
    """Eligible: kind=regular, scheduled=True, consecutive 2 days."""

    def test_spring_before_dst_mar6_end_2026(self):
        # Mar 5-6, 2026: DST starts Mar 8, so 14:00 EST = 19:00 UTC
        # date_end = Mar 6 (Friday)
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="regular",
            scheduled=True,
        )
        assert res["time_status"] == "policy_derived"
        assert res["time_source"] == "fed_policy"
        assert res["source_url"] == SOURCE_URL
        # 14:00 EST (UTC-5) = 19:00 UTC
        assert res["start_utc"] == _utc_dt(2026, 3, 6, 19)
        assert res["epoch"] == int(_utc_dt(2026, 3, 6, 19).timestamp())

    def test_spring_after_dst_mar9_end_2026(self):
        # Mar 9-10, 2026: DST started Mar 8, so 14:00 EDT = 18:00 UTC
        # date_end = Mar 10 (Tuesday)
        res = compute_statement_time(
            date(2026, 3, 9),
            date(2026, 3, 10),
            kind="regular",
            scheduled=True,
        )
        assert res["time_status"] == "policy_derived"
        # 14:00 EDT (UTC-4) = 18:00 UTC
        assert res["start_utc"] == _utc_dt(2026, 3, 10, 18)
        assert res["epoch"] == int(_utc_dt(2026, 3, 10, 18).timestamp())

    def test_fall_before_dst_end_oct30_end_2026(self):
        # Oct 29-30, 2026: DST ends Nov 1, so 14:00 EDT = 18:00 UTC
        # date_end = Oct 30 (Friday)
        res = compute_statement_time(
            date(2026, 10, 29),
            date(2026, 10, 30),
            kind="regular",
            scheduled=True,
        )
        assert res["time_status"] == "policy_derived"
        # 14:00 EDT (UTC-4) = 18:00 UTC
        assert res["start_utc"] == _utc_dt(2026, 10, 30, 18)
        assert res["epoch"] == int(_utc_dt(2026, 10, 30, 18).timestamp())

    def test_fall_after_dst_end_nov2_end_2026(self):
        # Nov 2-3, 2026: DST ended Nov 1, so 14:00 EST = 19:00 UTC
        # date_end = Nov 3 (Tuesday)
        res = compute_statement_time(
            date(2026, 11, 2),
            date(2026, 11, 3),
            kind="regular",
            scheduled=True,
        )
        assert res["time_status"] == "policy_derived"
        # 14:00 EST (UTC-5) = 19:00 UTC
        assert res["start_utc"] == _utc_dt(2026, 11, 3, 19)
        assert res["epoch"] == int(_utc_dt(2026, 11, 3, 19).timestamp())


class TestIneligible:
    """Ineligible cases -> epoch=None, time_status=time_unknown."""

    def test_notation_vote_kind(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="notation_vote",
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["start_utc"] is None
        assert res["time_status"] == "time_unknown"

    def test_unscheduled(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="regular",
            scheduled=False,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_unknown_kind(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="unknown",
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_single_day_meeting(self):
        # start == end (not 2 days)
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 5),
            kind="regular",
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_more_than_two_days(self):
        # 3 days gap
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 8),
            kind="regular",
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_reversed_dates(self):
        # end before start
        res = compute_statement_time(
            date(2026, 3, 6),
            date(2026, 3, 5),
            kind="regular",
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_missing_kind(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind=None,
            scheduled=True,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_missing_scheduled(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="regular",
            scheduled=None,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"

    def test_scheduled_false(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="regular",
            scheduled=False,
        )
        assert res["epoch"] is None
        assert res["time_status"] == "time_unknown"


class TestTypeValidation:
    """Invalid types raise ValueError."""

    def test_date_start_not_date(self):
        with pytest.raises(ValueError, match="date_start must be a date"):
            compute_statement_time(
                "2026-03-05",  # type: ignore[arg-type]
                date(2026, 3, 6),
                kind="regular",
                scheduled=True,
            )

    def test_date_end_not_date(self):
        with pytest.raises(ValueError, match="date_end must be a date"):
            compute_statement_time(
                date(2026, 3, 5),
                "2026-03-06",  # type: ignore[arg-type]
                kind="regular",
                scheduled=True,
            )

    @pytest.mark.parametrize(
        "date_start,date_end",
        [
            # datetime in start
            (datetime(2026, 3, 5), date(2026, 3, 6)),
            (datetime(2026, 3, 5, 10, 30), date(2026, 3, 6)),
            (datetime(2026, 3, 5, tzinfo=timezone.utc), date(2026, 3, 6)),
            (datetime(2026, 3, 5, 10, 30, tzinfo=timezone.utc), date(2026, 3, 6)),
            # datetime in end
            (date(2026, 3, 5), datetime(2026, 3, 6)),
            (date(2026, 3, 5), datetime(2026, 3, 6, 10, 30)),
            (date(2026, 3, 5), datetime(2026, 3, 6, tzinfo=timezone.utc)),
            (date(2026, 3, 5), datetime(2026, 3, 6, 10, 30, tzinfo=timezone.utc)),
            # datetime in both
            (datetime(2026, 3, 5), datetime(2026, 3, 6)),
            (datetime(2026, 3, 5, 10, 30), datetime(2026, 3, 6, 10, 30)),
            (datetime(2026, 3, 5, tzinfo=timezone.utc), datetime(2026, 3, 6, tzinfo=timezone.utc)),
            (datetime(2026, 3, 5, 10, 30, tzinfo=timezone.utc), datetime(2026, 3, 6, 10, 30, tzinfo=timezone.utc)),
        ],
    )
    def test_datetime_rejected(self, date_start, date_end):
        with pytest.raises(ValueError, match="must be a date, not datetime"):
            compute_statement_time(
                date_start,
                date_end,
                kind="regular",
                scheduled=True,
            )

    def test_kind_not_str(self):
        with pytest.raises(ValueError, match="kind must be str or None"):
            compute_statement_time(
                date(2026, 3, 5),
                date(2026, 3, 6),
                kind=123,  # type: ignore[arg-type]
                scheduled=True,
            )

    def test_scheduled_not_bool(self):
        with pytest.raises(ValueError, match="scheduled must be bool or None"):
            compute_statement_time(
                date(2026, 3, 5),
                date(2026, 3, 6),
                kind="regular",
                scheduled="yes",  # type: ignore[arg-type]
            )


class TestImmutability:
    """Inputs must not be mutated."""

    def test_dates_unchanged(self):
        d1 = date(2026, 3, 5)
        d2 = date(2026, 3, 6)
        compute_statement_time(d1, d2, kind="regular", scheduled=True)
        assert d1 == date(2026, 3, 5)
        assert d2 == date(2026, 3, 6)


class TestReturnStructure:
    """Verify all keys present and correct types."""

    def test_eligible_has_all_keys(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="regular",
            scheduled=True,
        )
        assert set(res.keys()) == {"epoch", "start_utc", "time_source", "time_status", "source_url"}
        assert isinstance(res["epoch"], int)
        assert isinstance(res["start_utc"], datetime)
        assert res["start_utc"].tzinfo is UTC_TZ
        assert res["time_source"] == "fed_policy"
        assert res["time_status"] == "policy_derived"
        assert res["source_url"] == SOURCE_URL

    def test_ineligible_has_all_keys(self):
        res = compute_statement_time(
            date(2026, 3, 5),
            date(2026, 3, 6),
            kind="notation_vote",
            scheduled=True,
        )
        assert set(res.keys()) == {"epoch", "start_utc", "time_source", "time_status", "source_url"}
        assert res["epoch"] is None
        assert res["start_utc"] is None
        assert res["time_source"] == "fed_policy"
        assert res["time_status"] == "time_unknown"
        assert res["source_url"] == SOURCE_URL
