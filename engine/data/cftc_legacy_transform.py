"""CFTC Legacy Futures Only transformer — OFFLINE ONLY.

Transforms the official CFTC Legacy Futures Only comma-delimited CSV
(https://www.cftc.gov/dea/newcot/deafut.txt) with NO HEADER, 129 fields per
record, into the INTERNAL normalized COT contract used by T84 parser.

HARD RULES (never break):
- OFFLINE ONLY: no network, no login, no source fetch, no real data, no trading.
- Requires INJECTED publication_manifest mapping as_of_date -> (published_at, source_url).
  No Friday guess, no file mtime, no fetch time. Missing manifest = explicit error.
- Restrict to Legacy Futures Only report family explicitly. TFF has DIFFERENT
  categories — do NOT repurpose as noncommercial. Reject TFF / miswidth.
- Preserve market_code leading zeros (field 4).
- Validate YYMMDD (field 2) agrees with YYYY-MM-DD (field 3).
- Validate exactly 129 fields per record. CSV parser handles quoted commas.
- Positions mapping (1-based official fields):
    9  NoncommercialLongAll      -> noncomm_long
   10  NoncommercialShortAll     -> noncomm_short
   11  NoncommercialSpreadingAll -> noncomm_spread
   12  CommercialLongAll         -> comm_long
   13  CommercialShortAll        -> comm_short
   14  TotalReportableLongAll    -> total_long  (label total_reportable, NOT total_all)
   15  TotalReportableShortAll   -> total_short (label total_reportable, NOT total_all)
- Exact mapping (spot pair from code) remains CALLER responsibility.
- Output must parse with T84 parse_cftc_cot_csv (roundtrip test).
- All fixtures synthetic, labeled as such.
"""
from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from io import StringIO
from typing import Any


# ──────────────────────────────────────────────────────────────────────
# Constants — Official CFTC Legacy Futures Only schema (1-based fields)
# ──────────────────────────────────────────────────────────────────────

LEGACY_EXPECTED_FIELDS = 129
REPORT_FAMILY = "Legacy Futures Only"

# 1-based field indices -> 0-based for Python
FIELD_MARKET_EXCHANGE = 0        # 1: market/exchange name
FIELD_ASOF_YYMMDD = 1            # 2: as of date YYMMDD
FIELD_ASOF_YYYY_MM_DD = 2        # 3: as of date YYYY-MM-DD
FIELD_CONTRACT_MARKET_CODE = 3   # 4: contract market code (LEADING ZEROS)
FIELD_EXCHANGE_INITIALS = 4      # 5: exchange initials
FIELD_REGION = 5                 # 6: region
FIELD_COMMODITY_CODE = 6         # 7: commodity code
FIELD_OPEN_INTEREST_ALL = 7      # 8: Open Interest All
FIELD_NONCOMM_LONG_ALL = 8       # 9: Noncommercial Long All
FIELD_NONCOMM_SHORT_ALL = 9      # 10: Noncommercial Short All
FIELD_NONCOMM_SPREAD_ALL = 10    # 11: Noncommercial Spreading All
FIELD_COMM_LONG_ALL = 11         # 12: Commercial Long All
FIELD_COMM_SHORT_ALL = 12        # 13: Commercial Short All
FIELD_TOTAL_REPORTABLE_LONG_ALL = 13  # 14: Total Reportable Long All
FIELD_TOTAL_REPORTABLE_SHORT_ALL = 14 # 15: Total Reportable Short All
# Fields 16-125: other data (not used in normalized contract)
FIELD_CONTRACT_UNITS = 125       # 126: contract units
FIELD_CODE_QUOTED = 126          # 127: code quoted (duplicate)
FIELD_EXCHANGE_QUOTED = 127      # 128: exchange quoted
FIELD_COMMODITY_QUOTED = 128     # 129: commodity quoted


# ──────────────────────────────────────────────────────────────────────
# Exceptions
# ──────────────────────────────────────────────────────────────────────

class CFTCLegacyTransformError(ValueError):
    """Raised when legacy CSV cannot be transformed to normalized contract."""
    pass


class PublicationManifestError(CFTCLegacyTransformError):
    """Raised when publication manifest is missing, invalid, or ambiguous."""
    pass


class ReportFamilyError(CFTCLegacyTransformError):
    """Raised when report family is not Legacy Futures Only or width mismatch."""
    pass


