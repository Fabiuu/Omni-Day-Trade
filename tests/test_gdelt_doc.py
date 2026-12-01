"""Tests for GDELT DOC 2.0 client (engine.data.gdelt_doc)."""

import asyncio
import hashlib
import json
import sqlite3
import tempfile
import time
from pathlib import Path

# No pytest - using standalone runner


# ========== Fixtures ==========

VALID_JSON_RESPONSE = {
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

ERROR_IN_200_JSON = {
    "error": "Rate limit exceeded. Please wait before making more requests.",
    "message": "Too many requests from this IP",
}

EMPTY_JSON_RESPONSE = {"articles": []}

MALFORMED_JSON = b"not valid json"

TRUNCATED_ARTICLES = {
    "articles": [
        {"url": "https://example.com/a", "title": "A", "domain": "ex.com", "language": "en", "seendate": "20261117120000"},
        {"url": "https://example.com/b", "title": "B", "domain": "ex.com", "language": "en", "seendate": "20261117110000"},
        {"url": "", "title": "C", "domain": "ex.com", "language": "en", "seendate": "20261117100000"},
        {"url": "https://example.com/d", "title": "", "domain": "ex.com", "language": "en", "seendate": "20261117090000"},
        {"url": "not-https://example.com/e", "title": "E", "domain": "ex.com", "language": "en", "seendate": "20261117080000"},
    ]
}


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


class FakeClient:
    def __init__(self, responses: dict[str, FakeResponse | Exception]):
        self.responses = responses
        self.requests = []

    async def get(self, url, **kwargs):
        self.requests.append(url)
        resp = self.responses.get(url)
        if resp is None:
            return FakeResponse(404)
        if isinstance(resp, Exception):
            raise resp
        return resp

    async def aclose(self):
        pass


class FakeClock:
    def __init__(self, start=1_800_000_000):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


# ========== Test Functions ==========

async def test_query_success():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient, CONNECTOR_VERSION
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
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


async def test_query_error_in_200():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, ERROR_IN_200_JSON)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "error_in_200"
    assert len(result.articles) == 0
    await client.close()


async def test_query_empty_response():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, EMPTY_JSON_RESPONSE)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "empty"
    assert len(result.articles) == 0
    await client.close()


async def test_query_http_error():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(429, {"error": "rate limited"})
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "http_error"
    assert len(result.articles) == 0
    await client.close()


async def test_query_malformed_json():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, None, text_data="not valid json", content=MALFORMED_JSON)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "parse_error"
    assert len(result.articles) == 0
    await client.close()


async def test_query_dedupe_by_url():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    dup_response = {
        "articles": [
            {"url": "https://example.com/same", "title": "First", "domain": "ex.com", "language": "en", "seendate": "20261117120000"},
            {"url": "https://example.com/same", "title": "Duplicate", "domain": "ex.com", "language": "en", "seendate": "20261117110000"},
        ]
    }
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, dup_response)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "ok"
    assert len(result.articles) == 1
    assert result.articles[0]["title"] == "First"
    await client.close()


async def test_query_invalid_articles_filtered():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, TRUNCATED_ARTICLES)
    })
    client._client = fake
    
    result = await client.query("test", max_records=10)
    
    assert result.status == "ok"
    assert len(result.articles) == 2
    urls = {a["url"] for a in result.articles}
    assert urls == {"https://example.com/a", "https://example.com/b"}
    await client.close()


async def test_query_max_records_limit():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient, MAX_RECORDS
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    many_articles = {"articles": [{"url": f"https://ex.com/{i}", "title": f"T{i}", "domain": "ex.com", "language": "en", "seendate": "20261117120000"} for i in range(300)]}
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=250&timespan=6h&sort=datedesc": 
            FakeResponse(200, many_articles)
    })
    client._client = fake
    
    result = await client.query("test", max_records=300)
    
    assert len(result.articles) <= MAX_RECORDS
    await client.close()


