"""Tests for GDELT Events/GKG client (engine.data.gdelt_events)."""

import hashlib
import sqlite3
from pathlib import Path

# Unified GDELT fixtures
from tests.helpers.gdelt_fixtures import (
    make_events_zip_and_lastupdate,
    make_gkg_zip_and_lastupdate,
)


# ========== Fixtures ==========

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

LASTUPDATE_MALFORMED = """not a valid line
https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip
3367572 1211ccbc5f5e8772f38fc01144b13ef7 https://data.gdeltproject.org/gdeltv2/20261118064500.gkg.csv.zip
"""

EVENTS_ZIP_TRUNCATED = b"PK\x03\x04" + b"x" * 100  # Invalid/truncated ZIP

from engine.data.gdelt_events import MAX_ZIP_SIZE
LARGE_ZIP = b"PK\x03\x04" + b"x" * (MAX_ZIP_SIZE + 1)  # Exceeds max size


class FakeGdeltEventsResponse:
    def __init__(self, status=200, content=b"", headers=None, stream_chunks=None, text_data=None):
        self.status_code = status
        self._content = content
        self._text_data = text_data or content.decode('utf-8', errors='ignore')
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

    @property
    def text(self):
        return self._text_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


class _FakeGdeltEventsStreamContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *args):
        return False


class FakeGdeltEventsClient:
    def __init__(self, responses: dict):
        self.responses = responses
        self.requests = []

    async def get(self, url, **kwargs):
        self.requests.append(("GET", url))
        resp = self.responses.get(url)
        if resp is None:
            return FakeGdeltEventsResponse(404)
        if isinstance(resp, Exception):
            raise resp
        return resp

    def stream(self, method, url, **kwargs):
        self.requests.append((method, url))
        resp = self.responses.get(url)
        if resp is None:
            return _FakeGdeltEventsStreamContext(FakeGdeltEventsResponse(404))
        if isinstance(resp, Exception):
            raise resp
        return _FakeGdeltEventsStreamContext(resp)

    async def aclose(self):
        pass


class FakeGdeltEventsClock:
    def __init__(self, start=1_800_000_000):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


# ========== Test Functions ==========

async def test_parse_lastupdate():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    entries = client._parse_lastupdate(LASTUPDATE_CONTENT)
    
    assert len(entries) == 4
    assert entries[0].file_type == "events"
    assert entries[0].filename == "20261117120000.export.CSV.zip"
    assert entries[0].size_bytes == len(EVENTS_ZIP)
    assert entries[0].md5_hash == hashlib.md5(EVENTS_ZIP).hexdigest()
    assert entries[1].file_type == "gkg"
    assert entries[2].file_type == "mentions"
    assert entries[3].file_type == "geo"
    await client.close()


async def test_parse_lastupdate_empty():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    entries = client._parse_lastupdate(LASTUPDATE_EMPTY)
    assert entries == []
    await client.close()


async def test_parse_lastupdate_malformed():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    entries = client._parse_lastupdate(LASTUPDATE_MALFORMED)
    assert len(entries) == 1
    assert entries[0].file_type == "gkg"
    await client.close()


async def test_parse_lastupdate_real_source(tmp_path):
    from engine.data.gdelt_events import GdeltEventsClient
    # Captured from the real GDELT lastupdate endpoint on 2026-11-18.
    # bug 14: a linha real vem em http://; a entrada sai em https://
    line = '73170 18a1fe01f117cd63e4193fe6309a8f80 http://data.gdeltproject.org/gdeltv2/20261118064500.export.CSV.zip'
    client = GdeltEventsClient(tmp_path / "gdelt.sqlite")
    entries = client._parse_lastupdate(line)
    assert len(entries) == 1
    assert entries[0].size_bytes == 73170
    assert entries[0].md5_hash == '18a1fe01f117cd63e4193fe6309a8f80'
    assert entries[0].url == 'https://data.gdeltproject.org/gdeltv2/20261118064500.export.CSV.zip'
    assert entries[0].file_type == "events"
    await client.close()


async def test_fetch_lastupdate():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode(), {"content-type": "text/plain"})
    })
    client._client = fake
    
    entries, raw_hash = await client.fetch_lastupdate()
    
    assert len(entries) == 4
    assert raw_hash == hashlib.sha256(LASTUPDATE_CONTENT.encode()).hexdigest()[:32]
    
    with sqlite3.connect(client.db_path) as conn:
        row = conn.execute("SELECT * FROM gdelt_lastupdate_log").fetchone()
        assert row is not None
        assert row[3] == raw_hash
        assert row[4] == 4
        assert row[5] == "ok"
    await client.close()


async def test_is_file_processed_new():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    processed, status = client._is_file_processed("new.zip", 100, "abc123")
    assert processed is False
    assert status == ""
    await client.close()