# ──────────────────────────────────────────────────────────────────────
# Data Structures
# ──────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class LegacyRecord:
    """Parsed legacy record before manifest injection."""
    market_exchange: str
    asof_yymmdd: str
    asof_yyyy_mm_dd: str
    market_code: str           # preserved leading zeros
    exchange_initials: str
    region: str
    commodity_code: str
    open_interest_all: int | None
    noncomm_long: int | None
    noncomm_short: int | None
    noncomm_spread: int | None
    comm_long: int | None
    comm_short: int | None
    total_reportable_long: int | None
    total_reportable_short: int | None
    # Fields 16-125 not used
    contract_units: str | None
    code_quoted: str | None
    exchange_quoted: str | None
    commodity_quoted: str | None
    raw_row: str               # canonical parsed-row CSV for provenance/sha256


@dataclass(frozen=True)
class TransformResult:
    """Result of transformation: normalized CSV string + metadata."""
    normalized_csv: str                    # Ready for T84 parse_cftc_cot_csv
    records_transformed: int
    record_provenance: list[dict[str, Any]]  # sha256, schema, report_family per record


# ──────────────────────────────────────────────────────────────────────
# Publication Manifest
# ──────────────────────────────────────────────────────────────────────

# Manifest type: as_of_date (YYYY-MM-DD) -> (published_at_iso, source_url)
# published_at_iso MUST be timezone-aware UTC ISO string (e.g., "2026-08-21T15:30:00+00:00")
# source_url MUST be valid HTTP/HTTPS URL
PublicationManifest = dict[str, tuple[str, str]]


def validate_publication_manifest(manifest: PublicationManifest) -> None:
    """Validate publication manifest structure and values.

    Args:
        manifest: Dict mapping as_of_date (YYYY-MM-DD) -> (published_at_iso, source_url)

    Raises:
        PublicationManifestError: If manifest is empty, has invalid dates,
            naive timestamps, invalid URLs, or future published_at relative to
            a reasonable evaluation window (caller provides context if needed).
    """
    if not isinstance(manifest, dict) or not manifest:
        raise PublicationManifestError("publication_manifest is empty — cannot transform without verified publication metadata")

    for asof_date, entry in manifest.items():
        if not isinstance(asof_date, str) or not isinstance(entry, tuple) or len(entry) != 2:
            raise PublicationManifestError("invalid manifest entry; one publication per as-of date required")
        published_at_iso, source_url = entry
        # Validate as_of_date format
        try:
            asof_dt = datetime.strptime(asof_date, "%Y-%m-%d")
            if asof_dt.strftime("%Y-%m-%d") != asof_date:
                raise ValueError("noncanonical date")
        except ValueError:
            raise PublicationManifestError(f"invalid as_of_date format in manifest: {asof_date} (expected YYYY-MM-DD)")

        # Validate published_at is aware UTC ISO
        if not published_at_iso or not isinstance(published_at_iso, str):
            raise PublicationManifestError(f"missing published_at for as_of_date {asof_date}")
        if published_at_iso.endswith("Z"):
            test_iso = published_at_iso[:-1] + "+00:00"
        else:
            test_iso = published_at_iso
        try:
            dt = datetime.fromisoformat(test_iso)
        except ValueError:
            raise PublicationManifestError(f"invalid published_at ISO format for {asof_date}: {published_at_iso}")
        if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
            raise PublicationManifestError(f"published_at must be timezone-aware UTC for {asof_date}: {published_at_iso}")
        # Ensure UTC
        if dt.utcoffset().total_seconds() != 0:
            raise PublicationManifestError(f"published_at must be UTC (offset 0) for {asof_date}: {published_at_iso}")

        if asof_dt.replace(tzinfo=timezone.utc) > dt:
            raise PublicationManifestError("as_of_date after published_at")
        # Validate source_url
        if not source_url or not isinstance(source_url, str):
            raise PublicationManifestError(f"missing source_url for as_of_date {asof_date}")
        from urllib.parse import urlparse
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise PublicationManifestError(f"invalid source_url for {asof_date}: {source_url}")


# ──────────────────────────────────────────────────────────────────────
# Core Parsing
# ──────────────────────────────────────────────────────────────────────

