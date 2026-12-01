"""Tests for GDELT Wave 3 connectors (DOC 2.0 + Events/GKG).

Fixtures cover:
- HTTP 200 with GDELT error
- Truncated ZIP
- Duplicates and dedupe
- Backoff/Retry-After handling
"""

import asyncio
import hashlib
import io
import json
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

# Unified GDELT fixtures (Events/GKG/ZIP)
from tests.helpers.gdelt_fixtures import (
    make_events_csv,
    make_gkg_csv,
    make_zip_file,
    make_events_zip_and_lastupdate,
    make_gkg_zip_and_lastupdate,
)


# ========== Fixtures ==========

# GDELT DOC 2.0 fixtures
VALID_DOC_RESPONSE = {
    "articles": [
        {
            "url": "https://example.com/news/1",
            "title": "Central Bank Holds Rates Steady",
            "domain": "example.com",
            "language": "en",
            "seendate": "20261117120000",
        },
        {
            "url": "https://example.com/news/2",
            "title": "Inflation Data Surprises Markets",
            "domain": "example.com",
            "language": "en",
            "seendate": "20261117110000",
        },
    ]
}

DOC_ERROR_IN_200 = {
    "error": "Rate limit exceeded. Please wait before making more requests.",
    "message": "Too many requests from this IP",
}

DOC_EMPTY_RESPONSE = {"articles": []}

DOC_MALFORMED_JSON = b"not valid json"

DOC_DUPLICATE_ARTICLES = {
    "articles": [
        {"url": "https://example.com/same", "title": "First", "domain": "ex.com", "language": "en", "seendate": "20261117120000"},
        {"url": "https://example.com/same", "title": "Duplicate", "domain": "ex.com", "language": "en", "seendate": "20261117110000"},
        {"url": "https://example.com/other", "title": "Other", "domain": "ex.com", "language": "en", "seendate": "20261117100000"},
    ]
}

# GDELT Events/GKG fixtures
# Generate consistent (zip, lastupdate) pairs
EVENTS_ZIP, EVENTS_LASTUPDATE = make_events_zip_and_lastupdate(3)
GKG_ZIP, GKG_LASTUPDATE = make_gkg_zip_and_lastupdate(2)

# For mentions and geo, we reuse EVENTS_ZIP (same structure for testing)
MENTIONS_ZIP = EVENTS_ZIP
GEO_ZIP = EVENTS_ZIP

# Build LASTUPDATE_CONTENT from the generated pairs
LASTUPDATE_CONTENT = "\n".join([
    EVENTS_LASTUPDATE,
    GKG_LASTUPDATE,
    EVENTS_LASTUPDATE.replace("export.CSV", "mentions.CSV"),
    EVENTS_LASTUPDATE.replace("export.CSV", "geo.CSV"),
]) + "\n"

LASTUPDATE_EMPTY = ""

LASTUPDATE_WITH_RETRY_AFTER = "Retry-After: 30\n" + LASTUPDATE_CONTENT

# Truncated/invalid ZIP
TRUNCATED_ZIP = b"PK\x03\x04" + b"x" * 100  # Invalid ZIP header only


# ========== Test Helpers ==========

class FakeResponse:
    def __init__(self, status=200, json_data=None, text_data=None, content=None, headers=None):
        self.status_code = status
        self._json_data = json_data
        self._text_data = text_data or (json.dumps(json_data) if json_data else "")
        self._content = content or self._text_data.encode()
        self.headers = headers or {"content-type": "application/json"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def json(self):
        return self._json_data

    @property
    def text(self):
        return self._text_data

    @property
    def content(self):
        return self._content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


class FakeZipResponse:
    def __init__(self, status=200, content=b"", headers=None, stream_chunks=None):
        self.status_code = status
        self._content = content
        self.headers = headers or {"content-type": "application/zip", "content-length": str(len(content))}
        self._stream_chunks = stream_chunks or [content]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def aiter_bytes(self, chunk_size=64*1024):
        async def gen():
            for chunk in self._stream_chunks:
                yield chunk
        return gen()

    @property
    def content(self):
        return self._content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


class _FakeStreamContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *args):
        return False


class FakeClient:
    def __init__(self, responses: dict):
        self.responses = responses
        self.requests = []

    async def get(self, url, **kwargs):
        self.requests.append(("GET", url))
        resp = self.responses.get(url)
        if resp is None:
            return FakeResponse(404)
        if isinstance(resp, Exception):
            raise resp
        return resp

    def stream(self, method, url, **kwargs):
        self.requests.append((method, url))
        resp = self.responses.get(url)
        if resp is None:
            return _FakeStreamContext(FakeZipResponse(404))
        if isinstance(resp, Exception):
            raise resp
        return _FakeStreamContext(resp)

    async def aclose(self):
        pass


class FakeClock:
    def __init__(self, start=1_800_000_000):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


# ========== DOC 2.0 Tests ==========

