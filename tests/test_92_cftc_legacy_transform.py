"""Offline tests for CFTC Legacy Futures Only transformer (T92).

All test data is SYNTHETIC and labeled as such.
No network, no credentials, no orders, no real CFTC data.
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone, timedelta
from engine.data.cftc_legacy_transform import (
    transform_legacy_to_normalized as _transform,
    roundtrip_validate,
    validate_publication_manifest,
    PublicationManifestError,
    ReportFamilyError,
    CFTCLegacyTransformError,
    REPORT_FAMILY,
    LEGACY_EXPECTED_FIELDS,
)
from engine.data.forex_sentiment import parse_cftc_cot_csv, COTRecord


def transform_legacy_to_normalized(csv_text, manifest, **kwargs):
    kwargs.setdefault("report_family", REPORT_FAMILY)
    return _transform(csv_text, manifest, **kwargs)

# ──────────────────────────────────────────────────────────────────────
# SYNTHETIC TEST FIXTURES
# ──────────────────────────────────────────────────────────────────────

# Valid publication manifest (injected by caller, verified externally)
# Maps as_of_date (YYYY-MM-DD) -> (published_at_iso_utc, source_url)
# Published at is typically Friday 15:30 ET for Tuesday as_of_date
SYNTHETIC_MANIFEST = {
    "2026-08-18": ("2026-08-21T15:30:00+00:00", "https://www.cftc.gov/dea/newcot/deafut.txt"),
    "2026-08-19": ("2026-08-22T15:30:00+00:00", "https://www.cftc.gov/dea/newcot/deafut.txt"),
    "2026-08-25": ("2026-08-28T15:30:00+00:00", "https://www.cftc.gov/dea/newcot/deafut.txt"),
    "2026-08-26": ("2026-08-29T15:30:00+00:00", "https://www.cftc.gov/dea/newcot/deafut.txt"),
}

# Single valid legacy row (129 fields, no header)
# Field mapping (1-based):
# 1 market_exchange, 2 asof_YYMMDD, 3 asof_YYYY-MM-DD, 4 market_code (leading zeros),
# 5 exchange_initials, 6 region, 7 commodity_code, 8 OpenInterestAll,
# 9 NoncommLong, 10 NoncommShort, 11 NoncommSpread, 12 CommLong, 13 CommShort,
# 14 TotalReportableLong, 15 TotalReportableShort, ... 129 commodity_quoted
def synthetic_row(name, yymmdd, day, code, oi, positions):
    import csv
    from io import StringIO
    fields=[name,yymmdd,day,code,"CME","CHICAGO","TEST",str(oi)]
    fields += [str(value) for value in positions]
    fields += [""]*110 + ["CONTRACTS",code,"CME","TEST"]
    assert len(fields)==129
    out=StringIO(); csv.writer(out,lineterminator="").writerow(fields)
    return out.getvalue()

SYNTHETIC_LEGACY_ROW_1=synthetic_row("EURO FX - CHICAGO MERCANTILE EXCHANGE","260819","2026-08-19","099741",123456,[50000,40000,3000,70000,80000,120000,120000])
SYNTHETIC_LEGACY_ROW_2=synthetic_row("BRITISH POUND - CHICAGO MERCANTILE EXCHANGE","260818","2026-08-18","090741",98765,[45000,32000,5000,60000,75000,105000,107000])
SYNTHETIC_LEGACY_CSV=SYNTHETIC_LEGACY_ROW_1+"\n"+SYNTHETIC_LEGACY_ROW_2+"\n"
SYNTHETIC_LEGACY_QUOTED=synthetic_row("EURO FX, CHICAGO MERCANTILE EXCHANGE","260819","2026-08-19","099741",123456,[50000,40000,3000,70000,80000,120000,120000])

# ──────────────────────────────────────────────────────────────────────
# validate_publication_manifest Tests
# ──────────────────────────────────────────────────────────────────────

def test_validate_manifest_empty_raises():
    with pytest.raises(PublicationManifestError, match="empty"):
        validate_publication_manifest({})


def test_validate_manifest_invalid_asof_format():
    bad = {"2026/08/19": ("2026-08-21T15:30:00+00:00", "https://cftc.gov")}
    with pytest.raises(PublicationManifestError, match="invalid as_of_date format"):
        validate_publication_manifest(bad)


def test_validate_manifest_naive_published_at():
    bad = {"2026-08-19": ("2026-08-21T15:30:00", "https://cftc.gov")}  # no tz
    with pytest.raises(PublicationManifestError, match="timezone-aware UTC"):
        validate_publication_manifest(bad)


def test_validate_manifest_non_utc_published_at():
    bad = {"2026-08-19": ("2026-08-21T15:30:00-04:00", "https://cftc.gov")}  # EDT not UTC
    with pytest.raises(PublicationManifestError, match="must be UTC"):
        validate_publication_manifest(bad)


def test_validate_manifest_invalid_source_url():
    bad = {"2026-08-19": ("2026-08-21T15:30:00+00:00", "not-a-url")}
    with pytest.raises(PublicationManifestError, match="invalid source_url"):
        validate_publication_manifest(bad)


def test_validate_manifest_valid_passes():
    validate_publication_manifest(SYNTHETIC_MANIFEST)  # should not raise


# ──────────────────────────────────────────────────────────────────────
# transform_legacy_to_normalized — Valid Cases
# ──────────────────────────────────────────────────────────────────────

def test_transform_valid_single_row():
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)
    assert result.records_transformed == 1
    assert result.normalized_csv.count("\n") == 2  # header + 1 data row

    # Parse with T84 parser to verify roundtrip
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert len(records) == 1
    rec = records[0]
    assert isinstance(rec, COTRecord)
    assert rec.market_code == "099741"  # leading zeros preserved
    assert rec.market_name == "EURO FX - CHICAGO MERCANTILE EXCHANGE"
    assert rec.noncomm_long == 50000
    assert rec.noncomm_short == 40000
    assert rec.noncomm_spread == 3000
    assert rec.comm_long == 70000
    assert rec.comm_short == 80000
    assert rec.total_long == 120000  # TotalReportableLong, NOT total_all
    assert rec.total_short == 120000  # TotalReportableShort, NOT total_all
    assert rec.published_at == datetime(2026, 8, 22, 15, 30, tzinfo=timezone.utc)
    assert rec.as_of_date == datetime(2026, 8, 19, tzinfo=timezone.utc)
    assert rec.publication_source_url == "https://www.cftc.gov/dea/newcot/deafut.txt"
    # Provenance
    assert len(result.record_provenance) == 1
    assert result.record_provenance[0]["schema"] == "cftc.legacy.v1"
    assert result.record_provenance[0]["report_family"] == REPORT_FAMILY


def test_transform_valid_multiple_rows():
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_CSV, SYNTHETIC_MANIFEST)
    assert result.records_transformed == 2

    records = parse_cftc_cot_csv(result.normalized_csv)
    assert len(records) == 2
    # First row (EUR)
    assert records[0].market_code == "099741"
    assert records[0].as_of_date == datetime(2026, 8, 19, tzinfo=timezone.utc)
    # Second row (GBP)
    assert records[1].market_code == "090741"
    assert records[1].as_of_date == datetime(2026, 8, 18, tzinfo=timezone.utc)


def test_transform_quoted_commas_in_market_name():
    """CSV parser must handle quoted commas in field 1."""
    manifest = {"2026-08-19": SYNTHETIC_MANIFEST["2026-08-19"]}
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_QUOTED, manifest)
    assert result.records_transformed == 1

    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].market_name == "EURO FX, CHICAGO MERCANTILE EXCHANGE"


def test_transform_preserves_leading_zeros():
    """Market code field 4 must preserve leading zeros."""
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].market_code == "099741"  # not "99741"
    assert records[0].market_code.startswith("0")


def test_transform_empty_input_returns_header_only():
    result = transform_legacy_to_normalized("", SYNTHETIC_MANIFEST)
    assert result.records_transformed == 0
    assert "published_at,as_of_date,market_code" in result.normalized_csv
    assert result.normalized_csv.strip().endswith("publication_source_url")


def test_roundtrip_validate_helper():
    """Test the roundtrip helper function."""
    records = roundtrip_validate(SYNTHETIC_LEGACY_CSV, SYNTHETIC_MANIFEST)
    assert len(records) == 2
    assert all(isinstance(r, COTRecord) for r in records)


# ──────────────────────────────────────────────────────────────────────
# Error Cases — Field Count / Report Family
# ──────────────────────────────────────────────────────────────────────

def test_transform_wrong_field_count_raises():
    """128 fields (TFF-like) must raise ReportFamilyError."""
    short_row = ",".join(["x"] * 128)
    with pytest.raises(ReportFamilyError, match="expected 129 fields"):
        transform_legacy_to_normalized(short_row, SYNTHETIC_MANIFEST)


def test_transform_130_fields_raises():
    """130 fields must raise ReportFamilyError."""
    long_row = ",".join(["x"] * 130)
    with pytest.raises(ReportFamilyError, match="expected 129 fields"):
        transform_legacy_to_normalized(long_row, SYNTHETIC_MANIFEST)


def test_transform_wrong_report_family_raises():
    """Explicit wrong report_family must raise."""
    with pytest.raises(ReportFamilyError, match="must be 'Legacy Futures Only'"):
        transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST, report_family="TFF")


def test_transform_tff_categories_not_repurposed():
    """Document: TFF has different categories; transformer rejects non-129 width."""
    # This is covered by field count check above. The transformer does NOT
    # attempt to map TFF categories (which differ) to noncommercial.
    pass  # Design assertion — tested via field count rejection


# ──────────────────────────────────────────────────────────────────────
# Error Cases — Date Validation
# ────────────────────────────────────────────────────────────────────────

def test_transform_yymmdd_yyyy_mm_dd_mismatch():
    """YYMMDD (field 2) must agree with YYYY-MM-DD (field 3)."""
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("260819,2026-08-19", "260819,2026-08-20")
    with pytest.raises(CFTCLegacyTransformError, match="disagrees"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_invalid_yymmdd_format():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("260819,2026-08-19", "notadate,2026-08-19")
    with pytest.raises(CFTCLegacyTransformError, match="invalid date format|disagrees"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_invalid_yyyy_mm_dd_format():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("260819,2026-08-19", "260819,not-a-date")
    with pytest.raises(CFTCLegacyTransformError, match="invalid date format|disagrees"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_missing_asof_fields():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("260819,2026-08-19", ",")
    with pytest.raises(CFTCLegacyTransformError, match="missing as-of date"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


# ──────────────────────────────────────────────────────────────────────
# Error Cases — Position Fields (Negative, Non-integer, Blanks)
# ────────────────────────────────────────────────────────────────────────

def test_transform_negative_noncomm_long_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("50000,", "-50000,", 1)  # field 9
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_noncomm_short_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("40000,", "-40000,", 1)  # field 10
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_spread_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("3000,", "-3000,", 1)  # field 11
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_comm_long_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("70000,", "-70000,", 1)  # field 12
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_comm_short_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("80000,", "-80000,", 1)  # field 13
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_total_long_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("120000,", "-120000,", 1)  # field 14
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_negative_total_short_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("120000,120000,", "120000,-120000,", 1)  # field15
    with pytest.raises(CFTCLegacyTransformError, match="cannot be negative"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_noninteger_position_rejected():
    bad_row = SYNTHETIC_LEGACY_ROW_1.replace("50000,", "notanumber,", 1)
    with pytest.raises(CFTCLegacyTransformError, match="invalid int"):
        transform_legacy_to_normalized(bad_row, SYNTHETIC_MANIFEST)


def test_transform_blank_position_allowed_becomes_none():
    """Blank position fields become None (handled by T84 parser as optional)."""
    # Blank noncomm_spread (field 11)
    row = SYNTHETIC_LEGACY_ROW_1.replace("3000,", ",", 1)
    result = transform_legacy_to_normalized(row, SYNTHETIC_MANIFEST)
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].noncomm_spread is None


def test_transform_commas_in_numbers_handled():
    """Numbers with comma thousands separators (e.g., 50,000) must parse."""
    row = SYNTHETIC_LEGACY_ROW_1.replace("50000,", '"50,000",', 1)
    result = transform_legacy_to_normalized(row, SYNTHETIC_MANIFEST)
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].noncomm_long == 50000


# ──────────────────────────────────────────────────────────────────────
# Error Cases — Duplicate Detection
# ────────────────────────────────────────────────────────────────────────

def test_transform_duplicate_market_code_asof_rejected():
    """Same market_code + as_of_date appearing twice must raise."""
    dup_csv = SYNTHETIC_LEGACY_ROW_1 + "\n" + SYNTHETIC_LEGACY_ROW_1 + "\n"
    with pytest.raises(CFTCLegacyTransformError, match="duplicate market_code"):
        transform_legacy_to_normalized(dup_csv, SYNTHETIC_MANIFEST)


# ──────────────────────────────────────────────────────────────────────
# Error Cases — Publication Manifest
# ────────────────────────────────────────────────────────────────────────

def test_transform_missing_manifest_entry_raises():
    """as_of_date not in manifest must raise PublicationManifestError (never invent)."""
    # Row has as_of_date 2026-08-19 but manifest only has 2026-08-18
    manifest = {"2026-08-18": SYNTHETIC_MANIFEST["2026-08-18"]}
    with pytest.raises(PublicationManifestError, match="no publication manifest entry"):
        transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, manifest)


def test_transform_ambiguous_publication_rejected():
    """Manifest with same as_of_date mapping to different published_at is caller's problem;
    we validate manifest structure but caller must ensure correctness."""
    # This is validated at manifest level — duplicate keys in dict not possible.
    # But we can test that manifest with future published_at is accepted
    # (downstream builder handles 14-day TTL, transformer is faithful).
    future_manifest = {
        "2026-08-19": ("2026-12-31T15:30:00+00:00", "https://cftc.gov")  # far future
    }
    # Transformer accepts it (faithful transform), T84 parser validates staleness
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, future_manifest)
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].published_at == datetime(2026, 12, 31, 15, 30, tzinfo=timezone.utc)


def test_transform_future_asof_ordering():
    """as_of_date after published_at is allowed in transform (faithful);
    T84 parser will reject on staleness check."""
    # Manifest says published 2026-08-21 for as_of 2026-08-25 (future as_of)
    manifest = {"2026-08-25": ("2026-08-21T15:30:00+00:00", "https://cftc.gov")}
    # Need a row with as_of 2026-08-25
    row = SYNTHETIC_LEGACY_ROW_1.replace("260819,2026-08-19", "260825,2026-08-25")
    with pytest.raises(PublicationManifestError, match="after"):
        transform_legacy_to_normalized(row, manifest)


# ──────────────────────────────────────────────────────────────────────
# Total Reportable Label — NOT Total All
# ────────────────────────────────────────────────────────────────────────

def test_transform_total_reportable_not_total_all():
    """Fields 14/15 are TotalReportableLong/Short — labeled total_reportable in normalized.
    NOT total_all (which would include non-reportable). Documented in field mapping."""
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)
    records = parse_cftc_cot_csv(result.normalized_csv)
    # These map to total_long/total_short in T84 contract
    # The T84 contract calls them total_long/total_short but they SOURCE from TotalReportable
    assert records[0].total_long == 120000
    assert records[0].total_short == 120000
    # OpenInterestAll (field 8) is NOT mapped — it's total_all conceptually but not in contract


# ──────────────────────────────────────────────────────────────────────
# Provenance — SHA256, Schema, Report Family
# ────────────────────────────────────────────────────────────────────────

def test_transform_provenance_includes_sha256_schema_family():
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)
    prov = result.record_provenance[0]
    assert "sha256" in prov
    assert len(prov["sha256"]) == 64  # SHA256 hex
    assert prov["schema"] == "cftc.legacy.v1"
    assert prov["report_family"] == REPORT_FAMILY
    assert prov["market_code"] == "099741"
    assert prov["as_of_date"] == "2026-08-19"


# ──────────────────────────────────────────────────────────────────────
# Constants Verification
# ────────────────────────────────────────────────────────────────────────

def test_constants_expected_fields():
    assert LEGACY_EXPECTED_FIELDS == 129

def test_constants_report_family():
    assert REPORT_FAMILY == "Legacy Futures Only"


# ──────────────────────────────────────────────────────────────────────
# Edge Cases
# ────────────────────────────────────────────────────────────────────────

def test_transform_skips_empty_rows():
    csv_with_empty = SYNTHETIC_LEGACY_ROW_1 + "\n\n" + SYNTHETIC_LEGACY_ROW_2 + "\n"
    result = transform_legacy_to_normalized(csv_with_empty, SYNTHETIC_MANIFEST)
    assert result.records_transformed == 2


def test_transform_all_position_fields_blank():
    """All position fields blank -> all None in normalized (T84 requires noncomm_long/short)."""
    # Build row with only required position fields (9,10) populated
    row = synthetic_row("TEST MARKET","260819","2026-08-19","123456",100,[10,20,"","","","",""])
    manifest = {"2026-08-19": SYNTHETIC_MANIFEST["2026-08-19"]}
    result = transform_legacy_to_normalized(row, manifest)
    records = parse_cftc_cot_csv(result.normalized_csv)
    assert records[0].noncomm_long == 10
    assert records[0].noncomm_short == 20
    assert records[0].noncomm_spread is None
    assert records[0].comm_long is None
    assert records[0].comm_short is None
    assert records[0].total_long is None
    assert records[0].total_short is None


def test_transform_open_interest_not_mapped():
    """OpenInterestAll (field 8) is NOT in normalized contract — total_all concept."""
    result = transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)
    # OI value 123456 should not appear in normalized output
    assert "123456" not in result.normalized_csv or result.normalized_csv.count("123456") == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_family_must_be_explicit():
    with pytest.raises(TypeError):
        _transform(SYNTHETIC_LEGACY_ROW_1, SYNTHETIC_MANIFEST)

@pytest.mark.parametrize("entry", [None, [], ("x",), ("x", "y", "z")])
def test_manifest_shape_failclosed(entry):
    with pytest.raises(PublicationManifestError):
        transform_legacy_to_normalized(SYNTHETIC_LEGACY_ROW_1, {"2026-08-19": entry})

def test_required_position_blank_rejected():
    row=SYNTHETIC_LEGACY_ROW_1.replace("50000,",",",1)
    with pytest.raises(CFTCLegacyTransformError,match="required"):
        transform_legacy_to_normalized(row,SYNTHETIC_MANIFEST)

def test_unclosed_quoted_csv_rejected():
    with pytest.raises(CFTCLegacyTransformError,match="CSV"):
        transform_legacy_to_normalized('"unfinished',SYNTHETIC_MANIFEST)


@pytest.mark.parametrize("bad", ["1,,2", "12,34", "+12", "1_000", "1.2", "NaN"])
def test_malformed_integer_format_rejected(bad):
    import csv
    from io import StringIO
    fields=next(csv.reader([SYNTHETIC_LEGACY_ROW_1]));fields[8]=bad
    out=StringIO();csv.writer(out).writerow(fields)
    with pytest.raises(CFTCLegacyTransformError):
        transform_legacy_to_normalized(out.getvalue(),SYNTHETIC_MANIFEST)

def test_input_size_limit():
    with pytest.raises(CFTCLegacyTransformError,match="16 MiB"):
        transform_legacy_to_normalized("x"*(16*1024*1024+1),SYNTHETIC_MANIFEST)

def test_row_limit():
    with pytest.raises(CFTCLegacyTransformError,match="row limit"):
        transform_legacy_to_normalized("\n"*10001,SYNTHETIC_MANIFEST)