def _parse_int_field(value: str | None, field_name: str, row_num: int) -> int | None:
    """Parse integer field, handling commas, blanks, negatives."""
    if value is None or value == "":
        return None
    try:
        # Remove commas (thousands separators)
        if not re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value.strip()):
            raise ValueError("invalid integer")
        cleaned = value.replace(",", "")
        parsed = int(cleaned)
        if parsed < 0:
            raise CFTCLegacyTransformError(f"Row {row_num}: {field_name} cannot be negative: {parsed}")
        return parsed
    except ValueError as e:
        if "cannot be negative" in str(e):
            raise
        raise CFTCLegacyTransformError(f"Row {row_num}: invalid int for {field_name}: {value}") from e


def _parse_legacy_row(row: list[str], row_num: int) -> LegacyRecord:
    """Parse a single 129-field legacy CSV row into LegacyRecord.

    Args:
        row: List of 129 strings from csv.reader (handles quoted commas).
        row_num: 1-based row number for error messages.

    Returns:
        LegacyRecord with parsed fields.

    Raises:
        CFTCLegacyTransformError: If field count != 129, date mismatch,
            invalid integers, or other parsing errors.
    """
    if len(row) != LEGACY_EXPECTED_FIELDS:
        raise ReportFamilyError(
            f"Row {row_num}: expected {LEGACY_EXPECTED_FIELDS} fields (Legacy Futures Only), "
            f"got {len(row)}. This may be TFF or Combined report — reject."
        )

    # Extract fields (0-based indices)
    market_exchange = row[FIELD_MARKET_EXCHANGE].strip()
    asof_yymmdd = row[FIELD_ASOF_YYMMDD].strip()
    asof_yyyy_mm_dd = row[FIELD_ASOF_YYYY_MM_DD].strip()
    market_code = row[FIELD_CONTRACT_MARKET_CODE].strip()  # PRESERVE leading zeros
    exchange_initials = row[FIELD_EXCHANGE_INITIALS].strip()
    region = row[FIELD_REGION].strip()
    commodity_code = row[FIELD_COMMODITY_CODE].strip()

    # Validate YYMMDD agrees with YYYY-MM-DD
    if asof_yymmdd and asof_yyyy_mm_dd:
        try:
            yyyy_mm_dd_date = datetime.strptime(asof_yyyy_mm_dd, "%Y-%m-%d")
            if yyyy_mm_dd_date.strftime("%Y-%m-%d") != asof_yyyy_mm_dd or yyyy_mm_dd_date.strftime("%y%m%d") != asof_yymmdd:
                raise CFTCLegacyTransformError(
                    f"Row {row_num}: YYMMDD {asof_yymmdd} disagrees with YYYY-MM-DD {asof_yyyy_mm_dd}")
            # Use YYYY-MM-DD as canonical
            canonical_asof = asof_yyyy_mm_dd
        except ValueError as e:
            if "disagrees" in str(e):
                raise
            raise CFTCLegacyTransformError(f"Row {row_num}: invalid date format: {e}") from e
    else:
        raise CFTCLegacyTransformError(f"Row {row_num}: missing as-of date fields")

    # Parse position fields (required to be non-negative ints if present)
    open_interest_all = _parse_int_field(row[FIELD_OPEN_INTEREST_ALL], "OpenInterestAll", row_num)
    noncomm_long = _parse_int_field(row[FIELD_NONCOMM_LONG_ALL], "NoncommercialLongAll", row_num)
    noncomm_short = _parse_int_field(row[FIELD_NONCOMM_SHORT_ALL], "NoncommercialShortAll", row_num)
    noncomm_spread = _parse_int_field(row[FIELD_NONCOMM_SPREAD_ALL], "NoncommercialSpreadingAll", row_num)
    comm_long = _parse_int_field(row[FIELD_COMM_LONG_ALL], "CommercialLongAll", row_num)
    comm_short = _parse_int_field(row[FIELD_COMM_SHORT_ALL], "CommercialShortAll", row_num)
    total_reportable_long = _parse_int_field(row[FIELD_TOTAL_REPORTABLE_LONG_ALL], "TotalReportableLongAll", row_num)
    total_reportable_short = _parse_int_field(row[FIELD_TOTAL_REPORTABLE_SHORT_ALL], "TotalReportableShortAll", row_num)

    # Remaining fields (not used in normalized contract, kept for provenance)
    contract_units = row[FIELD_CONTRACT_UNITS].strip() or None
    code_quoted = row[FIELD_CODE_QUOTED].strip() or None
    exchange_quoted = row[FIELD_EXCHANGE_QUOTED].strip() or None
    commodity_quoted = row[FIELD_COMMODITY_QUOTED].strip() or None

    if noncomm_long is None or noncomm_short is None:
        raise CFTCLegacyTransformError("required noncommercial positions missing")
    if not market_exchange or len(market_code) != 6 or not market_code.isascii() or not market_code.isdigit():
        raise CFTCLegacyTransformError("market name and six-digit code required")
    # Canonical parsed-row CSV, not original raw bytes.
    canonical = StringIO()
    csv.writer(canonical, lineterminator="\n").writerow(row)
    raw_row = canonical.getvalue()

    return LegacyRecord(
        market_exchange=market_exchange,
        asof_yymmdd=asof_yymmdd,
        asof_yyyy_mm_dd=canonical_asof,
        market_code=market_code,
        exchange_initials=exchange_initials,
        region=region,
        commodity_code=commodity_code,
        open_interest_all=open_interest_all,
        noncomm_long=noncomm_long,
        noncomm_short=noncomm_short,
        noncomm_spread=noncomm_spread,
        comm_long=comm_long,
        comm_short=comm_short,
        total_reportable_long=total_reportable_long,
        total_reportable_short=total_reportable_short,
        contract_units=contract_units,
        code_quoted=code_quoted,
        exchange_quoted=exchange_quoted,
        commodity_quoted=commodity_quoted,
        raw_row=raw_row,
    )


