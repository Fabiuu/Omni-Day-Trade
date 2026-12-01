"""Offline tests for forex_sentiment.py (T84).

All test data is SYNTHETIC and labeled as such.
No network, no credentials, no orders.
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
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
    SYNTHETIC_SYMBOLS,
    EXPECTED_CURRENCIES,
    VALID_FOREX_PAIRS,
    FXNB_MAX_AGE_HOURS,
    COT_MAX_AGE_DAYS,
    FXNewsBiasQueryTracker,
)
from engine.data.market_domain import MarketDomain


# ──────────────────────────────────────────────────────────────────────
# SYNTHETIC TEST DATA (all labeled)
# ──────────────────────────────────────────────────────────────────────

# Test timestamps anchored to a fixed date for staleness checks
# observed_at must be >= published_at/generated_at
GENERATED_AT = datetime(2026, 8, 21, 9, 0, 12, tzinfo=timezone.utc)
PUBLISHED_AT = datetime(2026, 8, 21, 15, 30, 0, tzinfo=timezone.utc)
OBSERVED_AT = datetime(2026, 8, 21, 16, 0, 0, tzinfo=timezone.utc)  # after published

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

# INTERNAL normalized COT CSV contract (NOT official CFTC format)
# Full columns including optional ones - includes SP500 for index test
SYNTHETIC_COT_CSV = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,noncomm_spread,comm_long,comm_short,total_long,total_short,publication_source_url
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,090741,BRITISH POUND - CHICAGO MERCANTILE EXCHANGE,45000,32000,5000,60000,75000,105000,107000,https://example.invalid/synthetic-report
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,099741,EURO FX - CHICAGO MERCANTILE EXCHANGE,50000,40000,3000,70000,80000,120000,120000,https://example.invalid/synthetic-report
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,SP500,S&P 500 INDEX - CHICAGO MERCANTILE EXCHANGE,60000,45000,2000,80000,90000,140000,135000,https://example.invalid/synthetic-report
"""