@pytest.mark.asyncio
async def test_doc_query_success():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient, CONNECTOR_VERSION
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_DOC_RESPONSE)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "ok"
    assert len(result.articles) == 2
    assert result.articles[0]["url"] == "https://example.com/news/1"
    assert result.articles[0]["title"] == "Central Bank Holds Rates Steady"
    assert result.articles[0]["connector_version"] == CONNECTOR_VERSION
    assert result.articles[0]["content_digest"]
    assert result.raw_response_hash
    await client.close()


@pytest.mark.asyncio
async def test_doc_query_http_200_with_error():
    """GDELT returns error in HTTP 200 - must be detected."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, DOC_ERROR_IN_200)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "error_in_200"
    assert len(result.articles) == 0
    await client.close()


@pytest.mark.asyncio
async def test_doc_query_empty_response():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, DOC_EMPTY_RESPONSE)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "empty"
    assert len(result.articles) == 0
    await client.close()


@pytest.mark.asyncio
async def test_doc_query_malformed_json():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, None, text_data="not valid json", content=DOC_MALFORMED_JSON)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "parse_error"
    assert len(result.articles) == 0
    await client.close()


@pytest.mark.asyncio
async def test_doc_query_dedupe_by_url():
    """Duplicate URLs in response should be deduped."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, DOC_DUPLICATE_ARTICLES)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "ok"
    assert len(result.articles) == 2  # 3 in response, 1 duplicate
    urls = {a["url"] for a in result.articles}
    assert urls == {"https://example.com/same", "https://example.com/other"}
    assert result.articles[0]["title"] == "First"  # First occurrence kept
    await client.close()


@pytest.mark.asyncio
async def test_doc_query_idempotent_persist():
    """Same articles queried twice should not create duplicates in DB."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_DOC_RESPONSE)
    })
    client._client = fake
    
    await client.query("test", max_records=10)
    await client.query("test", max_records=10)
    
    with sqlite3.connect(client.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gdelt_doc_articles").fetchone()[0]
    assert count == 2  # Not 4
    await client.close()


@pytest.mark.asyncio
async def test_doc_backoff_on_429():
    """Client should handle 429 with Retry-After (simulated via status)."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(429, {"error": "rate limited"}, headers={"retry-after": "30"})
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "http_error"
    assert len(result.articles) == 0
    await client.close()


# ========== Events/GKG Tests ==========

@pytest.mark.asyncio
async def test_events_parse_lastupdate():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    import hashlib

    # Calculate expected values from the deterministic fixture ZIP
    expected_size = len(EVENTS_ZIP)
    expected_md5 = hashlib.md5(EVENTS_ZIP).hexdigest()

    client = GdeltEventsClient(tmp_db, clock=clock)
    entries = client._parse_lastupdate(LASTUPDATE_CONTENT)

    assert len(entries) == 4
    assert entries[0].file_type == "events"
    assert entries[0].filename == "20261117120000.export.CSV.zip"
    assert entries[0].size_bytes == expected_size
    assert entries[0].md5_hash == expected_md5
    assert entries[1].file_type == "gkg"
    assert entries[2].file_type == "mentions"
    assert entries[3].file_type == "geo"
    await client.close()


@pytest.mark.asyncio
async def test_events_download_and_verify_truncated_zip():
    """Truncated/invalid ZIP should be rejected."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeClient({
        "http://example.com/bad.zip": FakeZipResponse(200, TRUNCATED_ZIP)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/bad.zip", len(TRUNCATED_ZIP), None)
    
    assert content is None  # Rejected due to invalid ZIP
    await client.close()


@pytest.mark.asyncio
async def test_events_download_exceeds_max_size():
    """ZIP exceeding MAX_ZIP_SIZE should be rejected."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient, MAX_ZIP_SIZE
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    large_zip = b"PK\x03\x04" + b"x" * (MAX_ZIP_SIZE + 1)
    fake = FakeClient({
        "http://example.com/large.zip": FakeZipResponse(200, large_zip)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/large.zip", len(large_zip), None)
    
    assert content is None
    await client.close()


@pytest.mark.asyncio
async def test_events_process_zip_truncated():
    """Truncated ZIP should yield zero records."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    count, records = client._process_zip_file(TRUNCATED_ZIP, "events", fetched_at)
    
    assert count == 0
    assert records == []
    await client.close()


@pytest.mark.asyncio
async def test_events_dedupe_by_global_event_id():
    """Same global_event_id processed twice should not duplicate."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    _, records = client._process_zip_file(EVENTS_ZIP, "events", fetched_at)
    
    client._persist_events(records)
    client._persist_events(records)  # Second time
    
    with sqlite3.connect(client.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gdelt_events").fetchone()[0]
    assert count == 3  # Not 6
    await client.close()


@pytest.mark.asyncio
async def test_events_geo_file_pending_not_error():
    """GEO files marked as pending_geo, not error."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.geo.csv.zip": 
            FakeZipResponse(200, EVENTS_ZIP),
    })
    client._client = fake
    
    result = await client.process_new_files(file_types=("geo",))
    
    assert result["files_pending_geo"] == 1
    assert result["files_error"] == 0
    assert result["files_processed"] == 0
    await client.close()


@pytest.mark.asyncio
async def test_events_full_cycle_with_duplicate_skip():
    """Second cycle should skip already-processed files."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeZipResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeZipResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
    })
    client._client = fake
    result1 = await client.process_new_files()
    
    assert result1["files_processed"] == 2
    assert result1["files_skipped"] == 0
    
    # Second cycle - same files
    fake2 = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeZipResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeZipResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
    })
    client._client = fake2
    result2 = await client.process_new_files()
    
    assert result2["files_processed"] == 0
    assert result2["files_skipped"] == 2
    await client.close()