async def test_rate_limiting():
    import pytest
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.1)
    
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    client._client = fake
    sleeps = []
    async def _fake_sleep(s):
        sleeps.append(s)
        clock.advance(s)
    client._sleep = _fake_sleep
    
    start = clock.t
    await client.query("test", max_records=10)
    await client.query("test", max_records=10)
    elapsed = clock.t - start
    
    assert sleeps == pytest.approx([0.1])
    assert elapsed == pytest.approx(0.1, abs=1e-6)
    await client.close()


async def test_persist_idempotent():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    client._client = fake
    
    await client.query("test", max_records=10)
    await client.query("test", max_records=10)
    
    with sqlite3.connect(client.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gdelt_doc_articles").fetchone()[0]
    assert count == 2
    await client.close()


async def test_get_recent_articles():
    clock = FakeClock(start=1794916800)
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    client._client = fake
    
    await client.query("test", max_records=10)
    
    now = int(clock())
    articles = client.get_recent_articles(window_s=3600, limit=10, now_epoch=now)
    
    assert len(articles) == 2
    assert all(a["source"] == "gdelt_doc" for a in articles)
    assert all("content_digest" in a for a in articles)
    await client.close()


async def test_get_query_history():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    client._client = fake
    
    await client.query("test", max_records=10)
    await client.query("another query", max_records=10)
    
    history = client.get_query_history(limit=10)
    
    assert len(history) == 2
    assert history[0]["query"] == "another query"
    assert history[1]["query"] == "test"
    from engine.data.gdelt_doc import CONNECTOR_VERSION
    assert all(h["connector_version"] == CONNECTOR_VERSION for h in history)
    await client.close()


async def test_run_doc_cycle_multiple_queries():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import run_doc_cycle, CONNECTOR_VERSION, GdeltDocClient
    
    queries = ["query1", "query2"]
    
    fake = FakeClient({})
    async def mock_get(url, **kwargs):
        fake.requests.append(url)
        return FakeResponse(200, VALID_JSON_RESPONSE)
    fake.get = mock_get
    
    original_get_client = GdeltDocClient._get_client
    
    async def mock_get_client(self):
        return fake
    
    GdeltDocClient._get_client = mock_get_client
    try:
        async def fake_sleep(seconds):
            clock.advance(seconds)
        result = await run_doc_cycle(tmp_db, queries, clock=clock, sleep=fake_sleep)
    finally:
        GdeltDocClient._get_client = original_get_client
    
    assert result["queries_executed"] == 2
    assert result["total_articles"] == 4
    assert result["connector_version"] == CONNECTOR_VERSION


async def test_no_secrets_in_logs():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    client = GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01)
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    client._client = fake
    
    await client.query("test", max_records=10)
    
    with sqlite3.connect(client.db_path) as conn:
        conn.row_factory = sqlite3.Row
        articles = conn.execute("SELECT * FROM gdelt_doc_articles").fetchall()
        queries = conn.execute("SELECT * FROM gdelt_doc_queries").fetchall()
    
    all_text = " ".join(str(dict(r)) for r in articles) + " ".join(str(dict(r)) for r in queries)
    assert "api_key" not in all_text.lower()
    assert "secret" not in all_text.lower()
    assert "token" not in all_text.lower()
    await client.close()


async def test_context_manager():
    clock = FakeClock()
    import tempfile
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    from engine.data.gdelt_doc import GdeltDocClient
    
    fake = FakeClient({
        "https://api.gdeltproject.org/api/v2/doc/doc?query=test&mode=artlist&format=json&maxrecords=10&timespan=6h&sort=datedesc": 
            FakeResponse(200, VALID_JSON_RESPONSE)
    })
    
    async with GdeltDocClient(tmp_db, clock=clock, min_interval_s=0.01) as c:
        c._client = fake
        result = await c.query("test", max_records=10)
        assert result.status == "ok"