def _compute_row_sha256(raw_row: str) -> str:
    """Compute SHA256 of canonical parsed-row CSV for provenance."""
    return hashlib.sha256(raw_row.encode("utf-8")).hexdigest()


# ──────────────────────────────────────────────────────────────────────
# Public Transform Function
# ──────────────────────────────────────────────────────────────────────

def transform_legacy_to_normalized(
    legacy_csv: str,
    publication_manifest: PublicationManifest,
    *,
    report_family: str,
) -> TransformResult:
    """Transform CFTC Legacy Futures Only CSV to T84 normalized contract.

    This is a PURE TRANSFORMER — no network, no fetch, no secrets.
    Caller MUST provide verified publication_manifest mapping each as_of_date
    to its official publication timestamp (aware UTC) and source URL.

    Args:
        legacy_csv: Raw CSV content from https://www.cftc.gov/dea/newcot/deafut.txt
                    (NO HEADER, 129 fields per record, comma-delimited, quoted commas supported).
        publication_manifest: Dict mapping as_of_date (YYYY-MM-DD) ->
            (published_at_iso_utc, source_url). Injected by caller from verified source.
        report_family: Must be explicitly "Legacy Futures Only". Any other value
            or width mismatch raises ReportFamilyError.

    Returns:
        TransformResult with:
            - normalized_csv: CSV string with T84 contract columns, ready for parse_cftc_cot_csv
            - records_transformed: Count of successfully transformed records
            - record_provenance: List of dicts with sha256, schema, report_family per record

    Raises:
        PublicationManifestError: If manifest missing, invalid, or as_of_date not found.
        ReportFamilyError: If field count != 129 (indicates TFF/Combined/other).
        CFTCLegacyTransformError: For date mismatch, invalid integers, blanks, duplicates, etc.
    """
    if not isinstance(legacy_csv, str) or len(legacy_csv.encode("utf-8")) > 16 * 1024 * 1024:
        raise CFTCLegacyTransformError("input must be text <= 16 MiB")
    # Validate manifest first
    validate_publication_manifest(publication_manifest)

    if report_family != REPORT_FAMILY:
        raise ReportFamilyError(
            f"report_family must be '{REPORT_FAMILY}', got '{report_family}'. "
            "TFF and Combined reports have different categories — do not repurpose."
        )

    # Parse CSV with csv.reader (handles quoted commas, no header)
    try:
        reader = csv.reader(StringIO(legacy_csv), strict=True)
        rows = []
        for row in reader:
            rows.append(row)
            if len(rows) > 10000:
                raise CFTCLegacyTransformError("row limit exceeded")
    except csv.Error as exc:
        raise CFTCLegacyTransformError("invalid CSV") from exc

    if not rows:
        # Empty input -> empty normalized CSV with header only
        header = (
            "published_at,as_of_date,market_code,market_name,"
            "noncomm_long,noncomm_short,noncomm_spread,comm_long,comm_short,"
            "total_long,total_short,publication_source_url\n"
        )
        return TransformResult(
            normalized_csv=header,
            records_transformed=0,
            record_provenance=[],
        )

    # Track seen (market_code, as_of_date) for duplicate detection
    seen_keys: set[tuple[str, str]] = set()

    normalized_rows: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []

    for row_num, row in enumerate(rows, start=1):
        # Skip completely empty rows
        if not any(field.strip() for field in row):
            continue

        legacy = _parse_legacy_row(row, row_num)

        # Duplicate check: same market_code + as_of_date
        dup_key = (legacy.market_code, legacy.asof_yyyy_mm_dd)
        if dup_key in seen_keys:
            raise CFTCLegacyTransformError(
                f"Row {row_num}: duplicate market_code {legacy.market_code} "
                f"for as_of_date {legacy.asof_yyyy_mm_dd}"
            )
        seen_keys.add(dup_key)

        # Look up publication metadata from manifest (MANDATORY)
        manifest_entry = publication_manifest.get(legacy.asof_yyyy_mm_dd)
        if manifest_entry is None:
            raise PublicationManifestError(
                f"Row {row_num}: no publication manifest entry for as_of_date "
                f"{legacy.asof_yyyy_mm_dd} (market_code {legacy.market_code}). "
                "Manifest must be injected by caller — never invented."
            )
        published_at_iso, source_url = manifest_entry

        # Build normalized row matching T84 COTRecord columns
        norm_row = {
            "published_at": published_at_iso,
            "as_of_date": legacy.asof_yyyy_mm_dd,
            "market_code": legacy.market_code,           # leading zeros preserved
            "market_name": legacy.market_exchange,       # field 1: market/exchange name
            "noncomm_long": legacy.noncomm_long,
            "noncomm_short": legacy.noncomm_short,
            "noncomm_spread": legacy.noncomm_spread,
            "comm_long": legacy.comm_long,
            "comm_short": legacy.comm_short,
            "total_long": legacy.total_reportable_long,     # labeled total_reportable, NOT total_all
            "total_short": legacy.total_reportable_short,   # labeled total_reportable, NOT total_all
            "publication_source_url": source_url,
        }
        normalized_rows.append(norm_row)

        # Provenance
        provenance.append({
            "sha256": _compute_row_sha256(legacy.raw_row),
            "hash_basis": "canonical parsed-row CSV, UTF-8, LF",
            "schema": "cftc.legacy.v1",
            "report_family": REPORT_FAMILY,
            "market_code": legacy.market_code,
            "as_of_date": legacy.asof_yyyy_mm_dd,
        })

    # Write normalized CSV
    output = StringIO()
    fieldnames = [
        "published_at", "as_of_date", "market_code", "market_name",
        "noncomm_long", "noncomm_short", "noncomm_spread",
        "comm_long", "comm_short", "total_long", "total_short",
        "publication_source_url",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in normalized_rows:
        # Convert None to empty string for CSV
        writer.writerow({k: ("" if v is None else v) for k, v in row.items()})

    return TransformResult(
        normalized_csv=output.getvalue(),
        records_transformed=len(normalized_rows),
        record_provenance=provenance,
    )


# ──────────────────────────────────────────────────────────────────────
# Convenience: Roundtrip validation (for tests)
# ──────────────────────────────────────────────────────────────────────

def roundtrip_validate(legacy_csv: str, publication_manifest: PublicationManifest) -> list:
    """Transform legacy -> normalized -> parse with T84 parser.

    This is a TEST HELPER only. Uses the actual T84 parser to verify
    the normalized output is valid.

    Args:
        legacy_csv: Raw legacy CSV.
        publication_manifest: Manifest for transformation.

    Returns:
        List of COTRecord objects from T84 parser.

    Raises:
        Any exception from transform or T84 parser indicates roundtrip failure.
    """
    from engine.data.forex_sentiment import parse_cftc_cot_csv

    result = transform_legacy_to_normalized(legacy_csv, publication_manifest, report_family=REPORT_FAMILY)
    return parse_cftc_cot_csv(result.normalized_csv)

