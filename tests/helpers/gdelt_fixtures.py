"""Unified GDELT test fixtures for Events and GKG.

Single source of truth for CSV/ZIP generators used across test modules.
"""
import io
import zipfile
import hashlib


# GDELT Events header: exactly 61 columns (tab-separated)
_EVENTS_HEADERS = [
    "GLOBALEVENTID", "DAY", "MONTHYEAR", "YEAR", "FRACTIONDATE",
    "ACTOR1CODE", "ACTOR1NAME", "ACTOR1COUNTRYCODE", "ACTOR1KNOWNGROUPCODE",
    "ACTOR1ETHNICCODE", "ACTOR1RELIGION1CODE", "ACTOR1RELIGION2CODE",
    "ACTOR1TYPE1CODE", "ACTOR1TYPE2CODE", "ACTOR1TYPE3CODE",
    "ACTOR2CODE", "ACTOR2NAME", "ACTOR2COUNTRYCODE", "ACTOR2KNOWNGROUPCODE",
    "ACTOR2ETHNICCODE", "ACTOR2RELIGION1CODE", "ACTOR2RELIGION2CODE",
    "ACTOR2TYPE1CODE", "ACTOR2TYPE2CODE", "ACTOR2TYPE3CODE",
    "ISROOTEVENT", "EVENTCODE", "EVENTBASECODE", "EVENTROOTCODE",
    "QUADCLASS", "GOLDSTEINSCALE", "NUMMENTIONS", "NUMSOURCES", "NUMARTICLES",
    "AVGTONE", "ACTOR1GEO_TYPE", "ACTOR1GEO_FULLNAME", "ACTOR1GEO_COUNTRYCODE",
    "ACTOR1GEO_ADM1CODE", "ACTOR1GEO_LAT", "ACTOR1GEO_LON", "ACTOR1GEO_FEATUREID",
    "ACTOR2GEO_TYPE", "ACTOR2GEO_FULLNAME", "ACTOR2GEO_COUNTRYCODE",
    "ACTOR2GEO_ADM1CODE", "ACTOR2GEO_LAT", "ACTOR2GEO_LON", "ACTOR2GEO_FEATUREID",
    "ACTIONGEO_TYPE", "ACTIONGEO_FULLNAME", "ACTIONGEO_COUNTRYCODE",
    "ACTIONGEO_ADM1CODE", "ACTIONGEO_LAT", "ACTIONGEO_LON", "ACTIONGEO_FEATUREID",
    "", "", "", "DATEADDED", "SOURCEURL"
]
assert len(_EVENTS_HEADERS) == 61, f"EVENTS_HEADERS must be 61, got {len(_EVENTS_HEADERS)}"


# GDELT GKG header: at least 26 columns for parser (indices 0-25)
_GKG_HEADERS = [
    "GKGRECORDID", "DATE", "SOURCECOLLECTIONIDENTIFIER", "SOURCECOMMONNAME",
    "DOCUMENTIDENTIFIER", "COUNTS", "V2COUNTS", "THEMES", "V2THEMES",
    "LOCATIONS", "V2LOCATIONS", "PERSONS", "V2PERSONS", "ORGANIZATIONS",
    "V2ORGANIZATIONS", "V2TONE", "V2GCAM", "SHARINGIMAGE",
    "RELATEDIMAGES", "SOCIALIMAGEEMBEDS", "SOCIALVIDEOEMBEDS",
    "", "", "", "", ""  # padding to reach 26 columns (parser checks len(row) >= 26)
]
assert len(_GKG_HEADERS) >= 26, f"GKG_HEADERS must be >= 26, got {len(_GKG_HEADERS)}"