async def test_is_file_processed_duplicate():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    client._mark_file_processed("done.zip", "events", 100, "abc123", 50, "ok")
    processed, status = client._is_file_processed("done.zip", 100, "abc123")
    assert processed is True
    assert status == "ok"
    await client.close()


async def test_is_file_processed_different_size():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    client._mark_file_processed("done.zip", "events", 100, "abc123", 50, "ok")
    processed, status = client._is_file_processed("done.zip", 200, "abc123")
    assert processed is False
    await client.close()


async def test_download_and_verify_success():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "http://example.com/file.zip": FakeGdeltEventsResponse(200, EVENTS_ZIP)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/file.zip", len(EVENTS_ZIP), hashlib.md5(EVENTS_ZIP).hexdigest())
    
    assert content == EVENTS_ZIP
    await client.close()


async def test_download_and_verify_wrong_size():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "http://example.com/file.zip": FakeGdeltEventsResponse(200, EVENTS_ZIP)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/file.zip", 999999, None)
    
    assert content is None
    await client.close()


async def test_download_and_verify_md5_mismatch_logged():
    """Engine logs MD5 mismatch but continues (does not return None)."""
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "http://example.com/file.zip": FakeGdeltEventsResponse(200, EVENTS_ZIP)
    })
    client._client = fake
    
    # Engine logs mismatch but returns content (ZIP validation catches corruption)
    content = await client._download_and_verify("http://example.com/file.zip", len(EVENTS_ZIP), "wrong_md5")
    
    assert content == EVENTS_ZIP
    await client.close()


async def test_download_and_verify_exceeds_max_size():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "http://example.com/file.zip": FakeGdeltEventsResponse(200, LARGE_ZIP)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/file.zip", len(LARGE_ZIP), None)
    
    assert content is None
    await client.close()


async def test_download_and_verify_http_error():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "http://example.com/file.zip": FakeGdeltEventsResponse(404)
    })
    client._client = fake
    
    content = await client._download_and_verify("http://example.com/file.zip", 100, None)
    
    assert content is None
    await client.close()


async def test_process_zip_events():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    count, records = client._process_zip_file(EVENTS_ZIP, "events", fetched_at)
    
    assert count == 3
    assert len(records) == 3
    from engine.data.gdelt_events import EventsRecord
    assert all(isinstance(r, EventsRecord) for r in records)
    assert records[0].global_event_id == "EVT00000000"
    assert records[0].event_code == "010"
    from engine.data.gdelt_events import CONNECTOR_VERSION
    assert records[0].connector_version == CONNECTOR_VERSION
    await client.close()


async def test_process_zip_gkg():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient, GkgRecord
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    count, records = client._process_zip_file(GKG_ZIP, "gkg", fetched_at)
    
    assert count == 2
    assert len(records) == 2
    assert all(isinstance(r, GkgRecord) for r in records)
    assert records[0].gkg_record_id == "GKG00000000"
    from engine.data.gdelt_events import CONNECTOR_VERSION
    assert records[0].connector_version == CONNECTOR_VERSION
    await client.close()


async def test_process_zip_truncated():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    count, records = client._process_zip_file(EVENTS_ZIP_TRUNCATED, "events", fetched_at)
    
    assert count == 0
    assert records == []
    await client.close()


async def test_process_zip_mentions_unsupported():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    count, records = client._process_zip_file(EVENTS_ZIP, "mentions", fetched_at)
    
    assert count == 0
    assert records == []
    await client.close()


async def test_persist_events_idempotent():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    _, records = client._process_zip_file(EVENTS_ZIP, "events", fetched_at)
    
    client._persist_events(records)
    client._persist_events(records)
    
    with sqlite3.connect(client.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gdelt_events").fetchone()[0]
    assert count == 3
    await client.close()


async def test_persist_gkg_idempotent():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fetched_at = int(clock())
    _, records = client._process_zip_file(GKG_ZIP, "gkg", fetched_at)
    
    client._persist_gkg(records)
    client._persist_gkg(records)
    
    with sqlite3.connect(client.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gdelt_gkg").fetchone()[0]
    assert count == 2
    await client.close()


async def test_process_new_files_full_cycle():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode(), {"content-type": "text/plain"}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.mentions.CSV.zip": 
            FakeGdeltEventsResponse(200, MENTIONS_ZIP, {"content-length": str(len(MENTIONS_ZIP))}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.geo.CSV.zip": 
            FakeGdeltEventsResponse(200, GEO_ZIP, {"content-length": str(len(GEO_ZIP))}),
    })
    client._client = fake
    
    result = await client.process_new_files(file_types=("events", "gkg", "geo"))
    
    assert result["entries_checked"] == 3
    assert result["files_processed"] == 2
    assert result["files_skipped"] == 0
    assert result["files_error"] == 0
    assert result["files_pending_geo"] == 1
    assert result["total_events_rows"] == 3
    assert result["total_gkg_rows"] == 2
    from engine.data.gdelt_events import CONNECTOR_VERSION
    assert result["connector_version"] == CONNECTOR_VERSION
    # mentions has no parser; tested separately in test_process_zip_mentions_unsupported
    assert all(d["file_type"] != "mentions" for d in result.get("details", []))
    await client.close()


async def test_process_new_files_duplicate_skipped():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
    })
    client._client = fake
    await client.process_new_files()
    
    fake2 = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
    })
    client._client = fake2
    result = await client.process_new_files()
    
    assert result["files_processed"] == 0
    assert result["files_skipped"] == 2
    await client.close()