# Forex whitelist (valid 6-char known pairs only)
FOREX_WHITELIST = frozenset(["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "EURGBP"])

# Index mapping (explicit injected) - symbol -> market_code
INDEX_MAPPING = {"SPX": "SP500", "NDX": "NASDAQ100"}

# Symbol to market_code mapping for COT
SYMBOL_TO_MARKET_CODE = {
    "EURUSD": "099741",
    "GBPUSD": "090741",
    "USDJPY": "097741",
    "SPX": "SP500",
}


# ──────────────────────────────────────────────────────────────────────
# FXNewsBias JSON Parser Tests
# ──────────────────────────────────────────────────────────────────────

def test_parse_fxnewsbias_json_valid():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON, source_url="https://fxnewsbias.com")
    assert isinstance(payload, FXNewsBiasPayload)
    assert payload.schema == "fxnb.sentiment.v1"
    assert len(payload.data) == 8
    assert payload.data[0].currency == "USD"
    assert payload.data[0].score == 72
    assert payload.data[0].bias == "Bullish"
    assert payload.delayed is True
    assert payload.delay_hours == 3
    assert payload.attribution_text == "Data by FXNewsBias"
    # All timestamps aware UTC
    for rec in payload.data:
        assert rec.updated_at.tzinfo is not None


def test_parse_fxnewsbias_json_invalid_schema():
    bad_json = SYNTHETIC_FXNB_JSON.replace('fxnb.sentiment.v1', 'fxnb.sentiment.v2')
    with pytest.raises(ValueError, match="invalid schema"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_wrong_currency_count():
    bad_json = SYNTHETIC_FXNB_JSON.replace('"data": [', '"data": [{"currency": "USD", "score": 50, "bias": "Neutral", "updated_at": "2026-08-21T09:00:00Z"},')
    with pytest.raises(ValueError, match="expected 8 currency records"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_wrong_currency_order():
    bad_json = SYNTHETIC_FXNB_JSON.replace(
        '{"currency": "EUR", "score": 45, "bias": "Bearish", "updated_at": "2026-08-21T09:00:00Z"},',
        '{"currency": "GBP", "score": 45, "bias": "Bearish", "updated_at": "2026-08-21T09:00:00Z"},'
    ).replace(
        '{"currency": "GBP", "score": 55, "bias": "Neutral", "updated_at": "2026-08-21T09:00:00Z"},',
        '{"currency": "EUR", "score": 55, "bias": "Neutral", "updated_at": "2026-08-21T09:00:00Z"},'
    )
    with pytest.raises(ValueError, match="currency order mismatch"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_score_out_of_range():
    bad_json = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": 101')
    with pytest.raises(ValueError, match="score must be 0..100"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_invalid_bias():
    bad_json = SYNTHETIC_FXNB_JSON.replace('"bias": "Bullish"', '"bias": "VeryBullish"')
    with pytest.raises(ValueError, match="bias must be Bullish/Bearish/Neutral"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_score_bool_rejected():
    bad_json = SYNTHETIC_FXNB_JSON.replace('"score": 72', '"score": true')
    with pytest.raises(ValueError, match="score must be int non-bool"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_naive_timestamp_rejected():
    bad_json = SYNTHETIC_FXNB_JSON.replace(
        '"generated_at": "2026-08-21T09:00:12Z"',
        '"generated_at": "2026-08-21T09:00:12"'
    )
    with pytest.raises(ValueError, match="timestamp must be timezone-aware"):
        parse_fxnewsbias_json(bad_json)


def test_parse_fxnewsbias_json_updated_after_generated_rejected():
    bad_json = SYNTHETIC_FXNB_JSON.replace(
        '"updated_at": "2026-08-21T09:00:00Z"',
        '"updated_at": "2026-08-21T10:00:00Z"'
    )
    with pytest.raises(ValueError, match="updated_at.*> generated_at"):
        parse_fxnewsbias_json(bad_json)


# ──────────────────────────────────────────────────────────────────────
# CFTC COT CSV Parser Tests (INTERNAL normalized contract)
# ──────────────────────────────────────────────────────────────────────

def test_parse_cftc_cot_csv_valid():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    assert len(records) == 3
    assert all(isinstance(r, COTRecord) for r in records)
    assert records[0].market_code == "090741"
    assert records[0].noncomm_long == 45000
    assert records[0].published_at == PUBLISHED_AT
    assert records[0].as_of_date == datetime(2026, 8, 19, tzinfo=timezone.utc)
    # publication_source_url present
    assert records[0].publication_source_url.startswith("https://")


def test_parse_cftc_cot_csv_missing_required_column():
    csv_missing = "published_at,as_of_date,market_code\n2026-08-21T15:30:00+00:00,2026-08-19,090741\n"
    with pytest.raises(ValueError, match="Missing required columns"):
        parse_cftc_cot_csv(csv_missing)


def test_parse_cftc_cot_csv_invalid_int_rejected():
    bad_csv = SYNTHETIC_COT_CSV.replace("45000", "not_a_number")
    with pytest.raises(ValueError, match="invalid int"):
        parse_cftc_cot_csv(bad_csv)


def test_parse_cftc_cot_csv_naive_published_rejected():
    bad_csv = SYNTHETIC_COT_CSV.replace("2026-08-21T15:30:00+00:00", "2026-08-21T15:30:00")
    with pytest.raises(ValueError, match="timestamp must be timezone-aware"):
        parse_cftc_cot_csv(bad_csv)


def test_parse_cftc_cot_csv_as_of_not_midnight_rejected():
    bad_csv = SYNTHETIC_COT_CSV.replace("2026-08-19", "2026-08-19T12:00:00")
    with pytest.raises(ValueError, match="invalid date format"):
        parse_cftc_cot_csv(bad_csv)


def test_parse_cftc_cot_csv_as_of_after_published_rejected():
    bad_csv = SYNTHETIC_COT_CSV.replace("2026-08-19", "2026-08-22")
    with pytest.raises(ValueError, match="as_of_date.*> published_at"):
        parse_cftc_cot_csv(bad_csv)


def test_parse_cftc_cot_csv_empty_returns_empty_list():
    assert parse_cftc_cot_csv("") == []


def test_parse_cftc_cot_csv_optional_columns_allowed():
    """Optional columns (comm_long, etc.) can be omitted."""
    minimal_csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url
{PUBLISHED_AT.isoformat().replace('+00:00', '+00:00')},2026-08-19,099741,EURO FX,50000,40000,https://cftc.gov
"""
    records = parse_cftc_cot_csv(minimal_csv)
    assert len(records) == 1
    assert records[0].comm_long is None  # missing is not zero
    assert records[0].total_long is None


# ──────────────────────────────────────────────────────────────────────
# build_fxnewsbias_context Tests — enabled flag, gates, staleness
# ──────────────────────────────────────────────────────────────────────

def test_build_fxnewsbias_context_disabled_returns_none():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    ctx = build_fxnewsbias_context(
        payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        enabled=False,  # default
    )
    assert ctx is None


def test_build_fxnewsbias_context_enabled_true_returns_context():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    ctx = build_fxnewsbias_context(
        payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        observed_at=OBSERVED_AT, enabled=True,
    )
    assert isinstance(ctx, ForexSentimentContext)
    assert ctx.provider == "fxnewsbias"
    assert ctx.context_only is True


def test_build_fxnewsbias_context_rejects_synthetic_symbol():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    with pytest.raises(ValueError, match="synthetic symbol.*forbidden"):
        build_fxnewsbias_context(
            payload=payload, symbol="R_100", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=frozenset(["R_100", "EURUSD"]),
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_rejects_unknown_forex_pair():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    # BTCUSD currencies not in EXPECTED_CURRENCIES
    with pytest.raises(ValueError, match="currencies must be in"):
        build_fxnewsbias_context(
            payload=payload, symbol="BTCUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=frozenset(["BTCUSD", "EURUSD"]),
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_rejects_base_eq_quote():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    with pytest.raises(ValueError, match="base and quote must differ"):
        build_fxnewsbias_context(
            payload=payload, symbol="EUREUR", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=frozenset(["EUREUR", "EURUSD"]),
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_rejects_not_in_whitelist():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    with pytest.raises(ValueError, match="not in injected forex whitelist"):
        build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=frozenset(["GBPUSD"]),  # EURUSD not in whitelist
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_rejects_wrong_asset_class():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    with pytest.raises(ValueError, match="FXNewsBias context requires asset_class=forex"):
        build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_rejects_wrong_market_domain():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    with pytest.raises(ValueError, match="market_domain must be BINARY"):
        build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain="other",
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_fxnewsbias_context_staleness_reject():
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    # observed 9 hours after generated_at (max 8h)
    observed = datetime(2026, 8, 21, 18, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="stale"):
        build_fxnewsbias_context(
            payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=observed, enabled=True,
        )


def test_build_fxnewsbias_context_future_generated_reject():
    # generated_at in future vs observed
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
            observed_at=observed, enabled=True,
        )


def test_build_fxnewsbias_context_no_raw_scores_in_output():
    """Context must NOT leak raw scores — only directional bias."""
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    ctx = build_fxnewsbias_context(
        payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        observed_at=OBSERVED_AT, enabled=True,
    )
    # Summary has directional only
    assert "EUR bearish" in ctx.summary
    assert "USD bullish" in ctx.summary
    assert "45" not in ctx.summary  # no raw score
    assert "72" not in ctx.summary
    # Extra has biases but NOT raw scores
    assert "base_bias" in ctx.extra
    assert "quote_bias" in ctx.extra
    assert "base_score" not in ctx.extra
    assert "quote_score" not in ctx.extra


# ──────────────────────────────────────────────────────────────────────
# build_cftc_cot_context Tests — enabled flag, mapping, staleness
# ──────────────────────────────────────────────────────────────────────

def test_build_cftc_cot_context_disabled_returns_none():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    ctx = build_cftc_cot_context(
        records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        symbol_to_market_code=SYMBOL_TO_MARKET_CODE, enabled=False,
    )
    assert ctx is None


def test_build_cftc_cot_context_enabled_true_returns_context():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    ctx = build_cftc_cot_context(
        records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
        observed_at=OBSERVED_AT, enabled=True,
    )
    assert isinstance(ctx, ForexSentimentContext)
    assert ctx.provider == "cftc_cot"
    assert ctx.context_only is True


def test_build_cftc_cot_context_requires_symbol_to_market_code():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError, match="symbol_to_market_code mapping required"):
        build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=None, observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_cftc_cot_context_no_mapping_for_symbol():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError, match="No market_code mapping for symbol"):
        build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code={"GBPUSD": "090741"},  # EURUSD missing
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_cftc_cot_context_no_matching_records():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError, match="No COT records for market_code"):
        build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code={"EURUSD": "999999"},  # no matching records
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_cftc_cot_context_staleness_reject():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    # observed 15 days after published (max 14)
    observed = datetime(2026, 9, 5, 12, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="No eligible COT publications"):
        build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=observed, enabled=True,
        )


def test_build_cftc_cot_context_published_after_observed_reject():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    observed = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)  # before published
    with pytest.raises(ValueError, match="No eligible COT publications"):
        build_cftc_cot_context(
            records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=observed, enabled=True,
        )


def test_build_cftc_cot_context_index_requires_mapping():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError, match="index_symbols_mapping required"):
        build_cftc_cot_context(
            records=records, symbol="SPX", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
            index_symbols_mapping=None, symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_cftc_cot_context_index_symbol_not_in_mapping():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError, match="index symbol.*not in injected index mapping"):
        build_cftc_cot_context(
            records=records, symbol="SPX", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
            index_symbols_mapping={"NDX": "NASDAQ100"},  # SPX missing
            symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
            observed_at=OBSERVED_AT, enabled=True,
        )


def test_build_cftc_cot_context_no_raw_counts_in_output():
    """COT context must NOT leak raw positioning numbers."""
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    ctx = build_cftc_cot_context(
        records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
        observed_at=OBSERVED_AT, enabled=True,
    )
    # Summary has directional only
    assert "noncomm long" in ctx.summary or "noncomm short" in ctx.summary or "noncomm flat" in ctx.summary
    assert "45000" not in ctx.summary  # no raw count
    assert "32000" not in ctx.summary
    # Extra has net direction but NOT raw counts
    assert "noncomm_net_dir" in ctx.extra
    assert "comm_net_dir" in ctx.extra
    assert "noncomm_long" not in ctx.extra
    assert "noncomm_short" not in ctx.extra


def test_build_cftc_cot_context_selects_latest_eligible():
    # Multiple records for same market_code, different dates
    multi_csv = f"""published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,noncomm_spread,comm_long,comm_short,total_long,total_short,publication_source_url
2026-08-21T15:30:00+00:00,2026-08-19,099741,EURO FX,50000,40000,5000,70000,80000,120000,120000,https://cftc.gov/21
2026-08-20T15:30:00+00:00,2026-08-18,099741,EURO FX,48000,42000,5000,70000,80000,120000,120000,https://cftc.gov/20
2026-08-19T15:30:00+00:00,2026-08-17,099741,EURO FX,45000,45000,5000,70000,80000,120000,120000,https://cftc.gov/19
"""
    records = parse_cftc_cot_csv(multi_csv)
    ctx = build_cftc_cot_context(
        records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        symbol_to_market_code={"EURUSD": "099741"},
        observed_at=datetime(2026, 8, 21, 18, 0, 0, tzinfo=timezone.utc),
        enabled=True,
    )
    # Should pick latest (Aug 21)
    assert ctx.published_at == datetime(2026, 8, 21, 15, 30, tzinfo=timezone.utc)
    assert ctx.extra["published_at"] == "2026-08-21T15:30:00+00:00"


def test_build_cftc_cot_context_index_valid():
    """Index symbol with proper mapping works."""
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    ctx = build_cftc_cot_context(
        records=records, symbol="SPX", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.INDEX, allowed_symbols=FOREX_WHITELIST,
        index_symbols_mapping=INDEX_MAPPING,
        symbol_to_market_code=SYMBOL_TO_MARKET_CODE,
        observed_at=OBSERVED_AT, enabled=True,
    )
    assert isinstance(ctx, ForexSentimentContext)
    assert ctx.asset_class == AssetClass.INDEX
    assert ctx.symbol == "SPX"


# ──────────────────────────────────────────────────────────────────────
# Forex Symbol Validation Tests
# ──────────────────────────────────────────────────────────────────────

def test_valid_forex_pairs_exact_six_known():
    """All valid pairs must be 6 chars from EXPECTED_CURRENCIES."""
    for pair in VALID_FOREX_PAIRS:
        assert len(pair) == 6
        base, quote = pair[:3], pair[3:]
        assert base in EXPECTED_CURRENCIES
        assert quote in EXPECTED_CURRENCIES
        assert base != quote

def test_forex_whitelist_contains_only_valid_pairs():
    """Test whitelist should only contain valid pairs."""
    for pair in FOREX_WHITELIST:
        assert pair in VALID_FOREX_PAIRS


# ──────────────────────────────────────────────────────────────────────
# Query Tracker Tests (not enforced by module)
# ──────────────────────────────────────────────────────────────────────

def test_fxnewsbias_query_tracker_default_limit():
    tracker = FXNewsBiasQueryTracker()
    for i in range(25):
        assert tracker.check_and_increment() is True
    assert tracker.check_and_increment() is False
    assert tracker.remaining() == 0


def test_fxnewsbias_query_tracker_custom_limit():
    tracker = FXNewsBiasQueryTracker(max_queries=5)
    for i in range(5):
        assert tracker.check_and_increment() is True
    assert tracker.check_and_increment() is False


def test_fxnewsbias_query_tracker_date_rollover():
    dates = [
        datetime(2026, 8, 21, 12, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 22, 0, 0, 0, tzinfo=timezone.utc),
    ]
    idx = [0]
    tracker = FXNewsBiasQueryTracker(max_queries=2, clock=lambda: dates[idx[0]])
    assert tracker.check_and_increment() is True
    assert tracker.check_and_increment() is True
    assert tracker.check_and_increment() is False
    idx[0] = 1
    assert tracker.check_and_increment() is True


# ──────────────────────────────────────────────────────────────────────
# Timestamp Boundary Tests
# ──────────────────────────────────────────────────────────────────────

def test_fxnb_max_age_hours_constant():
    assert FXNB_MAX_AGE_HOURS == 8

def test_cot_max_age_days_constant():
    assert COT_MAX_AGE_DAYS == 14


# ──────────────────────────────────────────────────────────────────────
# Default OFF Flag Tests
# ──────────────────────────────────────────────────────────────────────

def test_enabled_false_by_default():
    """Module has no auto-enabled flag — caller must explicitly enable."""
    payload = parse_fxnewsbias_json(SYNTHETIC_FXNB_JSON)
    # build_fxnewsbias_context defaults to enabled=False
    ctx = build_fxnewsbias_context(
        payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
    )
    assert ctx is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


@pytest.mark.parametrize("field,value", [("required", "true"), ("text", ""), ("url", "")])
def test_invalid_attribution_rejected(field, value):
    import json
    raw = json.loads(SYNTHETIC_FXNB_JSON)
    raw["attribution"][field] = value
    with pytest.raises(ValueError):
        parse_fxnewsbias_json(json.dumps(raw))


def test_individual_currency_stale_rejected():
    import json
    raw = json.loads(SYNTHETIC_FXNB_JSON)
    raw["data"][1]["updated_at"] = (OBSERVED_AT-timedelta(hours=9)).isoformat()
    payload = parse_fxnewsbias_json(json.dumps(raw))
    with pytest.raises(ValueError, match="stale"):
        build_fxnewsbias_context(payload=payload, symbol="EURUSD", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
            observed_at=OBSERVED_AT, enabled=True)


def test_optional_cot_counts_unknown_not_flat():
    raw = f"published_at,as_of_date,market_code,market_name,noncomm_long,noncomm_short,publication_source_url\n{PUBLISHED_AT.isoformat()},2026-08-19,099741,EURO FX,50,40,https://example.invalid/synthetic-report"
    records = parse_cftc_cot_csv(raw)
    ctx = build_cftc_cot_context(records=records, symbol="EURUSD", market_domain=MarketDomain.BINARY,
        asset_class=AssetClass.FOREX, allowed_symbols=FOREX_WHITELIST,
        symbol_to_market_code=SYMBOL_TO_MARKET_CODE, observed_at=OBSERVED_AT, enabled=True)
    assert ctx.extra["comm_net_dir"] == "unknown"
    assert ctx.delay_hours == 63


def test_non_forex_synthetic_cannot_be_claimed_index():
    records = parse_cftc_cot_csv(SYNTHETIC_COT_CSV)
    with pytest.raises(ValueError):
        build_cftc_cot_context(records=records, symbol="BOOM1000", market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.INDEX, allowed_symbols=frozenset({"BOOM1000"}),
            index_symbols_mapping={"BOOM1000":"SP500"}, symbol_to_market_code={"BOOM1000":"SP500"},
            observed_at=OBSERVED_AT, enabled=True)


@pytest.mark.parametrize("count", [0, 26, True, 3.5])
def test_query_tracker_cannot_raise_provider_ceiling(count):
    with pytest.raises(ValueError):
        FXNewsBiasQueryTracker(max_queries=count)


def test_cot_blank_publication_provenance_rejected():
    raw = SYNTHETIC_COT_CSV.replace("https://example.invalid/synthetic-report", "")
    with pytest.raises(ValueError, match="URL"):
        parse_cftc_cot_csv(raw)