def make_events_csv(rows: int = 3) -> bytes:
    """Generate GDELT Events CSV (tab-separated, 61 columns) with full field values."""
    lines = ["\t".join(_EVENTS_HEADERS)]
    for i in range(rows):
        row = [""] * 61
        # Core event identification
        row[0] = f"EVT{i:08d}"           # GLOBALEVENTID
        row[1] = "20261117"              # DAY
        row[2] = "202611"                # MONTHYEAR
        row[3] = "2026"                  # YEAR
        row[4] = "0.5"                   # FRACTIONDATE
        # Actor 1
        row[5] = "GOV"                   # ACTOR1CODE
        row[6] = "Government"            # ACTOR1NAME
        row[7] = "USA"                   # ACTOR1COUNTRYCODE
        row[8] = ""                      # ACTOR1KNOWNGROUPCODE
        row[9] = ""                      # ACTOR1ETHNICCODE
        row[10] = ""                     # ACTOR1RELIGION1CODE
        row[11] = ""                     # ACTOR1RELIGION2CODE
        row[12] = "GOV"                  # ACTOR1TYPE1CODE
        row[13] = ""                     # ACTOR1TYPE2CODE
        row[14] = ""                     # ACTOR1TYPE3CODE
        # Actor 2
        row[15] = "REB"                  # ACTOR2CODE
        row[16] = "Rebels"               # ACTOR2NAME
        row[17] = "SYR"                  # ACTOR2COUNTRYCODE
        row[18] = ""                     # ACTOR2KNOWNGROUPCODE
        row[19] = ""                     # ACTOR2ETHNICCODE
        row[20] = ""                     # ACTOR2RELIGION1CODE
        row[21] = ""                     # ACTOR2RELIGION2CODE
        row[22] = "REB"                  # ACTOR2TYPE1CODE
        row[23] = ""                     # ACTOR2TYPE2CODE
        row[24] = ""                     # ACTOR2TYPE3CODE
        # Event classification
        row[25] = "1"                    # ISROOTEVENT
        row[26] = "010"                  # EVENTCODE (test expects "010")
        row[27] = "01"                   # EVENTBASECODE
        row[28] = "01"                   # EVENTROOTCODE
        row[29] = "1"                    # QUADCLASS
        # Metrics
        row[30] = "1.5"                  # GOLDSTEINSCALE
        row[31] = "10"                   # NUMMENTIONS
        row[32] = "5"                    # NUMSOURCES
        row[33] = "3"                    # NUMARTICLES
        row[34] = "0.2"                  # AVGTONE
        # Actor 1 Geography
        row[35] = "3"                    # ACTOR1GEO_TYPE
        row[36] = "Capital, USA"         # ACTOR1GEO_FULLNAME
        row[37] = "USA"                  # ACTOR1GEO_COUNTRYCODE
        row[38] = "DC"                   # ACTOR1GEO_ADM1CODE
        row[39] = "38.9"                 # ACTOR1GEO_LAT
        row[40] = "-77.0"                # ACTOR1GEO_LON
        row[41] = "FEAT1"                # ACTOR1GEO_FEATUREID
        # Actor 2 Geography
        row[42] = "3"                    # ACTOR2GEO_TYPE
        row[43] = "City, SYR"            # ACTOR2GEO_FULLNAME
        row[44] = "SYR"                  # ACTOR2GEO_COUNTRYCODE
        row[45] = ""                     # ACTOR2GEO_ADM1CODE
        row[46] = "33.5"                 # ACTOR2GEO_LAT
        row[47] = "36.3"                 # ACTOR2GEO_LON
        row[48] = "FEAT2"                # ACTOR2GEO_FEATUREID
        # Action Geography
        row[49] = "4"                    # ACTIONGEO_TYPE
        row[50] = "Action Site"          # ACTIONGEO_FULLNAME
        row[51] = "USA"                  # ACTIONGEO_COUNTRYCODE
        row[52] = "VA"                   # ACTIONGEO_ADM1CODE
        row[53] = "38.8"                 # ACTIONGEO_LAT
        row[54] = "-77.1"                # ACTIONGEO_LON
        row[55] = "FEAT3"                # ACTIONGEO_FEATUREID
        # Empty padding columns (56, 57, 58)
        row[56] = ""
        row[57] = ""
        row[58] = ""
        # Date and source
        row[59] = "20261117000000"       # DATEADDED
        row[60] = "https://example.com/source"  # SOURCEURL
        assert len(row) == 61, f"Event row must have 61 columns, got {len(row)}"
        lines.append("\t".join(row))
    return "\n".join(lines).encode()


def make_gkg_csv(rows: int = 2) -> bytes:
    """Generate GDELT GKG CSV (tab-separated, >=26 columns)."""
    lines = ["\t".join(_GKG_HEADERS)]
    for i in range(rows):
        row = [
            f"GKG{i:08d}", "20261117", "1", "Example News",
            f"https://example.com/doc/{i}", "counts", "v2counts", "THEME1;THEME2", "V2THEME1",
            "LOC1;LOC2", "V2LOC1", "PERS1;PERS2", "V2PERS1", "ORG1;ORG2",
            "V2ORG1", "tone", "gcam", "https://img.jpg",
            "https://img2.jpg", "embed1", "embed2",
            "", "", "", "", ""  # padding to 26 columns
        ]
        assert len(row) >= 26, f"GKG row must have >= 26 columns, got {len(row)}"
        lines.append("\t".join(row))
    return "\n".join(lines).encode()


def make_zip_file(csv_content: bytes, filename: str = "data.CSV") -> bytes:
    """Create a ZIP file containing the CSV."""
    buffer = io.BytesIO()
    # Use fixed timestamp for deterministic ZIP output (2026-11-17 12:00:00)
    fixed_time = (2026, 11, 17, 12, 0, 0)
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo(filename, date_time=fixed_time)
        zf.writestr(zi, csv_content)
    return buffer.getvalue()


def make_zip_and_lastupdate(
    csv_content: bytes,
    filename: str,
    base_url: str = "https://data.gdeltproject.org/gdeltv2/",
) -> tuple[bytes, str]:
    """
    Create a deterministic ZIP and a matching lastupdate line.
    
    Returns (zip_bytes, lastupdate_line) where lastupdate_line is
    "{size} {md5} {url}" - matching the parser's expected format.
    """
    zip_bytes = make_zip_file(csv_content, filename)
    size = len(zip_bytes)
    md5 = hashlib.md5(zip_bytes).hexdigest()
    url = f"{base_url}{filename}.zip"
    lastupdate_line = f"{size} {md5} {url}"
    return zip_bytes, lastupdate_line


def make_events_zip_and_lastupdate(
    rows: int = 3,
    overrides: dict | None = None,
) -> tuple[bytes, str]:
    """Generate events CSV, deterministic ZIP, and matching lastupdate line."""
    csv_content = make_events_csv(rows)
    return make_zip_and_lastupdate(csv_content, "20261117120000.export.CSV")


def make_gkg_zip_and_lastupdate(
    rows: int = 2,
    overrides: dict | None = None,
) -> tuple[bytes, str]:
    """Generate GKG CSV, deterministic ZIP, and matching lastupdate line."""
    csv_content = make_gkg_csv(rows)
    return make_zip_and_lastupdate(csv_content, "20261117120000.gkg.csv")
