"""Adversarial audit tests for forex_sentiment.py (T93).

INDEPENDENT OFFLINE AUDIT of T84 forex_sentiment.py.
NO EDITS to the module under test.
Tests encode REQUIRED safety behavior — failures reveal gaps.
All data is SYNTHETIC and labeled as such.
No network, no credentials, no orders, no PC access.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Any

import pytest

from engine.data.forex_sentiment import (
    parse_fxnewsbias_json,
    parse_cftc_cot_csv,
    build_fxnewsbias_context,
    build_cftc_cot_context,
    FXNewsBiasPayload,
    FXNewsBiasRecord,
    COTRecord,
    ForexSentimentContext,
    AssetClass,
    FXNewsBiasQueryTracker,
    SYNTHETIC_SYMBOLS,
    EXPECTED_CURRENCIES,
    VALID_FOREX_PAIRS,
    FXNB_MAX_AGE_HOURS,
    COT_MAX_AGE_DAYS,
)
from engine.data.market_domain import MarketDomain


# ──────────────────────────────────────────────────────────────────────
# SYNTHETIC TEST DATA (all labeled)
# ──────────────────────────────────────────────────────────────────────

GENERATED_AT = datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc)
PUBLISHED_AT = datetime(2026, 8, 21, 15, 30, 0, tzinfo=timezone.utc)
OBSERVED_AT = datetime(2026, 8, 21, 16, 0, 0, tzinfo=timezone.utc)

SYNTHETIC_FXNB_JSON = f"""{{
    "schema": "fxnb.sentiment.v1",
    "generated_at": "{GENERATED_AT.isoformat().replace('+00:00', 'Z')}",
    "next_update_expected": "2026-08-21T12:00:00Z",
    "attribution": {{"required": true, "text": "Data by FXNewsBias", "url": "https://fxnewsbias.com"}},
    "delayed": true,
    "delay_hours": 3,
    "data": [
        {{"currency": "USD", "score": 72, "bias": "Bullish", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "EUR", "score": 45, "bias": "Bearish", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "GBP", "score": 55, "bias": "Neutral", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "JPY", "score": 60, "bias": "Bullish", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "AUD", "score": 40, "bias": "Bearish", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "CAD", "score": 50, "bias": "Neutral", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "CHF", "score": 65, "bias": "Bullish", "updated_at": "2026-08-21T09:00:00Z"}},
        {{"currency": "NZD", "score": 35, "bias": "Bearish", "updated_at": "2026-08-21T09:00:00Z"}}
    ]
}}"""

SYNTHETIC_COT_CSV = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,noncomm_spread,comm_long,comm_short,total_long,total_short,publication_source_url
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,090741,BRITISH POUND - CHICAGO MERCANTILE EXCHANGE,45000,32000,5000,60000,75000,105000,107000,https://example.invalid/synthetic-report
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,099741,EURO FX - CHICAGO MERCANTILE EXCHANGE,50000,40000,3000,70000,80000,120000,120000,https://example.invalid/synthetic-report
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,SP500,S&P 500 INDEX - CHICAGO MERCANTILE EXCHANGE,60000,45000,2000,80000,90000,140000,135000,https://example.invalid/synthetic-report
"""

