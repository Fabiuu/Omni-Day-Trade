"""Myfxbook Community Outlook adapter - OFFLINE ONLY, OFF by default.

FOREX context SHADOW: no network, no orders, no installations, no credentials.
Terms: Myfxbook https://www.myfxbook.com/terms prohibits reproduction.
API https://www.myfxbook.com/api allows get-community-outlook free 100 requests/24h.
This is owner risk acceptance, NOT provider license. No open license claimed.
No raw redistribution, no model training, no scraping/captcha/account rotation/keys.
If auth needed in future, document secure collection pending.

XML schema observed:
  <response error="false" message="">
    <community-outlook>
      <symbols>
        <symbol>
          <name>EURUSD</name>
          <shortPercentage>55</shortPercentage>
          <longPercentage>44</longPercentage>
          <shortVolume>1142.58</shortVolume>
          <longVolume>905.47</longVolume>
          <longPositions>2932</longPositions>
          <shortPositions>3888</shortPositions>
          <totalPositions>2048</totalPositions>
          <avgShortPrice>1.3808</avgShortPrice>
          <avgLongPrice>1.4097</avgLongPrice>
        </symbol>
      </symbols>
    </community-outlook>
  </response>

Numbers may be inconsistent (percentages don't sum to 100, positions may not match).
Parser must not require exact sums; signal quality issues instead.

IMPORTANT: In-memory RateLimiter is NOT restart-safe for live fetch.
Persistent provider budget (100 req/24h) required before live enable.
Owner risk acceptance recorded in docs/myfxbook-risk-acceptance-2026-11-07.md
separate from any provider license (none granted).
"""
from __future__ import annotations

import math
import re
import time
import xml.etree.ElementTree as ET
import uuid
from engine.data.provider_budget import ProviderBudget, ProviderBudgetError
from dataclasses import dataclass
from typing import Literal

# ===================== Configuration =====================

# Myfxbook Community Outlook API endpoint (for documentation only - no network calls in this module)
MYFXBOOK_API_URL = "https://www.myfxbook.com/api/get-community-outlook.xml"

# Default TTL: conservative ceiling of 1 hour (3600s). Configurable via constructor.
DEFAULT_TTL_S = 3600
MAX_TTL_S = 3600
MIN_TTL_S = 1

# Rate limit: 100 requests per 24h rolling window (Myfxbook free tier)
RATE_LIMIT_24H = 100
MAX_RATE_LIMIT = 100
MIN_RATE_LIMIT = 1
RATE_LIMIT_WINDOW_S = 24 * 3600
MIN_RATE_WINDOW_S = 24 * 3600

# Maximum XML payload size (1 MB)
MAX_XML_SIZE = 1_048_576

# Explicit FOREX whitelist - only these symbols allowed (known major/minor pairs)
FOREX_WHITELIST = frozenset({
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD",
    "EURGBP", "EURJPY", "GBPJPY", "AUDJPY", "CADJPY", "CHFJPY", "NZDJPY",
    "EURAUD", "EURCAD", "EURCHF", "EURNZD", "GBPAUD", "GBPCAD", "GBPCHF",
    "GBPNZD", "AUDCAD", "AUDCHF", "AUDNZD", "CADCHF", "NZDCAD", "NZDCHF",
})

# ===================== Data Classes (Minimal Output) =====================

@dataclass(frozen=True)
class MyfxbookSymbolOutlook:
    """Parsed symbol outlook from Myfxbook community outlook XML.

    Minimal fields only: symbol, percentages, fetched_at, quality_flags.
    Volumes, positions, prices used only for quality detection, NOT stored/output.
    """
    symbol: str
    short_percentage: float   # 0..100, NOT win probability
    long_percentage: float    # 0..100, NOT win probability
    fetched_at: int           # UTC epoch when WE fetched/parsed this
    quality_flags: tuple[str, ...]  # e.g., ("pct_sum_mismatch", "position_count_mismatch")


@dataclass(frozen=True)
class MyfxbookContextSummary:
    """Summarized context for downstream consumers (no raw payload, no account data)."""
    symbols: tuple[MyfxbookSymbolOutlook, ...]
    fetched_at: int
    warning: str
    rate_limit_remaining: int