@pytest.mark.asyncio
async def test_events_backoff_on_http_error():
    """HTTP errors during download should be recorded, not crash."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeZipResponse(500, b"server error"),
    })
    client._client = fake
    
    result = await client.process_new_files(file_types=("events",))
    
    assert result["files_error"] == 1
    assert result["files_processed"] == 0
    assert any(d["status"] == "error" for d in result["details"])
    await client.close()


@pytest.mark.asyncio
async def test_no_secrets_in_logs():
    """Ensure no credentials leak into database."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    from engine.data.gdelt_events import GdeltEventsClient
    
    # Test DOC
    doc_client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_DOC_RESPONSE)
    })
    doc_client._client = fake
    await doc_client.query("test", max_records=10)
    
    with sqlite3.connect(doc_client.db_path) as conn:
        conn.row_factory = sqlite3.Row
        articles = conn.execute("SELECT * FROM gdelt_doc_articles").fetchall()
        queries = conn.execute("SELECT * FROM gdelt_doc_queries").fetchall()
    
    all_text = " ".join(str(dict(r)) for r in articles) + " ".join(str(dict(r)) for r in queries)
    assert "api_key" not in all_text.lower()
    assert "secret" not in all_text.lower()
    assert "token" not in all_text.lower()
    await doc_client.close()
    
    # Test Events
    tmp_db2 = Path(tempfile.mktemp(suffix=".sqlite"))
    evt_client = GdeltEventsClient(tmp_db2, clock=clock)
    fake2 = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeZipResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
    })
    evt_client._client = fake2
    await evt_client.process_new_files()
    
    with sqlite3.connect(evt_client.db_path) as conn:
        conn.row_factory = sqlite3.Row
        events = conn.execute("SELECT * FROM gdelt_events").fetchall()
        files = conn.execute("SELECT * FROM gdelt_files_processed").fetchall()
        logs = conn.execute("SELECT * FROM gdelt_lastupdate_log").fetchall()
    
    all_text = " ".join(str(dict(r)) for r in events) + \
               " ".join(str(dict(r)) for r in files) + \
               " ".join(str(dict(r)) for r in logs)
    
    assert "api_key" not in all_text.lower()
    assert "secret" not in all_text.lower()
    assert "token" not in all_text.lower()
    await evt_client.close()


# ========== Provenance Tests ==========

@pytest.mark.asyncio
async def test_doc_provenance_tracking():
    """Verify provenance fields are stored."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient, CONNECTOR_VERSION
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test+query&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_DOC_RESPONSE)
    })
    client._client = fake
    
    await client.query("test query", max_records=10)
    
    with sqlite3.connect(client.db_path) as conn:
        conn.row_factory = sqlite3.Row
        article = conn.execute("SELECT * FROM gdelt_doc_articles LIMIT 1").fetchone()
        query_log = conn.execute("SELECT * FROM gdelt_doc_queries LIMIT 1").fetchone()
    
    assert article["connector_version"] == CONNECTOR_VERSION
    assert article["source"] == "gdelt_doc"
    assert article["fetched_at"] > 0
    assert article["content_digest"]
    assert query_log["connector_version"] == CONNECTOR_VERSION
    assert query_log["query"] == "test query"
    assert query_log["status"] == "ok"
    await client.close()


@pytest.mark.asyncio
async def test_events_provenance_tracking():
    """Verify provenance fields for events/gkg."""
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient, CONNECTOR_VERSION
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeClient({
        "http://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeResponse(200, text_data=LASTUPDATE_CONTENT),
        "http://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeZipResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
    })
    client._client = fake
    await client.process_new_files(file_types=("events",))
    
    with sqlite3.connect(client.db_path) as conn:
        conn.row_factory = sqlite3.Row
        event = conn.execute("SELECT * FROM gdelt_events LIMIT 1").fetchone()
        file_log = conn.execute("SELECT * FROM gdelt_files_processed LIMIT 1").fetchone()
        lu_log = conn.execute("SELECT * FROM gdelt_lastupdate_log LIMIT 1").fetchone()
    
    assert event["connector_version"] == CONNECTOR_VERSION
    assert event["fetched_at"] > 0
    assert file_log["connector_version"] == CONNECTOR_VERSION
    assert file_log["status"] == "ok"
    assert lu_log["connector_version"] == CONNECTOR_VERSION
    assert lu_log["status"] == "ok"
    await client.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