async def test_process_new_files_geo_pending():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.geo.CSV.zip": 
            FakeGdeltEventsResponse(200, GEO_ZIP),
    })
    client._client = fake
    
    result = await client.process_new_files(file_types=("geo",))
    
    assert result["files_pending_geo"] == 1
    assert result["files_error"] == 0
    assert result["files_processed"] == 0
    await client.close()


async def test_get_recent_events():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
    })
    client._client = fake
    await client.process_new_files()
    
    # fixture congelada em 20261117: ancora a janela no dia da fixture
    # (sem now_day o teste expira quando o relogio real passa de 7 dias)
    events = client.get_recent_events(window_days=7, limit=10, now_day=20261117)
    
    assert len(events) == 3
    assert all("global_event_id" in e for e in events)
    await client.close()


async def test_get_recent_gkg():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.gkg.csv.zip": 
            FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}),
    })
    client._client = fake
    await client.process_new_files()
    
    gkg = client.get_recent_gkg(window_days=7, limit=10, now_day=20261117)
    
    assert len(gkg) == 2
    assert all("gkg_record_id" in g for g in gkg)
    await client.close()


async def test_run_events_cycle():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import run_events_cycle, GdeltEventsClient, CONNECTOR_VERSION
    
    fake = FakeGdeltEventsClient({})
    def mock_stream(method, url, **kwargs):
        fake.requests.append((method, url))
        if "lastupdate.txt" in url:
            return _FakeGdeltEventsStreamContext(FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode(), {"content-type": "text/plain"}))
        if "export.CSV.zip" in url:
            return _FakeGdeltEventsStreamContext(FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}))
        if "gkg.csv.zip" in url:
            return _FakeGdeltEventsStreamContext(FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))}))
        return _FakeGdeltEventsStreamContext(FakeGdeltEventsResponse(404))
    async def mock_get(url, **kwargs):
        fake.requests.append(("GET", url))
        if "lastupdate.txt" in url:
            return FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode(), {"content-type": "text/plain"})
        if "export.CSV.zip" in url:
            return FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))})
        if "gkg.csv.zip" in url:
            return FakeGdeltEventsResponse(200, GKG_ZIP, {"content-length": str(len(GKG_ZIP))})
        return FakeGdeltEventsResponse(404)
    fake.stream = mock_stream
    fake.get = mock_get
    
    original_get_client = GdeltEventsClient._get_client
    
    async def mock_get_client(self):
        return fake
    
    GdeltEventsClient._get_client = mock_get_client
    try:
        result = await run_events_cycle(tmp_db, clock=clock)
    finally:
        GdeltEventsClient._get_client = original_get_client
    
    assert result["files_processed"] == 2
    assert result["total_events_rows"] == 3
    assert result["total_gkg_rows"] == 2
    assert result["connector_version"] == CONNECTOR_VERSION


async def test_no_secrets_in_logs():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    client = GdeltEventsClient(tmp_db, clock=clock)
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
        "https://data.gdeltproject.org/gdeltv2/20261117120000.export.CSV.zip": 
            FakeGdeltEventsResponse(200, EVENTS_ZIP, {"content-length": str(len(EVENTS_ZIP))}),
    })
    client._client = fake
    await client.process_new_files()
    
    with sqlite3.connect(client.db_path) as conn:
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
    await client.close()


async def test_context_manager():
    clock = FakeGdeltEventsClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_events import GdeltEventsClient
    
    fake = FakeGdeltEventsClient({
        "https://data.gdeltproject.org/gdeltv2/lastupdate.txt": 
            FakeGdeltEventsResponse(200, LASTUPDATE_CONTENT.encode()),
    })
    
    async with GdeltEventsClient(tmp_db, clock=clock) as c:
        c._client = fake
        entries, _ = await c.fetch_lastupdate()
        assert len(entries) == 4