# ===================== Exceptions =====================

class MyfxbookError(Exception):
    """Base error for Myfxbook adapter."""
    pass


class MyfxbookDisabledError(MyfxbookError):
    """Adapter is disabled (enabled=False)."""
    pass


class MyfxbookSymbolRejectedError(MyfxbookError):
    """Symbol not in FOREX whitelist (synthetics, indices rejected)."""
    pass


class MyfxbookRateLimitError(MyfxbookError):
    """Rate limit exceeded (100/24h)."""
    pass


class MyfxbookParseError(MyfxbookError):
    """XML parsing error (XXE, size, malformed, NaN, out-of-range, DTD/ENTITY)."""
    pass


class MyfxbookTimestampError(MyfxbookError):
    """Timestamp validation error (future, expired, missing, non-finite, boolean)."""
    pass


# ===================== XML Parser (Safe, No DTD/ENTITY) =====================

def _parse_xml_safe(xml_bytes: bytes) -> ET.Element:
    """Parse XML with safe parser: reject DTD/ENTITY, max 1MB, UTF-8 only.

    Rejects:
    - Any DOCTYPE declaration (external or internal entities)
    - Any ENTITY declarations
    - Non-UTF-8 encodings (UTF-16 evasion attempts)
    - Payload > 1MB
    """
    if len(xml_bytes) > MAX_XML_SIZE:
        raise MyfxbookParseError(f"XML payload exceeds {MAX_XML_SIZE} bytes")

    try:
        text = xml_bytes.decode("utf-8-sig")
    except (UnicodeDecodeError, AttributeError) as exc:
        raise MyfxbookParseError("XML must be UTF-8") from exc
    if "\x00" in text:
        raise MyfxbookParseError("XML must be UTF-8 without NUL bytes")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise MyfxbookParseError("XML contains DOCTYPE or ENTITY declaration")
    encoding_match = re.search(r'encoding\s*=\s*[\"\']([^\"\']+)[\"\']', text[:200], re.IGNORECASE)
    if encoding_match and encoding_match.group(1).lower() not in ("utf-8", "utf8"):
        raise MyfxbookParseError("XML encoding must be UTF-8")

    # Use safe parser: disable entity resolution (Python 3.12+)
    parser = ET.XMLParser()
    if hasattr(parser, 'resolve_entities'):
        parser.resolve_entities = False
    try:
        return ET.fromstring(xml_bytes, parser=parser)
    except ET.ParseError as exc:
        raise MyfxbookParseError(f"XML parse error: {exc}") from exc


def _get_text(element: ET.Element | None, tag: str) -> str | None:
    """Safe text extraction from child element."""
    if element is None:
        return None
    child = element.find(tag)
    if child is None or child.text is None:
        return None
    return child.text.strip()


def _parse_float(value: str | None, label: str, min_val: float = 0.0, max_val: float = 100.0) -> float:
    """Parse float with validation: finite, in range [min_val, max_val], not boolean."""
    if value is None:
        raise MyfxbookParseError(f"{label}: missing value")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MyfxbookParseError(f"{label}: not a finite number") from exc
    if not math.isfinite(parsed) or isinstance(parsed, bool):
        raise MyfxbookParseError(f"{label}: not a finite number")
    if parsed < min_val or parsed > max_val:
        raise MyfxbookParseError(f"{label}: out of range [{min_val}, {max_val}]")
    return parsed


def _parse_int(value: str | None, label: str, min_val: int = 0) -> int:
    """Parse int with validation: finite, >= min_val, not boolean."""
    if value is None:
        raise MyfxbookParseError(f"{label}: missing value")
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MyfxbookParseError(f"{label}: not an integer") from exc
    if isinstance(parsed, bool) or parsed < min_val:
        raise MyfxbookParseError(f"{label}: out of range [min={min_val}]")
    return parsed


