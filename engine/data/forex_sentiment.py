"""Forex sentiment parsers (FXNewsBias JSON + CFTC COT CSV) - OFFLINE ONLY, SHADOW MODE.

This module provides PURE PARSERS with NO NETWORK CALLS, NO API KEYS, NO ORDER EXECUTION.
All data must be manually downloaded and injected by caller.

HARD RULES (never break):
- enabled=False by default. build_*_context returns None if enabled=False.
- market_domain must be BINARY, asset_class in {forex, index}.
- Forex: symbol MUST be EXACT 6-char known currency pair from injected whitelist,
  base/quote must match known currencies. Not just synthetic denylist.
- Index: ONLY via explicit injected index_symbols approved mapping dict.
- REJECT R_100/R_75/R_50 and ANY synthetic, even if caller whitelist includes them.
- No forex added to engine default symbols.
- No sentiment data injected into orchestrator/score/decision yet.
- FXNewsBias: max 25 queries UTC/day (configurable), no network collector, no API key here.
- Attribution: "Data by FXNewsBias" + URL; metadata states 3-6h delay, context_only=True.
- CFTC: weekly positioning published Friday for Tuesday, not real-time sentiment.
- No Myfxbook (reproduction license not confirmed).
- Context helper: NO raw/training score export. Return ONLY allowed summary context.
- All timestamps: timezone-aware UTC only. Reject naive/future/stale.

Sources (read externally, documented for reference):
- FXNewsBias: https://fxnewsbias.com/developers, https://fxnewsbias.com/terms
- CFTC COT: https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm, https://www.cftc.gov/WebPolicy/index.htm
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from engine.data.market_domain import MarketDomain


# ──────────────────────────────────────────────────────────────────────
# FXNewsBias - official schema (fxnb.sentiment.v1)
# ──────────────────────────────────────────────────────────────────────

EXPECTED_SCHEMA = "fxnb.sentiment.v1"
# Exactly 8 currencies in fixed order
EXPECTED_CURRENCIES = ("USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD")
# Valid forex pairs (base/quote from EXPECTED_CURRENCIES, distinct)
VALID_FOREX_PAIRS = frozenset([
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
    "EURGBP", "EURJPY", "EURCHF", "EURCAD", "EURAUD", "EURNZD",
    "GBPJPY", "GBPCHF", "GBPCAD", "GBPAUD", "GBPNZD",
    "CHFJPY", "CADJPY", "AUDJPY", "NZDJPY",
    "AUDCAD", "AUDCHF", "AUDNZD",
    "CADCHF", "NZDCHF",
    "NZDCAD",
])
FXNB_ATTRIBUTION_TEXT = "Data by FXNewsBias"
FXNB_ATTRIBUTION_URL = "https://fxnewsbias.com"
FXNB_DELAY_HOURS = 3  # documented 3-6h delay
FXNB_MAX_QUERIES_PER_DAY = 25
# Staleness thresholds
FXNB_MAX_AGE_HOURS = 8
COT_MAX_AGE_DAYS = 14


class AssetClass(str, Enum):
    """Asset class for forex sentiment context."""
    FOREX = "forex"
    INDEX = "index"


@dataclass(frozen=True)
class FXNewsBiasRecord:
    """Parsed FXNewsBias record for a single currency."""
    currency: str
    score: int  # 0..100
    bias: str   # Bullish / Bearish / Neutral
    updated_at: datetime  # timezone-aware UTC

    def __post_init__(self):
        if not isinstance(self.score, int) or isinstance(self.score, bool):
            raise ValueError(f"score must be int non-bool, got {type(self.score).__name__}")
        if not (0 <= self.score <= 100):
            raise ValueError(f"score must be 0..100, got {self.score}")
        if self.bias not in ("Bullish", "Bearish", "Neutral"):
            raise ValueError(f"bias must be Bullish/Bearish/Neutral, got {self.bias}")
        if self.currency not in EXPECTED_CURRENCIES:
            raise ValueError(f"unexpected currency {self.currency}")
        if self.updated_at.tzinfo is None or self.updated_at.tzinfo.utcoffset(self.updated_at) is None:
            raise ValueError(f"updated_at must be timezone-aware UTC, got {self.updated_at}")


@dataclass(frozen=True)
class FXNewsBiasPayload:
    """Full parsed FXNewsBias payload with metadata."""
    schema: str
    generated_at: datetime
    next_update_expected: datetime | None
    delayed: bool
    delay_hours: int
    attribution_text: str
    attribution_url: str
    data: tuple[FXNewsBiasRecord, ...]  # exactly 8 currencies in fixed order

    def __post_init__(self):
        if self.schema != EXPECTED_SCHEMA:
            raise ValueError(f"unexpected schema {self.schema}, expected {EXPECTED_SCHEMA}")
        if len(self.data) != 8:
            raise ValueError(f"expected exactly 8 currencies, got {len(self.data)}")
        for i, expected in enumerate(EXPECTED_CURRENCIES):
            if self.data[i].currency != expected:
                raise ValueError(f"currency order mismatch at index {i}: expected {expected}, got {self.data[i].currency}")
        # generated_at must be aware UTC
        if self.generated_at.tzinfo is None or self.generated_at.tzinfo.utcoffset(self.generated_at) is None:
            raise ValueError(f"generated_at must be timezone-aware UTC")
        # each updated_at <= generated_at
        for rec in self.data:
            if rec.updated_at > self.generated_at:
                raise ValueError(f"updated_at {rec.updated_at} > generated_at {self.generated_at} for {rec.currency}")


def parse_fxnewsbias_json(raw_json: str, *, source_url: str = "") -> FXNewsBiasPayload:
    """Parse FXNewsBias JSON (schema fxnb.sentiment.v1) into typed payload.

    Args:
        raw_json: Raw JSON string from FXNewsBias (manually downloaded).
        source_url: Source URL for attribution (injected by caller).

    Returns:
        FXNewsBiasPayload with validated data.

    Raises:
        ValueError: If schema, currency order, values, or timestamps invalid.
    """
    obj = json.loads(raw_json)

    # Validate schema
    schema = obj.get("schema")
    if schema != EXPECTED_SCHEMA:
        raise ValueError(f"invalid schema: {schema}, expected {EXPECTED_SCHEMA}")

    # Parse timestamps (must be aware UTC)
    generated_at = _parse_iso_aware(obj.get("generated_at"))
    next_update = obj.get("next_update_expected")
    next_update_expected = _parse_iso_aware(next_update) if next_update else None

    # Attribution (required by terms)
    attribution = obj.get("attribution", {})
    if attribution.get("required") is not True:
        raise ValueError("attribution.required must be true")
    attribution_text = attribution.get("text", FXNB_ATTRIBUTION_TEXT)
    attribution_url = attribution.get("url", FXNB_ATTRIBUTION_URL)

    # Delay metadata (free tier includes delayed:true, delay_hours:3)
    delayed = obj.get("delayed", True)
    delay_hours = obj.get("delay_hours", FXNB_DELAY_HOURS)
    if not isinstance(delayed, bool) or not isinstance(delay_hours, int) or isinstance(delay_hours, bool) or delay_hours < 0:
        raise ValueError("invalid delay metadata")
    if not isinstance(attribution_text, str) or not attribution_text.strip():
        raise ValueError("attribution text required")
    _require_http_url(attribution_url)


    # Parse currency data (exactly 8, fixed order)
    raw_data = obj.get("data", [])
    if len(raw_data) != 8:
        raise ValueError(f"expected 8 currency records, got {len(raw_data)}")

    records = []
    for i, item in enumerate(raw_data):
        currency = item.get("currency")
        expected = EXPECTED_CURRENCIES[i]
        if currency != expected:
            raise ValueError(f"currency order mismatch at index {i}: expected {expected}, got {currency}")
        score = item.get("score")
        if not isinstance(score, int) or isinstance(score, bool):
            raise ValueError(f"score must be int non-bool for {currency}, got {type(score).__name__}")
        bias = item.get("bias")
        updated_at = _parse_iso_aware(item.get("updated_at"))
        records.append(FXNewsBiasRecord(currency, score, bias, updated_at))

    return FXNewsBiasPayload(
        schema=schema,
        generated_at=generated_at,
        next_update_expected=next_update_expected,
        delayed=delayed,
        delay_hours=delay_hours,
        attribution_text=attribution_text,
        attribution_url=attribution_url,
        data=tuple(records),
    )


# ──────────────────────────────────────────────────────────────────────
# CFTC COT - INTERNAL NORMALIZED CONTRACT (NOT official schema)
# ──────────────────────────────────────────────────────────────────────

# REQUIRED columns for INTERNAL normalized CSV contract
COT_REQUIRED_COLUMNS = frozenset([
    "published_at",           # ISO datetime with timezone - when report was published
    "as_of_date",             # ISO date (YYYY-MM-DD) - positioning as-of (Tuesday), midnight UTC
    "market_code",            # CFTC market code (string)
    "market_name",            # Descriptive name
    "noncomm_long",           # Non-commercial long (int)
    "noncomm_short",          # Non-commercial short (int)
    "publication_source_url", # URL of source report for provenance
])
# Optional columns (will default to None if missing)
COT_OPTIONAL_COLUMNS = frozenset([
    "noncomm_spread",
    "comm_long",
    "comm_short",
    "total_long",
    "total_short",
])


@dataclass(frozen=True)
class COTRecord:
    """Single COT record - INTERNAL normalized contract."""
    published_at: datetime          # Report publication timestamp (aware UTC)
    as_of_date: datetime            # Positioning as-of date (midnight UTC)
    market_code: str                # CFTC market code
    market_name: str                # Descriptive name
    noncomm_long: int               # Non-commercial long
    noncomm_short: int              # Non-commercial short
    noncomm_spread: int | None             # Non-commercial spread
    comm_long: int | None                  # Commercial long
    comm_short: int | None                 # Commercial short
    total_long: int | None                 # Total long
    total_short: int | None                # Total short
    publication_source_url: str     # Source URL for provenance

    def __post_init__(self):
        _require_http_url(self.publication_source_url)
        if not self.market_code.strip() or not self.market_name.strip():
            raise ValueError("market code/name required")
        # All timestamps must be aware UTC
        for field_name in ("published_at", "as_of_date"):
            val = getattr(self, field_name)
            if val.tzinfo is None or val.tzinfo.utcoffset(val) is None:
                raise ValueError(f"{field_name} must be timezone-aware UTC, got {val}")
        # as_of_date should be at midnight (date only)
        if self.as_of_date.hour != 0 or self.as_of_date.minute != 0 or self.as_of_date.second != 0:
            raise ValueError(f"as_of_date must be midnight UTC, got {self.as_of_date}")
        # as_of_date <= published_at (positioning date before/at publication)
        if self.as_of_date > self.published_at:
            raise ValueError(f"as_of_date {self.as_of_date} > published_at {self.published_at}")
        # Numeric fields non-negative
        for field_name in ("noncomm_long", "noncomm_short", "noncomm_spread",
                           "comm_long", "comm_short", "total_long", "total_short"):
            val = getattr(self, field_name)
            if val is None and field_name not in ("noncomm_long", "noncomm_short"):
                continue
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise ValueError(f"{field_name} cannot be negative: {val}")


def parse_cftc_cot_csv(raw_csv: str, *, source_url: str = "") -> list[COTRecord]:
    """Parse INTERNAL NORMALIZED COT CSV into typed records.

    This does NOT claim to parse official CFTC CSV directly.
    Caller must transform official CSV to INTERNAL contract first.

    REQUIRED columns: published_at, as_of_date, market_code, market_name,
                      noncomm_long, noncomm_short, publication_source_url
    OPTIONAL: noncomm_spread, comm_long, comm_short, total_long, total_short

    Args:
        raw_csv: Raw CSV content in INTERNAL normalized format.
        source_url: Fallback source URL if column missing.

    Returns:
        List of COTRecord objects.

    Raises:
        ValueError: If required columns missing, invalid data, or timestamps invalid.
    """
    lines = raw_csv.strip().splitlines()
    if not lines:
        return []

    reader = csv.DictReader(lines)
    if not reader.fieldnames:
        return []

    # Check required columns only
    missing = COT_REQUIRED_COLUMNS - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    records = []
    for row_num, row in enumerate(reader, start=1):
        # Skip empty rows
        if not row.get("market_code") and not row.get("market_name"):
            continue

        # Parse required fields
        try:
            published_at = _parse_iso_aware(row["published_at"])
            as_of_date = _parse_date_midnight_utc(row["as_of_date"])
            market_code = row["market_code"].strip()
            market_name = row["market_name"].strip()
            noncomm_long = _parse_int_required(row["noncomm_long"], "noncomm_long", row_num)
            noncomm_short = _parse_int_required(row["noncomm_short"], "noncomm_short", row_num)
            publication_source_url = row.get("publication_source_url", source_url).strip()
        except (ValueError, KeyError) as e:
            raise ValueError(f"Row {row_num}: {e}") from e

        # Optional fields with defaults
        noncomm_spread = _parse_int_optional(row.get("noncomm_spread"), "noncomm_spread", row_num)
        comm_long = _parse_int_optional(row.get("comm_long"), "comm_long", row_num)
        comm_short = _parse_int_optional(row.get("comm_short"), "comm_short", row_num)
        total_long = _parse_int_optional(row.get("total_long"), "total_long", row_num)
        total_short = _parse_int_optional(row.get("total_short"), "total_short", row_num)

        records.append(COTRecord(
            published_at=published_at,
            as_of_date=as_of_date,
            market_code=market_code,
            market_name=market_name,
            noncomm_long=noncomm_long,
            noncomm_short=noncomm_short,
            noncomm_spread=noncomm_spread,
            comm_long=comm_long,
            comm_short=comm_short,
            total_long=total_long,
            total_short=total_short,
            publication_source_url=publication_source_url,
        ))

    return records


# ──────────────────────────────────────────────────────────────────────
# Injection Gate & Context Builders
# ──────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ForexSentimentContext:
    """Context injected into the engine (summary only, NO raw scores)."""
    provider: str                  # "fxnewsbias" | "cftc_cot"
    observed_at: datetime          # when parser ran (UTC, aware)
    published_at: datetime         # data publication time (from source, aware UTC)
    source_url: str                # source URL for attribution
    attribution: str               # required attribution text
    asset_class: AssetClass        # forex | index
    symbol: str                    # e.g., "EURUSD" or "SPX"
    market_domain: MarketDomain    # must be BINARY
    context_only: bool             # always True - no raw scores leaked
    delay_hours: int               # data delay (FXNewsBias: 3-6h, COT: ~72h)
    summary: str                   # human-readable summary for context
    extra: dict[str, Any]          # additional structured fields (no raw payloads)

    def __post_init__(self):
        if self.market_domain != MarketDomain.BINARY:
            raise ValueError(f"market_domain must be BINARY, got {self.market_domain}")
        if self.asset_class not in (AssetClass.FOREX, AssetClass.INDEX):
            raise ValueError(f"asset_class must be forex or index, got {self.asset_class}")
        if not self.context_only:
            raise ValueError("context_only must be True")
        if not isinstance(self.attribution, str) or not self.attribution.strip():
            raise ValueError("attribution required")
        from urllib.parse import urlparse
        if not isinstance(self.source_url, str):
            raise ValueError("source_url must be HTTP(S)")
        parsed_url = urlparse(self.source_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("source_url must be HTTP(S)")
        # All timestamps aware UTC
        for field_name in ("observed_at", "published_at"):
            val = getattr(self, field_name)
            if val.tzinfo is None or val.tzinfo.utcoffset(val) is None:
                raise ValueError(f"{field_name} must be timezone-aware UTC")


# Symbols that are SYNTHETIC and must ALWAYS be rejected
SYNTHETIC_SYMBOLS = frozenset([
    "R_100", "R_75", "R_50", "R_25", "R_10",
    "1HZ100V", "1HZ75V", "1HZ50V", "1HZ25V", "1HZ10V",
])


def _validate_forex_symbol(symbol: str, allowed_symbols: frozenset[str]) -> tuple[str, str]:
    """Validate forex symbol: exact 6-char known pair, base/quote in EXPECTED_CURRENCIES, distinct.
    Returns (base_currency, quote_currency).
    """
    if symbol in SYNTHETIC_SYMBOLS:
        raise ValueError(f"synthetic symbol {symbol} is forbidden")
    if symbol not in allowed_symbols:
        raise ValueError(f"symbol {symbol} not in injected forex whitelist")
    if len(symbol) != 6:
        raise ValueError(f"forex symbol must be 6 chars, got {symbol}")
    base = symbol[:3]
    quote = symbol[3:]
    if base not in EXPECTED_CURRENCIES or quote not in EXPECTED_CURRENCIES:
        raise ValueError(f"forex symbol currencies must be in {EXPECTED_CURRENCIES}, got {base}/{quote}")
    if base == quote:
        raise ValueError(f"forex symbol base and quote must differ, got {symbol}")
    if symbol not in VALID_FOREX_PAIRS:
        raise ValueError(f"forex symbol {symbol} not a valid known pair")
    return base, quote


def _validate_index_symbol(symbol: str, index_symbols_mapping: dict[str, str] | None) -> str:
    """Validate index symbol via explicit injected mapping.
    index_symbols_mapping: dict {symbol -> market_code}
    Returns the mapped market_code.
    """
    if symbol not in {"SPX", "SP500", "NAS100", "US30", "DAX", "FTSE100", "NIKKEI225"}:
        raise ValueError("unknown index or synthetic symbol")
    if index_symbols_mapping is None:
        raise ValueError("index_symbols_mapping required for index asset_class")
    if symbol not in index_symbols_mapping:
        raise ValueError(f"index symbol {symbol} not in injected index mapping")
    if symbol in SYNTHETIC_SYMBOLS:
        raise ValueError(f"synthetic symbol {symbol} is forbidden")
    return index_symbols_mapping[symbol]


def build_fxnewsbias_context(
    *,
    payload: FXNewsBiasPayload,
    symbol: str,
    market_domain: MarketDomain,
    asset_class: AssetClass,
    allowed_symbols: frozenset[str],
    index_symbols_mapping: dict[str, str] | None = None,
    observed_at: datetime | None = None,
    source_url: str = FXNB_ATTRIBUTION_URL,
    enabled: bool = False,
) -> ForexSentimentContext | None:
    """Build injection context from FXNewsBias payload for a forex pair.

    Args:
        payload: Parsed FXNewsBias payload.
        symbol: Trading symbol (e.g., "EURUSD").
        market_domain: Must be BINARY.
        asset_class: Must be FOREX.
        allowed_symbols: Injected forex whitelist (caller provides).
        index_symbols_mapping: Required if asset_class=INDEX (ignored for forex).
        observed_at: When parser ran (defaults to now UTC, aware).
        source_url: Source URL for attribution.
        enabled: If False, returns None immediately (default False).

    Returns:
        ForexSentimentContext with summary only (NO raw scores), or None if disabled.

    Raises:
        ValueError: If gate validation fails or staleness exceeded.
    """
    if not enabled:
        return None

    if market_domain != MarketDomain.BINARY:
        raise ValueError(f"market_domain must be BINARY, got {market_domain}")
    if asset_class != AssetClass.FOREX:
        raise ValueError(f"FXNewsBias context requires asset_class=forex, got {asset_class}")

    base_currency, quote_currency = _validate_forex_symbol(symbol, allowed_symbols)

    observed = observed_at or datetime.now(timezone.utc)
    if observed.tzinfo is None or observed.tzinfo.utcoffset(observed) is None:
        raise ValueError("observed_at must be timezone-aware UTC")

    # Staleness check: generated_at <= observed, and max 8h old
    if payload.generated_at > observed:
        raise ValueError(f"generated_at {payload.generated_at} is in future vs observed {observed}")
    age_hours = (observed - payload.generated_at).total_seconds() / 3600
    if age_hours > FXNB_MAX_AGE_HOURS:
        raise ValueError(f"FXNewsBias data stale: {age_hours:.1f}h > {FXNB_MAX_AGE_HOURS}h max")

    for record in payload.data:
        if record.updated_at > payload.generated_at or (observed-record.updated_at).total_seconds() > 8*3600:
            raise ValueError("currency updated_at future or stale")
    # Get biases for both currencies (NO raw scores in output)
    base_rec = next(r for r in payload.data if r.currency == base_currency)
    quote_rec = next(r for r in payload.data if r.currency == quote_currency)

    published = payload.generated_at

    # Summary: directional bias ONLY, NO numeric scores
    base_dir = "bullish" if base_rec.bias == "Bullish" else "bearish" if base_rec.bias == "Bearish" else "neutral"
    quote_dir = "bullish" if quote_rec.bias == "Bullish" else "bearish" if quote_rec.bias == "Bearish" else "neutral"
    summary = (f"FXNewsBias {symbol}: {base_currency} {base_dir}, {quote_currency} {quote_dir}; "
               f"delayed {payload.delay_hours}h, context_only")

    return ForexSentimentContext(
        provider="fxnewsbias",
        observed_at=observed,
        published_at=published,
        source_url=payload.attribution_url,
        attribution=payload.attribution_text,
        asset_class=asset_class,
        symbol=symbol,
        market_domain=market_domain,
        context_only=True,
        delay_hours=payload.delay_hours,
        summary=summary,
        extra={
            "base_currency": base_currency,
            "quote_currency": quote_currency,
            "base_bias": base_rec.bias,
            "quote_bias": quote_rec.bias,
            "schema": payload.schema,
            "delayed": payload.delayed,
            # NO numeric scores
        },
    )


def build_cftc_cot_context(
    *,
    records: list[COTRecord],
    symbol: str,
    market_domain: MarketDomain,
    asset_class: AssetClass,
    allowed_symbols: frozenset[str],
    index_symbols_mapping: dict[str, str] | None = None,
    symbol_to_market_code: dict[str, str] | None = None,
    observed_at: datetime | None = None,
    source_url: str = "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm",
    enabled: bool = False,
) -> ForexSentimentContext | None:
    """Build injection context from CFTC COT records for a symbol.

    Args:
        records: Parsed COT records (INTERNAL normalized contract).
        symbol: Trading symbol (e.g., "EURUSD" or "SPX").
        market_domain: Must be BINARY.
        asset_class: FOREX or INDEX.
        allowed_symbols: Injected forex whitelist (for forex).
        index_symbols_mapping: Required if asset_class=INDEX.
        symbol_to_market_code: REQUIRED mapping {symbol -> market_code} for exact selection.
        observed_at: When parser ran (defaults to now UTC, aware).
        source_url: Fallback source URL.
        enabled: If False, returns None immediately (default False).

    Returns:
        ForexSentimentContext with directional net positioning summary only, or None if disabled.

    Raises:
        ValueError: If gate validation fails, mapping missing, no match, or staleness exceeded.
    """
    if not enabled:
        return None

    if market_domain != MarketDomain.BINARY:
        raise ValueError(f"market_domain must be BINARY, got {market_domain}")

    observed = observed_at or datetime.now(timezone.utc)
    if observed.tzinfo is None or observed.tzinfo.utcoffset(observed) is None:
        raise ValueError("observed_at must be timezone-aware UTC")

    # Validate symbol per asset_class
    if asset_class == AssetClass.FOREX:
        _validate_forex_symbol(symbol, allowed_symbols)
        if symbol_to_market_code is None:
            raise ValueError("symbol_to_market_code mapping required for forex COT")
        market_code = symbol_to_market_code.get(symbol)
        if not market_code:
            raise ValueError(f"No market_code mapping for symbol {symbol}")
    elif asset_class == AssetClass.INDEX:
        market_code = _validate_index_symbol(symbol, index_symbols_mapping)
        if symbol_to_market_code is None:
            raise ValueError("symbol_to_market_code mapping required for index COT")
        # Verify consistency
        if symbol_to_market_code.get(symbol) != market_code:
            raise ValueError(f"symbol_to_market_code mismatch for {symbol}")
    else:
        raise ValueError(f"asset_class must be forex or index, got {asset_class}")

    # Filter records for this market_code
    matching = [r for r in records if r.market_code == market_code]
    if not matching:
        raise ValueError(f"No COT records for market_code {market_code} (symbol {symbol})")

    # Select latest eligible publication: published_at <= observed, max 14 days old
    eligible = [
        r for r in matching
        if r.published_at <= observed
        and (observed - r.published_at).total_seconds() / 86400 <= COT_MAX_AGE_DAYS
    ]
    if not eligible:
        raise ValueError(f"No eligible COT publications for {symbol} within {COT_MAX_AGE_DAYS} days")

    latest = max(eligible, key=lambda r: r.published_at)

    # Staleness checks
    if latest.published_at > observed:
        raise ValueError(f"published_at {latest.published_at} > observed {observed}")
    if latest.as_of_date > latest.published_at:
        raise ValueError(f"as_of_date {latest.as_of_date} > published_at {latest.published_at}")

    # Directional net positioning summary (NO raw counts)
    net_noncomm = latest.noncomm_long - latest.noncomm_short
    net_comm = None if latest.comm_long is None or latest.comm_short is None else latest.comm_long - latest.comm_short
    noncomm_dir = "long" if net_noncomm > 0 else "short" if net_noncomm < 0 else "flat"
    comm_dir = "unknown" if net_comm is None else "long" if net_comm > 0 else "short" if net_comm < 0 else "flat"

    summary = (f"CFTCCOT {symbol}: noncomm {noncomm_dir}, comm {comm_dir}; "
               f"published {latest.published_at.date()}, as-of {latest.as_of_date.date()}; "
               f"weekly positioning, context_only")

    return ForexSentimentContext(
        provider="cftc_cot",
        observed_at=observed,
        published_at=latest.published_at,
        source_url=latest.publication_source_url or source_url,
        attribution="CFTC Commitments of Traders",
        asset_class=asset_class,
        symbol=symbol,
        market_domain=market_domain,
        context_only=True,
        delay_hours=int((latest.published_at-latest.as_of_date).total_seconds() // 3600),
        summary=summary,
        extra={
            "market_code": market_code,
            "market_name": latest.market_name,
            "published_at": latest.published_at.isoformat(),
            "as_of_date": latest.as_of_date.date().isoformat(),
            "publication_source_url": latest.publication_source_url,
            "noncomm_net_dir": noncomm_dir,
            "comm_net_dir": comm_dir,
            # NO raw counts
        },
    )


# ──────────────────────────────────────────────────────────────────────
# Daily query limit tracker (FXNewsBias: max 25/day) - NOT enforced by this module
# ──────────────────────────────────────────────────────────────────────

class FXNewsBiasQueryTracker:
    """Tracks FXNewsBias queries per UTC day (max 25 by default).

    No persistence - in-memory only for this process lifetime.
    This module does NOT enforce it; caller may use if they fetch data.
    """

    def __init__(self, max_queries: int = FXNB_MAX_QUERIES_PER_DAY, clock=None):
        if not isinstance(max_queries, int) or isinstance(max_queries, bool) or not 1 <= max_queries <= 25:
            raise ValueError("max_queries must be int 1..25")
        self.max_queries = max_queries
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._counts: dict[str, int] = {}  # date_str -> count

    def _today_key(self) -> str:
        current = self.clock()
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("clock must be aware")
        return current.astimezone(timezone.utc).date().isoformat()

    def check_and_increment(self) -> bool:
        """Check if query allowed, increment counter. Returns True if allowed."""
        key = self._today_key()
        current = self._counts.get(key, 0)
        if current >= self.max_queries:
            return False
        self._counts[key] = current + 1
        return True

    def remaining(self) -> int:
        key = self._today_key()
        return max(0, self.max_queries - self._counts.get(key, 0))

    def reset(self) -> None:
        self._counts.clear()


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────

def _parse_iso_aware(value: str | None) -> datetime:
    """Parse ISO timestamp, require timezone-aware UTC."""
    if not value:
        raise ValueError("missing timestamp")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"timestamp must be timezone-aware, got {value}")
    # Convert to UTC
    return dt.astimezone(timezone.utc)


def _parse_date_midnight_utc(value: str | None) -> datetime:
    """Parse ISO date (YYYY-MM-DD) as midnight UTC."""
    if not value:
        raise ValueError("missing date")
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError(f"invalid date format (expected YYYY-MM-DD): {value}")


def _parse_int_required(value: str | None, field_name: str, row_num: int) -> int:
    if value is None or value == "":
        raise ValueError(f"Row {row_num}: missing required field {field_name}")
    try:
        return int(value.replace(",", ""))
    except ValueError:
        raise ValueError(f"Row {row_num}: invalid int for {field_name}: {value}")


def _parse_int_optional(value: str | None, field_name: str, row_num: int) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value.replace(",", ""))
    except ValueError:
        raise ValueError(f"Row {row_num}: invalid int for {field_name}: {value}")


def _require_http_url(value: str) -> None:
    if not isinstance(value, str) or urlparse(value).scheme not in {"https", "http"} or not urlparse(value).netloc:
        raise ValueError("source URL required")