FOREX_WHITELIST = frozenset(["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "EURGBP"])
INDEX_MAPPING = {"SPX": "SP500", "NDX": "NASDAQ100"}
SYMBOL_TO_MARKET_CODE = {
    "EURUSD": "099741",
    "GBPUSD": "090741",
    "USDJPY": "097741",
    "SPX": "SP500",
}


# ──────────────────────────────────────────────────────────────────────
# 1. MALFORMED TYPES — constructor bypass via wrong types
# ──────────────────────────────────────────────────────────────────────

class TestMalformedTypes:
    """Adversarial: pass wrong types to constructors/parsers to bypass validation."""

    def test_fxnb_score_as_float_should_reject(self):
        """Float score (72.0) must be rejected — only int non-bool allowed."""
        bad = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": 72.0')
        with pytest.raises(ValueError, match="score must be int non-bool"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_score_as_string_should_reject(self):
        """String score ("72") must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": "72"')
        with pytest.raises(ValueError, match="score must be int non-bool"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_score_as_null_should_reject(self):
        """Null score must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": null')
        with pytest.raises(ValueError, match="score must be int non-bool"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_score_negative_int_should_reject(self):
        """Negative int score must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": -5')
        with pytest.raises(ValueError, match="score must be 0..100"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_bias_as_int_should_reject(self):
        """Integer bias must be rejected — only string enum allowed."""
        bad = SYNTHETIC_FXNB_JSON.replace('"bias": "Bullish"', '"bias": 1')
        with pytest.raises(ValueError, match="bias must be Bullish/Bearish/Neutral"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_delayed_as_string_should_reject(self):
        """String 'true' must be rejected for delayed field."""
        bad = SYNTHETIC_FXNB_JSON.replace('"delayed": true', '"delayed": "true"')
        with pytest.raises(ValueError, match="invalid delay metadata"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_delay_hours_as_float_should_reject(self):
        """Float delay_hours must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace('"delay_hours": 3', '"delay_hours": 3.5')
        with pytest.raises(ValueError, match="invalid delay metadata"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_delay_hours_as_string_should_reject(self):
        """String delay_hours must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace('"delay_hours": 3', '"delay_hours": "3"')
        with pytest.raises(ValueError, match="invalid delay metadata"):
            parse_fxnewsbias_json(bad)

    def test_cot_noncomm_long_as_float_should_reject(self):
        """Float in required int field must be rejected."""
        bad = SYNTHETIC_COT_CSV.replace("45000", "45000.0", 1)
        with pytest.raises(ValueError, match="invalid int"):
            parse_cftc_cot_csv(bad)

    def test_cot_noncomm_long_unparseable_string_rejected(self):
        """Unparseable string in required int field must be rejected."""
        bad = SYNTHETIC_COT_CSV.replace("45000", "not_a_number", 1)
        with pytest.raises(ValueError, match="invalid int"):
            parse_cftc_cot_csv(bad)

    def test_cot_negative_int_rejected(self):
        """Negative positioning numbers must be rejected."""
        bad = SYNTHETIC_COT_CSV.replace("45000", "-100", 1)
        with pytest.raises(ValueError, match="cannot be negative"):
            parse_cftc_cot_csv(bad)

    def test_cot_optional_missing_is_none_not_zero(self):
        """Optional fields missing must be None, not 0."""
        minimal = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url
{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,50000,40000,https://cftc.gov
"""
        records = parse_cftc_cot_csv(minimal)
        assert records[0].comm_long is None
        assert records[0].total_long is None

    def test_cot_optional_explicit_zero_is_zero(self):
        """Optional field with explicit '0' must be 0, not None."""
        csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,comm_long,publication_source_url
{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,50000,40000,0,https://cftc.gov
"""
        records = parse_cftc_cot_csv(csv)
        assert records[0].comm_long == 0

    def test_construct_fxnb_record_directly_bypasses_parser(self):
        """Direct FXNewsBiasRecord construction must enforce same invariants."""
        # Valid record works
        rec = FXNewsBiasRecord(
            currency="USD", score=50, bias="Neutral",
            updated_at=datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc)
        )
        assert rec.score == 50

        # Bool score rejected
        with pytest.raises(ValueError, match="score must be int non-bool"):
            FXNewsBiasRecord(
                currency="USD", score=True, bias="Neutral",
                updated_at=datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc)
            )

        # Out of range rejected
        with pytest.raises(ValueError, match="score must be 0..100"):
            FXNewsBiasRecord(
                currency="USD", score=101, bias="Neutral",
                updated_at=datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc)
            )

        # Naive datetime rejected
        with pytest.raises(ValueError, match="timezone-aware UTC"):
            FXNewsBiasRecord(
                currency="USD", score=50, bias="Neutral",
                updated_at=datetime(2026, 8, 21, 9, 0, 0)  # naive
            )

    def test_construct_cot_record_directly_bypasses_parser(self):
        """Direct COTRecord construction must enforce same invariants."""
        # Valid works
        rec = COTRecord(
            published_at=datetime(2026, 8, 21, 15, 30, tzinfo=timezone.utc),
            as_of_date=datetime(2026, 8, 19, tzinfo=timezone.utc),
            market_code="099741", market_name="EURO FX",
            noncomm_long=50000, noncomm_short=40000,
            noncomm_spread=3000, comm_long=70000, comm_short=80000,
            total_long=120000, total_short=120000,
            publication_source_url="https://cftc.gov"
        )
        assert rec.noncomm_long == 50000

        # Naive published_at rejected
        with pytest.raises(ValueError, match="published_at must be timezone-aware UTC"):
            COTRecord(
                published_at=datetime(2026, 8, 21, 15, 30),  # naive
                as_of_date=datetime(2026, 8, 19, tzinfo=timezone.utc),
                market_code="099741", market_name="EURO FX",
                noncomm_long=50000, noncomm_short=40000,
                noncomm_spread=None, comm_long=None, comm_short=None,
                total_long=None, total_short=None,
                publication_source_url="https://cftc.gov"
            )

        # as_of_date not midnight rejected
        with pytest.raises(ValueError, match="as_of_date must be midnight UTC"):
            COTRecord(
                published_at=datetime(2026, 8, 21, 15, 30, tzinfo=timezone.utc),
                as_of_date=datetime(2026, 8, 19, 12, 0, tzinfo=timezone.utc),  # not midnight
                market_code="099741", market_name="EURO FX",
                noncomm_long=50000, noncomm_short=40000,
                noncomm_spread=None, comm_long=None, comm_short=None,
                total_long=None, total_short=None,
                publication_source_url="https://cftc.gov"
            )

    def test_construct_context_directly_enforces_invariants(self):
        """Direct ForexSentimentContext construction must enforce invariants."""
        ctx = ForexSentimentContext(
            provider="fxnewsbias",
            observed_at=datetime(2026, 8, 21, 16, 0, tzinfo=timezone.utc),
            published_at=datetime(2026, 8, 21, 9, 0, tzinfo=timezone.utc),
            source_url="https://fxnewsbias.com",
            attribution="Data by FXNewsBias",
            asset_class=AssetClass.FOREX,
            symbol="EURUSD",
            market_domain=MarketDomain.BINARY,
            context_only=True,
            delay_hours=3,
            summary="test",
            extra={}
        )
        assert ctx.context_only is True

        # context_only=False rejected
        with pytest.raises(ValueError, match="context_only must be True"):
            ForexSentimentContext(
                provider="fxnewsbias",
                observed_at=datetime(2026, 8, 21, 16, 0, tzinfo=timezone.utc),
                published_at=datetime(2026, 8, 21, 9, 0, tzinfo=timezone.utc),
                source_url="https://fxnewsbias.com",
                attribution="Data by FXNewsBias",
                asset_class=AssetClass.FOREX,
                symbol="EURUSD",
                market_domain=MarketDomain.BINARY,
                context_only=False,  # VIOLATION
                delay_hours=3,
                summary="test",
                extra={}
            )

        # Non-BINARY market_domain rejected
        with pytest.raises(ValueError, match="market_domain must be BINARY"):
            ForexSentimentContext(
                provider="fxnewsbias",
                observed_at=datetime(2026, 8, 21, 16, 0, tzinfo=timezone.utc),
                published_at=datetime(2026, 8, 21, 9, 0, tzinfo=timezone.utc),
                source_url="https://fxnewsbias.com",
                attribution="Data by FXNewsBias",
                asset_class=AssetClass.FOREX,
                symbol="EURUSD",
                market_domain="other",  # VIOLATION
                context_only=True,
                delay_hours=3,
                summary="test",
                extra={}
            )


# ──────────────────────────────────────────────────────────────────────
# 2. DATETIME EDGE CASES — naive, future, DST, leap second boundaries
# ──────────────────────────────────────────────────────────────────────

class TestDateTimeEdgeCases:
    """Adversarial: timestamp boundary conditions and timezone confusion."""

    def test_naive_generated_at_rejected(self):
        """Naive datetime in generated_at must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace(
            '"generated_at": "2026-08-21T09:00:12Z"',
            '"generated_at": "2026-08-21T09:00:12"'
        )
        with pytest.raises(ValueError, match="timestamp must be timezone-aware"):
            parse_fxnewsbias_json(bad)

    def test_naive_updated_at_rejected(self):
        """Naive datetime in updated_at must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace(
            '"updated_at": "2026-08-21T09:00:00Z"',
            '"updated_at": "2026-08-21T09:00:00"'
        )
        with pytest.raises(ValueError, match="timestamp must be timezone-aware"):
            parse_fxnewsbias_json(bad)

    def test_non_utc_timezone_rejected(self):
        """Non-UTC timezone (e.g., +05:30) must be rejected or normalized to UTC."""
        # The parser uses astimezone(timezone.utc) so it should accept and convert
        # But let's verify it normalizes correctly
        with_tz = SYNTHETIC_FXNB_JSON.replace(
            '"generated_at": "2026-08-21T09:00:12Z"',
            '"generated_at": "2026-08-21T14:30:12+05:30"'  # IST
        )
        payload = parse_fxnewsbias_json(with_tz)
        # Should be converted to UTC
        assert payload.generated_at == datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc)

    def test_future_generated_at_rejected_in_context(self):
        """Context builder must reject payload with generated_at > observed_at."""
        future_json = SYNTHETIC_FXNB_JSON.replace(
            '"generated_at": "2026-08-21T09:00:12Z"',
            '"generated_at": "2026-08-22T09:00:12Z"'
        )
        payload = parse_fxnewsbias_json(future_json)
        observed = datetime(2026, 8, 21, 12, 0, 0, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match="in future vs observed"):
            build_fxnewsbias_context(
                payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                observed_at=observed, enabled=True
            )

    def test_updated_at_after_generated_at_rejected(self):
        """Currency updated_at > payload generated_at must be rejected."""
        bad = SYNTHETIC_FXNB_JSON.replace(
            '"updated_at": "2026-08-21T09:00:00Z"',
            '"updated_at": "2026-08-21T10:00:00Z"'
        )
        with pytest.raises(ValueError, match="updated_at.*> generated_at"):
            parse_fxnewsbias_json(bad)

    def test_cot_as_of_after_published_rejected(self):
        """COT as_of_date > published_at must be rejected."""
        bad = SYNTHETIC_COT_CSV.replace("2026-08-19", "2026-08-22")
        with pytest.raises(ValueError, match="as_of_date.*> published_at"):
            parse_cftc_cot_csv(bad)

    def test_cot_published_after_observed_rejected_in_context(self):
        """Context must reject COT with published_at > observed_at."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        observed = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)  # before published
        with pytest.raises(ValueError, match="No eligible COT publications"):
            build_cftc_cot_context(
                records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
                observed_at=observed, enabled=True
            )

    def test_fxnb_staleness_boundary_exactly_8h_allowed(self):
        """Data exactly 8 hours old should be ALLOWED (boundary inclusive)."""
        # generated_at = 09:00, observed_at = 17:00 (exactly 8h)
        observed = datetime(2026, 8, 21, 17, 0, 0, tzinfo=timezone.utc)
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=observed, enabled=True
        )
        assert ctx is not None

    def test_fxnb_staleness_boundary_8h_plus_1s_rejected(self):
        """Data 8 hours + 1 second old should be REJECTED."""
        observed = datetime(2026, 8, 21, 17, 0, 1, tzinfo=timezone.utc)
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        with pytest.raises(ValueError, match="stale"):
            build_fxnewsbias_context(
                payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                observed_at=observed, enabled=True
            )

    def test_cot_staleness_boundary_exactly_14d_allowed(self):
        """COT exactly 14 days old should be ALLOWED."""
        # published_at = Aug 21, observed_at = Sep 4 (exactly 14 days)
        observed = datetime(2026, 9, 4, 15, 30, 0, tzinfo=timezone.utc)
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=observed, enabled=True
        )
        assert ctx is not None

    def test_cot_staleness_boundary_14d_plus_1s_rejected(self):
        """COT 14 days + 1 second old should be REJECTED."""
        observed = datetime(2026, 9, 4, 15, 30, 1, tzinfo=timezone.utc)
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        with pytest.raises(ValueError, match="No eligible COT publications"):
            build_cftc_cot_context(
                records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
                observed_at=observed, enabled=True
            )

    def test_observed_at_naive_rejected(self):
        """Naive observed_at in context builder must be rejected."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        with pytest.raises(ValueError, match="observed_at must be timezone-aware UTC"):
            build_fxnewsbias_context(
                payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                observed_at=datetime(2026, 8, 21, 16, 0, 0),  # naive
                enabled=True
            )

    def test_cot_as_of_date_format_yyyy_mm_dd_only(self):
        """as_of_date must be YYYY-MM-DD only, not datetime."""
        bad = SYNTHETIC_COT_CSV.replace("2026-08-19", "2026-08-19T00:00:00")
        with pytest.raises(ValueError, match="invalid date format"):
            parse_cftc_cot_csv(bad)

    def test_cot_as_of_date_timezone_aware_rejected(self):
        """as_of_date with timezone should be rejected (must be midnight UTC date only)."""
        bad = SYNTHETIC_COT_CSV.replace("2026-08-19", "2026-08-19+00:00")
        with pytest.raises(ValueError, match="invalid date format"):
            parse_cftc_cot_csv(bad)


# ──────────────────────────────────────────────────────────────────────
# 3. CONSTRUCTOR BYPASS — direct instantiation with invalid data
# ──────────────────────────────────────────────────────────────────────

class TestConstructorBypass:
    """Adversarial: bypass parser validation by constructing objects directly."""

    def test_fxnb_payload_direct_construction_valid(self):
        """Direct FXNewsBiasPayload construction with valid data works."""
        records = tuple(
            FXNewsBiasRecord(c, 50, "Neutral", datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc))
            for c in EXPECTED_CURRENCIES
        )
        payload = FXNewsBiasPayload(
            schema="fxnb.sentiment.v1",
            generated_at=datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc),
            next_update_expected=None,
            delayed=True,
            delay_hours=3,
            attribution_text="Data by FXNewsBias",
            attribution_url="https://fxnewsbias.com",
            data=records
        )
        assert payload.schema == "fxnb.sentiment.v1"

    def test_fxnb_payload_direct_wrong_schema_rejected(self):
        """Direct construction with wrong schema must be rejected."""
        records = tuple(
            FXNewsBiasRecord(c, 50, "Neutral", datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc))
            for c in EXPECTED_CURRENCIES
        )
        with pytest.raises(ValueError, match="unexpected schema"):
            FXNewsBiasPayload(
                schema="fxnb.sentiment.v2",  # WRONG
                generated_at=datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc),
                next_update_expected=None,
                delayed=True,
                delay_hours=3,
                attribution_text="Data by FXNewsBias",
                attribution_url="https://fxnewsbias.com",
                data=records
            )

    def test_fxnb_payload_direct_wrong_currency_count_rejected(self):
        """Direct construction with 7 currencies must be rejected."""
        records = tuple(
            FXNewsBiasRecord(c, 50, "Neutral", datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc))
            for c in EXPECTED_CURRENCIES[:-1]  # only 7
        )
        with pytest.raises(ValueError, match="expected exactly 8 currencies"):
            FXNewsBiasPayload(
                schema="fxnb.sentiment.v1",
                generated_at=datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc),
                next_update_expected=None,
                delayed=True,
                delay_hours=3,
                attribution_text="Data by FXNewsBias",
                attribution_url="https://fxnewsbias.com",
                data=records
            )

    def test_fxnb_payload_direct_wrong_currency_order_rejected(self):
        """Direct construction with wrong currency order must be rejected."""
        currencies = list(EXPECTED_CURRENCIES)
        currencies[1], currencies[2] = currencies[2], currencies[1]  # swap EUR/GBP
        records = tuple(
            FXNewsBiasRecord(c, 50, "Neutral", datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc))
            for c in currencies
        )
        with pytest.raises(ValueError, match="currency order mismatch"):
            FXNewsBiasPayload(
                schema="fxnb.sentiment.v1",
                generated_at=datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc),
                next_update_expected=None,
                delayed=True,
                delay_hours=3,
                attribution_text="Data by FXNewsBias",
                attribution_url="https://fxnewsbias.com",
                data=records
            )

    def test_fxnb_payload_direct_naive_generated_at_rejected(self):
        """Direct construction with naive generated_at must be rejected."""
        records = tuple(
            FXNewsBiasRecord(c, 50, "Neutral", datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc))
            for c in EXPECTED_CURRENCIES
        )
        with pytest.raises(ValueError, match="generated_at must be timezone-aware UTC"):
            FXNewsBiasPayload(
                schema="fxnb.sentiment.v1",
                generated_at=datetime(2026, 8, 21, 9, 0, 12),  # naive
                next_update_expected=None,
                delayed=True,
                delay_hours=3,
                attribution_text="Data by FXNewsBias",
                attribution_url="https://fxnewsbias.com",
                data=records
            )

    def test_fxnb_payload_direct_updated_after_generated_rejected(self):
        """Direct construction with updated_at > generated_at must be rejected."""
        records = []
        for c in EXPECTED_CURRENCIES:
            if c == "EUR":
                # updated_at after generated_at
                records.append(FXNewsBiasRecord(
                    c, 50, "Neutral",
                    datetime(2026, 8, 21, 10, 0, 0, tzinfo=timezone.utc)
                ))
            else:
                records.append(FXNewsBiasRecord(
                    c, 50, "Neutral",
                    datetime(2026, 8, 21, 9, 0, 0, tzinfo=timezone.utc)
                ))
        with pytest.raises(ValueError, match="updated_at.*> generated_at"):
            FXNewsBiasPayload(
                schema="fxnb.sentiment.v1",
                generated_at=datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc),
                next_update_expected=None,
                delayed=True,
                delay_hours=3,
                attribution_text="Data by FXNewsBias",
                attribution_url="https://fxnewsbias.com",
                data=tuple(records)
            )

    def test_cot_record_direct_negative_optional_rejected(self):
        """Direct COTRecord with negative optional field must be rejected."""
        with pytest.raises(ValueError, match="cannot be negative"):
            COTRecord(
                published_at=datetime(2026, 8, 21, 15, 30, tzinfo=timezone.utc),
                as_of_date=datetime(2026, 8, 19, tzinfo=timezone.utc),
                market_code="099741", market_name="EURO FX",
                noncomm_long=50000, noncomm_short=40000,
                noncomm_spread=-100,  # NEGATIVE
                comm_long=70000, comm_short=80000,
                total_long=120000, total_short=120000,
                publication_source_url="https://cftc.gov"
            )


class TestTTLBoundary:
    """Adversarial: test exact boundary conditions for staleness/TTL."""

    def test_fxnb_max_age_hours_constant_is_8(self):
        assert FXNB_MAX_AGE_HOURS == 8

    def test_cot_max_age_days_constant_is_14(self):
        assert COT_MAX_AGE_DAYS == 14

    def test_fxnb_age_calculation_uses_total_seconds(self):
        """Age calculation must use total_seconds/3600, not .hours (which truncates)."""
        # 8 hours - 1 second = 7.9997 hours → should be allowed
        observed = datetime(2026, 8, 21, 16, 59, 59, tzinfo=timezone.utc)
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=observed, enabled=True
        )
        assert ctx is not None

    def test_fxnb_individual_currency_staleness_check(self):
        """Individual currency updated_at staleness also checked vs 8h."""
        # Make one currency updated_at 9 hours old
        import json
        raw = json.loads(SYNTHETIC_FXNB_JSON)
        raw["data"][1]["updated_at"] = "2026-08-21T00:00:00Z"  # 9h before generated_at
        payload = parse_fxnewsbias_json(json.dumps(raw))
        with pytest.raises(ValueError, match="stale"):
            build_fxnewsbias_context(
                payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_cot_age_calculation_uses_total_seconds(self):
        """COT age calculation must use total_seconds/86400."""
        # 14 days - 1 second
        observed = datetime(2026, 9, 4, 15, 29, 59, tzinfo=timezone.utc)
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=observed, enabled=True
        )
        assert ctx is not None

    def test_cot_selects_latest_eligible_not_latest_overall(self):
        """Must select latest eligible (published <= observed), not latest overall."""
        multi_csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url
2026-08-22T15:30:00+00:00,2026-08-20,099741,EURO FX,50000,40000,https://cftc.gov/22
2026-08-21T15:30:00+00:00,2026-08-19,099741,EURO FX,48000,42000,https://cftc.gov/21
"""
        records = parse_cftc_cot_csv(multi_csv)
        # observed Aug 21 18:00 - only second record eligible
        observed = datetime(2026, 8, 21, 18, 0, 0, tzinfo=timezone.utc)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code={"EURUSD": "099741"},
            observed_at=observed, enabled=True
        )
        assert ctx.published_at == datetime(2026, 8, 21, 15, 30, tzinfo=timezone.utc)


# ──────────────────────────────────────────────────────────────────────
# 5. WHITELIST / CRYPTO / SYNTHETIC INDEX SPOOF
# ──────────────────────────────────────────────────────────────────────

class TestWhitelistSpoofing:
    """Adversarial: attempt to bypass symbol validation via whitelist manipulation."""

    def test_synthetic_symbol_rejected_even_in_whitelist(self):
        """R_100 must be rejected even if caller adds to whitelist."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        with pytest.raises(ValueError, match="synthetic symbol.*forbidden"):
            build_fxnewsbias_context(
                payload=payload, symbol="R_100", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX,
                allowed_symbols=frozenset(["R_100", "EURUSD"]),  # attacker adds R_100
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_all_known_synthetic_symbols_rejected(self):
        """All SYNTHETIC_SYMBOLS must be rejected."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        for sym in SYNTHETIC_SYMBOLS:
            with pytest.raises(ValueError, match="synthetic symbol.*forbidden"):
                build_fxnewsbias_context(
                    payload=payload, symbol=sym, market_domain=MarketDomain.BINARY,
                    asset_class=AssetClass.FOREX,
                    allowed_symbols=frozenset([sym, "EURUSD"]),
                    observed_at=OBSERVED_AT, enabled=True
                )

    def test_crypto_symbol_rejected_not_in_expected_currencies(self):
        """BTCUSD, ETHUSD etc must be rejected (currencies not in EXPECTED_CURRENCIES)."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        for sym in ["BTCUSD", "ETHUSD", "XRPUSD", "ADAUSD", "DOTUSD"]:
            with pytest.raises(ValueError, match="currencies must be in"):
                build_fxnewsbias_context(
                    payload=payload, symbol=sym, market_domain=MarketDomain.BINARY,
                    asset_class=AssetClass.FOREX,
                    allowed_symbols=frozenset([sym, "EURUSD"]),
                    observed_at=OBSERVED_AT, enabled=True
                )

    def test_synthetic_index_symbol_rejected_in_forex_mode(self):
        """BOOM1000, CRASH1000 etc rejected even if claimed as forex."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        for sym in ["BOOM1000", "CRASH1000", "BOOM500", "CRASH500", "STEP500"]:
            with pytest.raises(ValueError):
                build_fxnewsbias_context(
                    payload=payload, symbol=sym, market_domain=MarketDomain.BINARY,
                    asset_class=AssetClass.FOREX,
                    allowed_symbols=frozenset([sym, "EURUSD"]),
                    observed_at=OBSERVED_AT, enabled=True
                )

    def test_synthetic_index_symbol_rejected_in_index_mode(self):
        """Synthetic index symbols rejected in INDEX asset_class too."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        with pytest.raises(ValueError, match="unknown index or synthetic symbol"):
            build_cftc_cot_context(
                records=records, symbol="BOOM1000", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.INDEX, allowed_symbols=frozenset({"BOOM1000"}),
                index_symbols_mapping={"BOOM1000": "SP500"},
                symbol_to_market_code={"BOOM1000": "SP500"},
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_index_symbol_not_in_mapping_rejected(self):
        """Index symbol not in injected index_symbols_mapping must be rejected."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        with pytest.raises(ValueError, match="not in injected index mapping"):
            build_cftc_cot_context(
                records=records, symbol="SPX", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
                index_symbols_mapping={"NDX": "NASDAQ100"},  # SPX missing
                symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_index_symbol_unknown_rejected(self):
        """Unknown index symbol (not in hardcoded set) must be rejected."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        with pytest.raises(ValueError, match="unknown index or synthetic symbol"):
            build_cftc_cot_context(
                records=records, symbol="UNKNOWN", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
                index_symbols_mapping={"UNKNOWN": "SP500"},
                symbol_to_market_code={"UNKNOWN": "SP500"},
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_forex_symbol_length_not_6_rejected(self):
        """Forex symbol not exactly 6 chars must be rejected."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        for sym in ["EURUS", "EURUSDD", "EU", "EURUSDX"]:
            with pytest.raises(ValueError, match="forex symbol must be 6 chars"):
                build_fxnewsbias_context(
                    payload=payload, symbol=sym, market_domain=MarketDomain.BINARY,
                    asset_class=AssetClass.FOREX,
                    allowed_symbols=frozenset([sym, "EURUSD"]),
                    observed_at=OBSERVED_AT, enabled=True
                )

    def test_forex_base_equals_quote_rejected(self):
        """EUREUR, GBPGBP etc must be rejected."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        for sym in ["EUREUR", "GBPGBP", "USDJPY"]:  # USDJPY is valid, but test invalid ones
            if sym == "USDJPY":
                continue
            with pytest.raises(ValueError, match="base and quote must differ"):
                build_fxnewsbias_context(
                    payload=payload, symbol=sym, market_domain=MarketDomain.BINARY,
                    asset_class=AssetClass.FOREX,
                    allowed_symbols=frozenset([sym, "EURUSD"]),
                    observed_at=OBSERVED_AT, enabled=True
                )

    def test_forex_pair_not_in_valid_pairs_rejected(self):
        """Pair with valid currencies but not in VALID_FOREX_PAIRS must be rejected."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        # USDEUR is not in VALID_FOREX_PAIRS (only EURUSD is)
        with pytest.raises(ValueError, match="not a valid known pair"):
            build_fxnewsbias_context(
                payload=payload, symbol="USDEUR", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX,
                allowed_symbols=frozenset(["USDEUR", "EURUSD"]),
                observed_at=OBSERVED_AT, enabled=True
            )

    def test_symbol_not_in_whitelist_rejected(self):
        """Symbol must be in caller-provided allowed_symbols."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        with pytest.raises(ValueError, match="not in injected forex whitelist"):
            build_fxnewsbias_context(
                payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
                asset_class=AssetClass.FOREX,
                allowed_symbols=frozenset(["GBPUSD"]),  # EURUSD missing
                observed_at=OBSERVED_AT, enabled=True
            )


# ──────────────────────────────────────────────────────────────────────
# 6. AS_OF vs PUBLISHED DISTINCTION — COT positioning date vs publication date
# ──────────────────────────────────────────────────────────────────────

class TestAsOfVsPublished:
    """Adversarial: verify as_of_date (positioning Tuesday) vs published_at (Friday) distinction."""

    def test_cot_as_of_is_tuesday_midnight_utc(self):
        """as_of_date must be midnight UTC (Tuesday positioning date)."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        for r in records:
            assert r.as_of_date.hour == 0
            assert r.as_of_date.minute == 0
            assert r.as_of_date.second == 0
            assert r.as_of_date.tzinfo == timezone.utc

    def test_cot_published_is_friday_afternoon(self):
        """published_at is when report is published (Friday, typically afternoon UTC)."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        for r in records:
            # published_at can be any time, but must be >= as_of_date
            assert r.published_at >= r.as_of_date

    def test_context_published_at_is_publication_time_not_as_of(self):
        """Context published_at must be the report publication time, not as_of_date."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.published_at == PUBLISHED_AT
        assert ctx.published_at != ctx.extra["as_of_date"]  # different

    def test_context_extra_contains_both_dates(self):
        """Context extra must contain both published_at and as_of_date distinctly."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert "published_at" in ctx.extra
        assert "as_of_date" in ctx.extra
        assert ctx.extra["published_at"] != ctx.extra["as_of_date"]

    def test_delay_hours_calculated_from_published_minus_as_of(self):
        """delay_hours must reflect publication delay (Friday - Tuesday ≈ 72h)."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        # published Aug 21 15:30, as_of Aug 19 00:00 = ~63.5 hours
        assert ctx.delay_hours == 63


# ──────────────────────────────────────────────────────────────────────
# 7. ATTRIBUTION PRESERVATION — FXNewsBias terms require attribution
# ──────────────────────────────────────────────────────────────────────

class TestAttributionPreservation:
    """Adversarial: verify required attribution is preserved through pipeline."""

    def test_fxnb_parser_requires_attribution_required_true(self):
        """Parser must reject if attribution.required is not true."""
        bad = SYNTHETIC_FXNB_JSON.replace('"required": true', '"required": false')
        with pytest.raises(ValueError, match="attribution.required must be true"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_parser_requires_attribution_text_nonempty(self):
        """Parser must reject empty attribution text."""
        bad = SYNTHETIC_FXNB_JSON.replace('"text": "Data by FXNewsBias"', '"text": ""')
        with pytest.raises(ValueError, match="attribution text required"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_parser_requires_attribution_url_valid_http(self):
        """Parser must reject invalid attribution URL."""
        bad = SYNTHETIC_FXNB_JSON.replace('"url": "https://fxnewsbias.com"', '"url": "not-a-url"')
        with pytest.raises(ValueError, match="source URL required"):
            parse_fxnewsbias_json(bad)

    def test_fxnb_context_preserves_attribution_text(self):
        """Context must preserve attribution_text from payload."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.attribution == "Data by FXNewsBias"

    def test_fxnb_context_preserves_attribution_url(self):
        """Context must preserve attribution_url from payload."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.source_url == "https://fxnewsbias.com"

    def test_cot_context_preserves_publication_source_url(self):
        """COT context must preserve publication_source_url from record."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.source_url == "https://example.invalid/synthetic-report"

    def test_cot_context_attribution_is_cftc_standard(self):
        """COT context attribution must be standard CFTC text."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.attribution == "CFTC Commitments of Traders"

    def test_fxnb_attribution_in_summary(self):
        """Summary should mention FXNewsBias (attribution traceability)."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert "FXNewsBias" in ctx.summary

    def test_cot_attribution_in_summary(self):
        """Summary should mention CFTC COT (attribution traceability)."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert "CFTCCOT" in ctx.summary or "CFTC" in ctx.summary


# ──────────────────────────────────────────────────────────────────────
# 8. RAW SCORE LEAK — context must ONLY contain directional summary
# ──────────────────────────────────────────────────────────────────────

class TestRawScoreLeak:
    """Adversarial: verify NO raw numeric scores/counts leak into context."""

    def test_fxnb_context_summary_no_numeric_scores(self):
        """Summary must not contain raw scores (0-100 numbers)."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        # Check no 2-3 digit numbers that could be scores
        numbers = re.findall(r'\b\d{2,3}\b', ctx.summary)
        # Only delay_hours (3) might appear, but not 45, 72, etc.
        for n in numbers:
            assert int(n) not in (45, 72, 55, 60, 40, 50, 65, 35), f"Raw score {n} leaked in summary"

    def test_fxnb_context_extra_no_raw_scores(self):
        """Extra dict must not contain raw score fields."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert "base_score" not in ctx.extra
        assert "quote_score" not in ctx.extra
        assert "score" not in ctx.extra
        # Only biases allowed
        assert ctx.extra["base_bias"] in ("Bullish", "Bearish", "Neutral")
        assert ctx.extra["quote_bias"] in ("Bullish", "Bearish", "Neutral")

    def test_cot_context_summary_no_raw_counts(self):
        """COT summary must not contain raw positioning numbers."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        numbers = re.findall(r'\b\d{4,}\b', ctx.summary)  # 4+ digit numbers
        # Should not have 45000, 32000, 50000, 40000 etc.
        for n in numbers:
            assert int(n) not in (45000, 32000, 50000, 40000, 60000, 45000), f"Raw count {n} leaked in summary"

    def test_cot_context_extra_no_raw_counts(self):
        """COT extra must not contain raw positioning counts."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        forbidden = ["noncomm_long", "noncomm_short", "comm_long", "comm_short",
                     "total_long", "total_short", "noncomm_spread"]
        for field in forbidden:
            assert field not in ctx.extra, f"Raw field {field} leaked in extra"
        # Only net direction allowed
        assert ctx.extra["noncomm_net_dir"] in ("long", "short", "flat")
        assert ctx.extra["comm_net_dir"] in ("long", "short", "flat", "unknown")

    def test_fxnb_payload_scores_not_accessible_from_context(self):
        """Context must not provide access to payload raw scores."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        # Context has no reference to payload
        assert not hasattr(ctx, "payload")
        assert not hasattr(ctx, "records")

    def test_cot_records_not_accessible_from_context(self):
        """Context must not provide access to COT raw records."""
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert not hasattr(ctx, "records")
        assert not hasattr(ctx, "raw_records")

    def test_context_only_flag_always_true(self):
        """context_only must always be True in returned context."""
        payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
        ctx = build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx.context_only is True

        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx2 = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        assert ctx2.context_only is True


# ──────────────────────────────────────────────────────────────────────
# 9. ADDITIONAL ADVERSARIAL EDGE CASES
# ──────────────────────────────────────────────────────────────────────

class TestAdditionalAdversarial:
    """Additional edge cases discovered during audit."""

    def test_fxnb_next_update_expected_optional(self):
        """next_update_expected is optional in payload."""
        json_no_next = SYNTHETIC_FXNB_JSON.replace(
            '"next_update_expected": "2026-08-21T12:00:00Z",', ''
        )
        payload = parse_fxnewsbias_json(json_no_next)
        assert payload.next_update_expected is None

    def test_fxnb_attribution_uses_defaults_if_missing(self):
        """If attribution text/url missing, defaults used (but required must be true)."""
        json_minimal = SYNTHETIC_FXNB_JSON.replace(
            '"attribution": {"required": true, "text": "Data by FXNewsBias", "url": "https://fxnewsbias.com"}',
            '"attribution": {"required": true}'
        )
        payload = parse_fxnewsbias_json(json_minimal)
        assert payload.attribution_text == "Data by FXNewsBias"
        assert payload.attribution_url == "https://fxnewsbias.com"

    def test_cot_optional_columns_can_be_empty_strings(self):
        """Empty string in optional column should become None."""
        csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,comm_long,publication_source_url
{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,50000,40000,,https://cftc.gov
"""
        records = parse_cftc_cot_csv(csv)
        assert records[0].comm_long is None

    def test_cot_comma_in_numbers_handled(self):
        """Numbers with commas (50,000) must be parsed correctly when field is quoted."""
        csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url
{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,"50,000","40,000",https://cftc.gov
"""
        records = parse_cftc_cot_csv(csv)
        assert records[0].noncomm_long == 50000
        assert records[0].noncomm_short == 40000

    def test_fxnb_query_tracker_max_queries_bounds(self):
        """Query tracker must reject max_queries outside 1..25."""
        with pytest.raises(ValueError):
            FXNewsBiasQueryTracker(max_queries=0)
        with pytest.raises(ValueError):
            FXNewsBiasQueryTracker(max_queries=26)
        with pytest.raises(ValueError):
            FXNewsBiasQueryTracker(max_queries=True)  # bool
        with pytest.raises(ValueError):
            FXNewsBiasQueryTracker(max_queries=3.5)  # float

    def test_fxnb_query_tracker_clock_must_be_aware(self):
        """Custom clock must return aware datetime."""
        tracker = FXNewsBiasQueryTracker(clock=lambda: datetime(2026, 8, 21, 12, 0, 0))  # naive
        with pytest.raises(ValueError, match="clock must be aware"):
            tracker.check_and_increment()

    def test_fxnb_delayed_false_allowed_but_delay_hours_still_required(self):
        """delayed=false is allowed but delay_hours must be int >=0."""
        json_fast = SYNTHETIC_FXNB_JSON.replace('"delayed": true', '"delayed": false')
        json_fast = json_fast.replace('"delay_hours": 3', '"delay_hours": 0')
        payload = parse_fxnewsbias_json(json_fast)
        assert payload.delayed is False
        assert payload.delay_hours == 0

    def test_fxnb_negative_delay_hours_rejected(self):
        """Negative delay_hours must be rejected."""
        json_bad = SYNTHETIC_FXNB_JSON.replace('"delay_hours": 3', '"delay_hours": -1')
        with pytest.raises(ValueError, match="invalid delay metadata"):
            parse_fxnewsbias_json(json_bad)

    def test_cot_empty_csv_returns_empty_list(self):
        """Empty CSV string returns empty list, not error."""
        assert parse_cftc_cot_csv("") == []
        assert parse_cftc_cot_csv("   ") == []

    def test_cot_only_header_returns_empty_list(self):
        """CSV with only header returns empty list."""
        csv = "published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url\n"
        assert parse_cftc_cot_csv(csv) == []

    def test_cot_skips_empty_rows(self):
        """Empty rows in CSV should be skipped."""
        csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url
{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,50000,40000,https://cftc.gov

{PUBLISHED_AT.isoformat()},2026-08-19,090741,BRITISH POUND,45000,32000,https://cftc.gov
"""
        records = parse_cftc_cot_csv(csv)
        assert len(records) == 2


# ──────────────────────────────────────────────────────────────────────
# DOCUMENTED GAPS (behavior that may need fixing)
# ──────────────────────────────────────────────────────────────────────

class TestDocumentedGaps:
    """Tests that DOCUMENT current behavior — some may be intentional, some gaps."""

    @pytest.mark.parametrize("changes, message", [
        ({"attribution": ""}, "attribution"),
        ({"attribution": "   "}, "attribution"),
        ({"source_url": "not-a-url"}, "source_url"),
        ({"source_url": "javascript:alert(1)"}, "source_url"),
        ({"source_url": None}, "source_url"),
    ])
    def test_direct_context_cannot_drop_attribution_or_valid_url(self, changes, message):
        kwargs = dict(provider="fxnewsbias", observed_at=OBSERVED_AT,
            published_at=datetime(2026,8,21,9,tzinfo=timezone.utc),
            source_url="https://fxnewsbias.com", attribution="Data by FXNewsBias",
            asset_class=AssetClass.FOREX, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            context_only=True, delay_hours=3, summary="synthetic", extra={})
        kwargs.update(changes)
        with pytest.raises(ValueError, match=message):
            ForexSentimentContext(**kwargs)

    def test_fxnb_parser_allows_delayed_false_with_delay_hours_gt_0(self):
        """delayed=false but delay_hours>0 is allowed (maybe intentional)."""
        json_mixed = SYNTHETIC_FXNB_JSON.replace('"delayed": true', '"delayed": false')
        payload = parse_fxnewsbias_json(json_mixed)
        assert payload.delayed is False
        assert payload.delay_hours == 3  # Inconsistent but allowed

    def test_cot_delay_hours_calculation_truncates(self):
        """delay_hours uses integer division (truncates), not rounding."""
        # published 15:30, as_of 00:00 = 15.5h → 15h (not 16h)
        records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
        ctx = build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True
        )
        # 63.5 hours → 63 (truncated)
        assert ctx.delay_hours == 63


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-p", "no:cacheprovider"])