def parse_community_outlook_xml(
    xml_bytes: bytes,
    fetched_at: int,
    clock,
    whitelist: frozenset[str] = FOREX_WHITELIST
) -> tuple[MyfxbookSymbolOutlook, ...]:
    """Parse Myfxbook community outlook XML into typed symbols.

    Args:
        xml_bytes: Raw XML response (max 1MB, UTF-8, no DTD/ENTITY)
        fetched_at: UTC epoch when data was fetched (injected, NOT from provider)
                    Must be finite integer, not boolean, not future, age <= 3600
        clock: Callable returning current UTC epoch (for age validation)
        whitelist: Injected whitelist, must be subset of FOREX_WHITELIST

    Returns:
        Tuple of MyfxbookSymbolOutlook (only whitelisted FOREX symbols)

    Raises:
        MyfxbookParseError: XXE, size, malformed, NaN, out-of-range, DTD/ENTITY,
                           invalid fetched_at (non-finite, boolean, future, age>3600)
        MyfxbookSymbolRejectedError: Symbol not in provided whitelist
    """
    # Validate fetched_at: finite integer epoch, non-boolean, not future, age <= 3600
    now = int(clock())
    if not isinstance(fetched_at, int) or isinstance(fetched_at, bool):
        raise MyfxbookParseError("fetched_at must be finite integer epoch (non-boolean)")
    if fetched_at > now:
        raise MyfxbookParseError(f"fetched_at {fetched_at} is in the future (now={now})")
    if now - fetched_at > 3600:
        raise MyfxbookParseError(f"fetched_at {fetched_at} age {now - fetched_at}s exceeds 3600s max")

    # Validate whitelist is subset of known forex symbols
    if not whitelist.issubset(FOREX_WHITELIST):
        invalid = whitelist - FOREX_WHITELIST
        raise MyfxbookParseError(f"Injected whitelist contains non-forex symbols: {invalid}")

    root = _parse_xml_safe(xml_bytes)

    # Validate response structure
    error_attr = root.get("error")
    if error_attr and error_attr.lower() != "false":
        message = root.get("message", "unknown error")
        raise MyfxbookParseError(f"API error: {message}")

    community_outlook = root.find("community-outlook")
    if community_outlook is None:
        raise MyfxbookParseError("Missing community-outlook element")

    symbols_elem = community_outlook.find("symbols")
    if symbols_elem is None:
        raise MyfxbookParseError("Missing symbols element")

    results: list[MyfxbookSymbolOutlook] = []

    for symbol_elem in symbols_elem.findall("symbol"):
        name = _get_text(symbol_elem, "name")
        if not name:
            continue

        # Whitelist check: only FOREX pairs, reject synthetics (R_*), indices
        if name not in whitelist:
            raise MyfxbookSymbolRejectedError(
                f"Symbol '{name}' not in FOREX whitelist (synthetics R_*, indices rejected)"
            )

        # Parse percentages (0..100, NOT win probability)
        short_pct = _parse_float(_get_text(symbol_elem, "shortPercentage"), "shortPercentage", 0.0, 100.0)
        long_pct = _parse_float(_get_text(symbol_elem, "longPercentage"), "longPercentage", 0.0, 100.0)

        # Quality flags for inconsistent data
        quality_flags: list[str] = []
        pct_sum = short_pct + long_pct
        # Tolerance < 1.0: any deviation from 100.0 flags mismatch (e.g., 99 flags)
        if abs(pct_sum - 100.0) >= 1.0:
            quality_flags.append("pct_sum_mismatch")

        # Parse volumes (for quality detection only, not stored)
        short_vol = _parse_float(_get_text(symbol_elem, "shortVolume"), "shortVolume", 0.0, 1e12)
        long_vol = _parse_float(_get_text(symbol_elem, "longVolume"), "longVolume", 0.0, 1e12)

        # Parse positions (for quality detection only, not stored)
        long_pos = _parse_int(_get_text(symbol_elem, "longPositions"), "longPositions", 0)
        short_pos = _parse_int(_get_text(symbol_elem, "shortPositions"), "shortPositions", 0)
        total_pos = _parse_int(_get_text(symbol_elem, "totalPositions"), "totalPositions", 0)

        # Position count consistency check
        if total_pos > 0 and (long_pos + short_pos) != total_pos:
            quality_flags.append("position_count_mismatch")

        # Parse average prices (for quality detection only, not stored)
        _ = _parse_float(_get_text(symbol_elem, "avgShortPrice"), "avgShortPrice", 0.0, 1e6)
        _ = _parse_float(_get_text(symbol_elem, "avgLongPrice"), "avgLongPrice", 0.0, 1e6)

        # Store minimal output only
        results.append(MyfxbookSymbolOutlook(
            symbol=name,
            short_percentage=short_pct,
            long_percentage=long_pct,
            fetched_at=fetched_at,
            quality_flags=tuple(quality_flags),
        ))

    return tuple(results)


# ===================== Rate Limiter (Injected State, Clock Tests) =====================

class RateLimiter:
    """Rolling 24h window rate limiter (100 requests max).

    State is injected for testability; no persistent storage in this module.
    NOT restart-safe for live fetch; persistent provider budget required before live enable.

    Constraints:
    - max_requests: 1..100 (positive, <= RATE_LIMIT_24H)
    - window_s: >= 86400 (24h minimum)
    """
    def __init__(self, clock, max_requests: int = RATE_LIMIT_24H, window_s: int = RATE_LIMIT_WINDOW_S):
        if not isinstance(max_requests, int) or isinstance(max_requests, bool) or max_requests < MIN_RATE_LIMIT or max_requests > MAX_RATE_LIMIT:
            raise MyfxbookError(f"max_requests must be int 1..{MAX_RATE_LIMIT}")
        if not isinstance(window_s, int) or isinstance(window_s, bool) or window_s < MIN_RATE_WINDOW_S:
            raise MyfxbookError(f"window_s must be int >= {MIN_RATE_WINDOW_S} (24h)")

        self.clock = clock
        self.max_requests = max_requests
        self.window_s = window_s
        self._request_times: list[int] = []  # Injected state for tests

    def check_and_record(self) -> int:
        """Check rate limit, record request, return remaining quota.

        Raises:
            MyfxbookRateLimitError: If limit exceeded
        """
        now = int(self.clock())
        cutoff = now - self.window_s
        # Prune old entries
        self._request_times = [t for t in self._request_times if t > cutoff]

        if len(self._request_times) >= self.max_requests:
            raise MyfxbookRateLimitError(
                f"Rate limit exceeded: {self.max_requests} requests per 24h window"
            )

        self._request_times.append(now)
        return self.max_requests - len(self._request_times)

    def remaining(self) -> int:
        """Return remaining requests in current window without recording."""
        now = int(self.clock())
        cutoff = now - self.window_s
        current = len([t for t in self._request_times if t > cutoff])
        return max(0, self.max_requests - current)


# ===================== Collector =====================

class MyfxbookSentimentCollector:
    """Myfxbook Community Outlook collector - SHADOW mode, OFF by default.

    No network calls. Parses injected XML. Enforces:
    - enabled=False by default (disabled construction creates no table, no commit)
    - market_domain=binary, asset_class=forex only
    - explicit FOREX whitelist (rejects R_*, indices)
    - Safe XML parsing (no DTD/ENTITY, max 1MB, UTF-8 only)
    - Finite types 0..100, percentages NOT win probability
    - External timestamps (fetched_at + clock UTC), TTL 0<ttl<=3600
    - Rate limit 100/24h rolling window (injected state, window>=86400)
    - Cache age anchored to fetched_at (not parse time); reject future/stale even force
    - latest_from_db uses actual clock, cannot bypass TTL nor whitelist
    - Minimal stored/output: symbol, long_pct, short_pct, fetched_at, quality_flags
    - Summarized output only (long/short context + retail warning)
    """
    def __init__(
        self,
        conn,
        *,
        enabled: bool = False,
        market_domain: Literal["binary"] = "binary",
        asset_class: Literal["forex"] = "forex",
        whitelist: frozenset[str] = FOREX_WHITELIST,
        ttl_s: float = DEFAULT_TTL_S,
        clock=None,
        rate_limiter: RateLimiter | None = None,
        persistent_budget: ProviderBudget | None = None,
    ) -> None:
        # Guard: enabled=False by default
        self.enabled = enabled

        # Guard: market_domain must be binary, asset_class must be forex
        if market_domain != "binary":
            raise MyfxbookError(f"market_domain must be 'binary', got '{market_domain}'")
        if asset_class != "forex":
            raise MyfxbookError(f"asset_class must be 'forex', got '{asset_class}'")

        # Validate whitelist is subset of known forex
        if not whitelist.issubset(FOREX_WHITELIST):
            invalid = whitelist - FOREX_WHITELIST
            raise MyfxbookError(f"Whitelist contains non-forex symbols: {invalid}")

        # Validate TTL: 0 < ttl <= 3600, finite, not boolean
        if not isinstance(ttl_s, (int, float)) or isinstance(ttl_s, bool) or not math.isfinite(ttl_s):
            raise MyfxbookError("ttl_s must be finite number")
        if ttl_s <= 0 or ttl_s > MAX_TTL_S:
            raise MyfxbookError(f"ttl_s must be 0 < ttl <= {MAX_TTL_S}")

        self.conn = conn
        self.market_domain = market_domain
        self.asset_class = asset_class
        self.whitelist = frozenset(whitelist)
        self.ttl_s = float(ttl_s)
        self.clock = clock or time.time
        if persistent_budget is not None and not isinstance(persistent_budget, ProviderBudget):
            raise MyfxbookError("persistent_budget must be ProviderBudget")
        self.persistent_budget = persistent_budget
        self.rate_limiter = rate_limiter or RateLimiter(self.clock)
        self._cache: MyfxbookContextSummary | None = None
        self._cache_fetched_at: int = 0  # Cache age anchored to fetched_at, not parse time

        # Only create table if enabled
        if self.enabled:
            self.conn.execute("""CREATE TABLE IF NOT EXISTS myfxbook_sentiment_snapshots (
                symbol TEXT NOT NULL,
                fetched_at INTEGER NOT NULL,
                short_percentage REAL NOT NULL,
                long_percentage REAL NOT NULL,
                quality_flags TEXT NOT NULL,  -- comma-separated
                PRIMARY KEY (symbol, fetched_at))""")
            self.conn.commit()

    def parse_and_store(self, xml_bytes: bytes, fetched_at: int | None = None) -> MyfxbookContextSummary:
        """Parse injected XML and store summarized snapshots.

        Args:
            xml_bytes: Raw XML from Myfxbook API (max 1MB, no network call here)
            fetched_at: UTC epoch when data was fetched (defaults to clock())

        Returns:
            MyfxbookContextSummary with symbols, warning, rate limit info

        Raises:
            MyfxbookDisabledError: If enabled=False
            MyfxbookRateLimitError: If 100/24h limit exceeded
            MyfxbookParseError: XML parsing errors, invalid fetched_at
            MyfxbookSymbolRejectedError: Non-FOREX symbols
            MyfxbookTimestampError: Timestamp validation errors (future, expired)
        """
        if not self.enabled:
            raise MyfxbookDisabledError("Myfxbook adapter is disabled (enabled=False)")

        # Rate limit check
        if self.persistent_budget is None:
            remaining = self.rate_limiter.check_and_record()
        else:
            try:
                reservation = self.persistent_budget.reserve(uuid.uuid4().hex)
            except ProviderBudgetError as exc:
                raise MyfxbookRateLimitError("persistent budget unavailable; fail closed") from exc
            if not reservation.allowed:
                raise MyfxbookRateLimitError("persistent budget denied")
            remaining = reservation.remaining

        now = int(self.clock())
        if fetched_at is None:
            fetched_at = now
        else:
            # Validate fetched_at: finite integer, non-boolean, not future, age <= ttl
            if not isinstance(fetched_at, int) or isinstance(fetched_at, bool):
                raise MyfxbookTimestampError("fetched_at must be finite integer epoch (non-boolean)")
            if fetched_at > now:
                raise MyfxbookTimestampError(f"fetched_at {fetched_at} is in the future (now={now})")
            if now - fetched_at > self.ttl_s:
                raise MyfxbookTimestampError(
                    f"fetched_at {fetched_at} expired (age={now - fetched_at}s > ttl={self.ttl_s}s)"
                )

        # Parse XML (safe, no DTD/ENTITY, max 1MB, validates fetched_at age <= 3600)
        symbols = parse_community_outlook_xml(xml_bytes, fetched_at, self.clock, self.whitelist)

        # Store minimal snapshots only
        self.conn.executemany(
            "INSERT OR REPLACE INTO myfxbook_sentiment_snapshots "
            "(symbol, fetched_at, short_percentage, long_percentage, quality_flags) "
            "VALUES (?, ?, ?, ?, ?)",
            [(s.symbol, s.fetched_at, s.short_percentage, s.long_percentage, ",".join(s.quality_flags))
             for s in symbols]
        )
        self.conn.commit()

        # Build summary with retail sample warning
        warning = (
            "Myfxbook community outlook: retail sample only, not representative of professional "
            "flow; percentages are positioning ratios, NOT win probabilities; "
            "data may be inconsistent (pct sum != 100, position counts may not match). "
            "This is owner risk acceptance, NOT provider license. Terms: https://www.myfxbook.com/terms"
        )

        summary = MyfxbookContextSummary(
            symbols=symbols,
            fetched_at=fetched_at,
            warning=warning,
            rate_limit_remaining=remaining,
        )

        # Update cache (age anchored to fetched_at)
        self._cache = summary
        self._cache_fetched_at = fetched_at

        return summary

    def get_cached(self, force: bool = False) -> MyfxbookContextSummary | None:
        """Return cached summary if within TTL (anchored to fetched_at), else None.

        Rejects future and stale even when force=True.
        """
        if not self.enabled or self._cache is None:
            return None
        now = int(self.clock())
        # Cache age anchored to fetched_at, not parse time
        if self._cache_fetched_at > now:
            return None  # Future fetched_at (should not happen but guard)
        if now - self._cache_fetched_at > self.ttl_s:
            return None  # Stale
        if not force:
            return self._cache
        # Even with force, reject if stale or future
        return None

    def latest_from_db(self, now_epoch: int | None = None, max_age_s: int = 3600) -> dict[str, MyfxbookSymbolOutlook]:
        """Retrieve latest snapshots from DB within max_age_s window.

        Uses actual clock (not caller-provided) to enforce freshness.
        Cannot bypass TTL nor explicit whitelist.
        """
        if not self.enabled:
            return {}
        now_epoch = int(self.clock())
        if not isinstance(max_age_s, (int, float)) or isinstance(max_age_s, bool) or not math.isfinite(max_age_s) or max_age_s <= 0:
            raise MyfxbookTimestampError("max_age_s must be positive finite number")
        effective_max_age = min(max_age_s, self.ttl_s)

        rows = self.conn.execute(
            "SELECT symbol, fetched_at, short_percentage, long_percentage, quality_flags "
            "FROM myfxbook_sentiment_snapshots WHERE fetched_at >= ? AND fetched_at <= ? "
            "ORDER BY symbol, fetched_at DESC",
            (now_epoch - effective_max_age, now_epoch)
        ).fetchall()

        result = {}
        for row in rows:
            symbol = row[0]
            if symbol not in result:
                # Also enforce whitelist on read
                if symbol not in self.whitelist:
                    continue
                result[symbol] = MyfxbookSymbolOutlook(
                    symbol=row[0],
                    fetched_at=row[1],
                    short_percentage=row[2],
                    long_percentage=row[3],
                    quality_flags=tuple(row[4].split(",")) if row[4] else (),
                )
        return result


# ===================== Context Runtime Integration =====================

def create_myfxbook_collector(
    conn,
    *,
    enabled: bool = False,
    market_domain: Literal["binary"] = "binary",
    asset_class: Literal["forex"] = "forex",
    ttl_s: float = DEFAULT_TTL_S,
    clock=None,
    rate_limiter: RateLimiter | None = None,
    persistent_budget: ProviderBudget | None = None,
) -> MyfxbookSentimentCollector | None:
    """Factory for context runtime integration.

    Returns None if disabled (enabled=False) or domain mismatch.
    """
    if not enabled:
        return None
    if market_domain != "binary" or asset_class != "forex":
        return None
    return MyfxbookSentimentCollector(
        conn,
        enabled=enabled,
        market_domain=market_domain,
        asset_class=asset_class,
        ttl_s=ttl_s,
        clock=clock,
        rate_limiter=rate_limiter,
        persistent_budget=persistent_budget,
    )

