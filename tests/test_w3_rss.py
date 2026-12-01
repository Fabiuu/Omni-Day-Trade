"""Tests for RSS Wave 3 engine (generic RSS/Atom parser + poller).

Fixtures cover (NO REAL DATA, offline XML only):
- RSS 2.0 parsing
- Atom 1.0 parsing
- 304 Not Modified handling
- Deduplication
- Size limit enforcement
- Attribution fields enforcement
- Poll interval enforcement (15min/feed)
- Feeds disabled by default (risk levels)
"""

import asyncio
import json
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

# Ensure no real network calls
os.environ.pop("HTTP_PROXY", None)
os.environ.pop("HTTPS_PROXY", None)


# ========== Fixtures ==========

from engine.data.rss_fixtures import (
    FIXED_CLOCK,
    RSS20_FEED,
    RSS20_FEED_MINIMAL,
    RSS20_FEED_WITH_CONTENT_ENCODED,
    RSS20_FEED_LARGE,
    ATOM10_FEED,
    ATOM10_FEED_NO_NAMESPACE,
    MALFORMED_XML,
    EMPTY_FEED,
    FEED_WITH_SPECIAL_CHARS,
    FEED_WITH_ISO_DATES,
    FEED_WITH_RELATIVE_LINKS,
    MockAsyncClient,
    build_rss20_client,
    build_atom10_client,
    build_304_client,
    build_404_client,
    build_500_client,
    build_malformed_xml_client,
    build_large_feed_client,
    build_dedupe_client,
    build_multiple_feeds_client,
    assert_no_article_body_in_entries,
    assert_entry_has_attribution,
)

from engine.data.rss_connector import (
    RssPoller,
    FeedConfig,
    RssEntry,
    PollResult,
    FeedRisk,
    parse_rss_xml,
    init_rss_db,
    upsert_feed_config,
    get_feed_config,
    get_enabled_feeds,
    persist_entries,
    DEFAULT_FEEDS,
    CONNECTOR_VERSION,
    PROVENANCE_PREFIX,
    RSS_POLL_INTERVAL_S,
    MAX_FEED_SIZE,
    MAX_ENTRIES_PER_FEED,
    create_rss_poller,
    RssFeedDisabledError,
    RssParseError,
    RssSizeError,
)


class FixedClock:
    def __init__(self, start=FIXED_CLOCK):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


# ========== Test Helpers ==========

def make_conn():
    """Create a temporary SQLite connection for testing."""
    tmp_db = Path(tempfile.mktemp(suffix=".sqlite"))
    conn = sqlite3.connect(tmp_db)
    conn.row_factory = sqlite3.Row
    return conn


def make_poller(conn, clock=None, http_client=None, poll_interval_s=RSS_POLL_INTERVAL_S):
    """Create a poller for testing."""
    return RssPoller(
        conn,
        http_client=http_client,
        clock=clock or FixedClock(),
        poll_interval_s=poll_interval_s,
    )


# ========== XML Parser Tests ==========

def test_parse_rss20_feed():
    """Parse standard RSS 2.0 feed."""
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED, "test", "https://example.com/feed", int(clock()))
    
    assert len(entries) == 3
    assert entries[0].title == "Breaking: Market Moves on Central Bank News"
    assert entries[0].link == "https://example.com/news/1"
    assert entries[0].entry_id == "guid-1"
    assert entries[0].feed_name == "test"
    assert entries[0].published_at > 0
    assert entries[0].summary == "Markets reacted to central bank announcement."
    assert entries[0].author == "author@example.com"
    assert entries[0].categories == ("Markets", "Central Banks")
    assert entries[0].provenance == f"{PROVENANCE_PREFIX}_test"
    assert entries[0].version == CONNECTOR_VERSION
    assert entries[0].content_hash


def test_parse_rss20_minimal():
    """Parse minimal RSS 2.0 (only title and link)."""
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED_MINIMAL, "minimal", "https://minimal.example.com/", int(clock()))
    
    assert len(entries) == 1
    assert entries[0].title == "Only Title and Link"
    assert entries[0].link == "https://minimal.example.com/item1"
    assert len(entries[0].entry_id) == 16
    assert entries[0].summary == ""


def test_parse_atom10_feed():
    """Parse Atom 1.0 feed with namespace."""
    clock = FixedClock()
    entries = parse_rss_xml(ATOM10_FEED, "atom", "https://atom.example.com/feed", int(clock()))
    
    assert len(entries) == 2
    assert entries[0].title == "Atom Entry: Market Update"
    assert entries[0].link == "https://atom.example.com/entry/1"
    assert entries[0].entry_id == "urn:uuid:atom-1"
    assert entries[0].summary == "Markets updated on central bank policy."
    assert entries[0].author == "Atom Author"
    assert entries[0].categories == ("Markets", "Policy")


def test_parse_atom10_no_namespace():
    """Parse Atom-like feed without namespace."""
    clock = FixedClock()
    entries = parse_rss_xml(ATOM10_FEED_NO_NAMESPACE, "atom", "https://atom.example.com/", int(clock()))
    
    assert len(entries) == 1
    assert entries[0].title == "Entry without ns"
    assert entries[0].link == "https://atom.example.com/entry/3"


def test_parse_malformed_xml_raises():
    """Malformed XML raises RssParseError."""
    clock = FixedClock()
    with pytest.raises(RssParseError):
        parse_rss_xml(MALFORMED_XML, "bad", "https://example.com/", int(clock()))


def test_parse_empty_feed():
    """Empty feed returns no entries."""
    clock = FixedClock()
    entries = parse_rss_xml(EMPTY_FEED, "empty", "https://empty.example.com/", int(clock()))
    assert len(entries) == 0


def test_parse_large_feed_exceeds_size_limit():
    """Feed exceeding MAX_FEED_SIZE raises RssSizeError."""
    clock = FixedClock()
    with pytest.raises(RssSizeError):
        parse_rss_xml(RSS20_FEED_LARGE, "large", "https://large.example.com/", int(clock()))


def test_parse_many_entries_enforces_entry_limit():
    """Feed with many entries but under size limit respects MAX_ENTRIES_PER_FEED."""
    clock = FixedClock()
    items = []
    for i in range(600):
        items.append("<item><title>Item " + str(i) + "</title><link>https://many.example.com/item/" + str(i) + "</link></item>")
    xml = (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<rss version=\"2.0\">\n"
        "<channel>\n"
        "    <title>Many Items Feed</title>\n"
        "    <link>https://many.example.com/</link>\n"
        + "".join(items) +
        "\n</channel>\n"
        "</rss>"
    ).encode()
    
    entries = parse_rss_xml(xml, "many", "https://many.example.com/", int(clock()))
    assert len(entries) == MAX_ENTRIES_PER_FEED


def test_parse_special_chars():
    """Handle special characters and entities."""
    clock = FixedClock()
    entries = parse_rss_xml(FEED_WITH_SPECIAL_CHARS, "special", "https://special.example.com/", int(clock()))
    
    assert len(entries) == 1
    assert "HTML" in entries[0].title
    assert "&" in entries[0].summary or "&" in entries[0].summary


def test_parse_iso_dates():
    """Parse various ISO date formats."""
    clock = FixedClock()
    entries = parse_rss_xml(FEED_WITH_ISO_DATES, "iso", "https://iso.example.com/", int(clock()))
    
    assert len(entries) == 3
    for entry in entries:
        assert entry.published_at > 0


def test_parse_relative_links():
    """Relative links are resolved to absolute."""
    clock = FixedClock()
    entries = parse_rss_xml(FEED_WITH_RELATIVE_LINKS, "relative", "https://relative.example.com/", int(clock()))
    
    assert len(entries) == 2
    assert entries[0].link == "https://relative.example.com/news/item1"
    assert entries[1].link == "https://other.com/news/item2"


def test_parse_content_encoded():
    """content:encoded is used as summary (metadata only)."""
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED_WITH_CONTENT_ENCODED, "content", "https://example.com/", int(clock()))
    
    assert len(entries) == 1
    assert entries[0].summary == "Short summary"
    assert len(entries[0].summary) <= 2000


def test_entry_has_no_article_body():
    """Entries contain only metadata, no full article body."""
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED, "test", "https://example.com/feed", int(clock()))
    assert_no_article_body_in_entries(entries)


def test_entry_has_attribution():
    """Entries have required attribution fields."""
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED, "test", "https://example.com/feed", int(clock()))
    for entry in entries:
        assert_entry_has_attribution(entry)


# ========== Database Tests ==========

def test_init_rss_db():
    """Database tables created correctly."""
    conn = make_conn()
    init_rss_db(conn)
    
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    table_names = {t[0] for t in tables}
    assert "rss_feeds" in table_names
    assert "rss_entries" in table_names
    assert "rss_poll_log" in table_names


def test_upsert_and_get_feed_config():
    """Insert and retrieve feed configuration."""
    conn = make_conn()
    init_rss_db(conn)
    
    config = FeedConfig(
        name="test_feed",
        url="https://test.example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    upsert_feed_config(conn, config)
    
    retrieved = get_feed_config(conn, "test_feed")
    assert retrieved is not None
    assert retrieved.name == "test_feed"
    assert retrieved.url == "https://test.example.com/feed"
    assert retrieved.risk == FeedRisk.LOW
    assert retrieved.enabled is True


def test_get_enabled_feeds():
    """Only enabled feeds returned."""
    conn = make_conn()
    init_rss_db(conn)
    
    upsert_feed_config(conn, FeedConfig(name="enabled1", url="https://e1.com/", risk=FeedRisk.LOW, enabled=True))
    upsert_feed_config(conn, FeedConfig(name="enabled2", url="https://e2.com/", risk=FeedRisk.LOW, enabled=True))
    upsert_feed_config(conn, FeedConfig(name="disabled1", url="https://d1.com/", risk=FeedRisk.HIGH, enabled=False))
    
    enabled = get_enabled_feeds(conn)
    assert len(enabled) == 2
    assert all(f.enabled for f in enabled)


def test_persist_entries_dedupe():
    """Duplicate entries (same feed_name + entry_id) not re-inserted."""
    conn = make_conn()
    init_rss_db(conn)
    
    clock = FixedClock()
    entries = parse_rss_xml(RSS20_FEED, "test", "https://example.com/feed", int(clock()))
    
    count1 = persist_entries(conn, entries)
    assert count1 == 3
    
    count2 = persist_entries(conn, entries)
    assert count2 == 0
    
    total = conn.execute("SELECT COUNT(*) FROM rss_entries").fetchone()[0]
    assert total == 3


def test_persist_entries_content_hash_dedupe():
    """Different entry_id but same content_hash should still insert (different PK)."""
    conn = make_conn()
    init_rss_db(conn)
    
    clock = FixedClock()
    entries1 = parse_rss_xml(RSS20_FEED, "test", "https://example.com/feed", int(clock()))
    entries2 = tuple(RssEntry(
        feed_name=e.feed_name,
        feed_url=e.feed_url,
        entry_id="different-" + e.entry_id,
        title=e.title,
        link=e.link,
        published_at=e.published_at,
        fetched_at=e.fetched_at,
        summary=e.summary,
        author=e.author,
        categories=e.categories,
        provenance=e.provenance,
        version=e.version,
        content_hash=e.content_hash,
    ) for e in entries1)
    
    persist_entries(conn, entries1)
    count2 = persist_entries(conn, entries2)
    assert count2 == 3
    
    total = conn.execute("SELECT COUNT(*) FROM rss_entries").fetchone()[0]
    assert total == 6


# ========== Poller Tests ==========

@pytest.mark.asyncio
async def test_poll_rss20_feed():
    """Poll RSS 2.0 feed successfully."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert result.success
    assert result.status_code == 200
    assert len(result.entries) == 3
    assert result.etag == '"etag-123"'
    assert result.last_modified == "Mon, 17 Nov 2026 12:00:00 GMT"
    assert not result.is_304
    await poller.close()


@pytest.mark.asyncio
async def test_poll_atom10_feed():
    """Poll Atom 1.0 feed successfully."""
    conn = make_conn()
    clock = FixedClock()
    client = build_atom10_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://atom.example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert result.success
    assert result.status_code == 200
    assert len(result.entries) == 2
    assert result.etag == '"atom-etag-456"'
    await poller.close()


@pytest.mark.asyncio
async def test_poll_304_not_modified():
    """304 Not Modified returns no entries, updates last_poll_at."""
    conn = make_conn()
    clock = FixedClock()
    
    client1 = build_rss20_client()
    poller1 = make_poller(conn, clock=clock, http_client=client1)
    poller1._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    await poller1.poll_feed("test")
    await poller1.close()
    
    clock.advance(1000)
    client2 = build_304_client()
    poller2 = make_poller(conn, clock=clock, http_client=client2)
    result = await poller2.poll_feed("test")
    
    assert result.success
    assert result.status_code == 304
    assert result.is_304
    assert len(result.entries) == 0
    assert result.etag == '"etag-123"'
    await poller2.close()


@pytest.mark.asyncio
async def test_poll_404_error():
    """404 error handled gracefully."""
    conn = make_conn()
    clock = FixedClock()
    client = build_404_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert not result.success
    assert result.status_code == 404
    assert "404" in result.error_message
    await poller.close()


@pytest.mark.asyncio
async def test_poll_500_error():
    """500 error handled gracefully."""
    conn = make_conn()
    clock = FixedClock()
    client = build_500_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert not result.success
    assert result.status_code == 500
    await poller.close()


@pytest.mark.asyncio
async def test_poll_malformed_xml():
    """Malformed XML handled gracefully."""
    conn = make_conn()
    clock = FixedClock()
    client = build_malformed_xml_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert not result.success
    assert "ParseError" in result.error_message or "Invalid XML" in result.error_message
    await poller.close()


@pytest.mark.asyncio
async def test_poll_large_feed_rejected():
    """Feed exceeding size limit rejected."""
    conn = make_conn()
    clock = FixedClock()
    client = build_large_feed_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result = await poller.poll_feed("test")
    
    assert not result.success
    assert "exceeds" in result.error_message or "SizeError" in result.error_message
    await poller.close()


@pytest.mark.asyncio
async def test_poll_dedupe_same_feed():
    """Same feed polled twice doesn't duplicate entries."""
    conn = make_conn()
    clock = FixedClock()
    client = build_dedupe_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result1 = await poller.poll_feed("test")
    assert result1.success
    assert len(result1.entries) == 3
    
    clock.advance(RSS_POLL_INTERVAL_S + 1)
    
    result2 = await poller.poll_feed("test")
    assert result2.success
    
    total = conn.execute("SELECT COUNT(*) FROM rss_entries WHERE feed_name = 'test'").fetchone()[0]
    assert total == 3
    await poller.close()


@pytest.mark.asyncio
async def test_poll_respects_interval():
    """Poll respects 15min minimum interval per feed."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    result1 = await poller.poll_feed("test")
    assert result1.success
    
    result2 = await poller.poll_feed("test")
    assert not result2.success
    assert "Poll interval not elapsed" in result2.error_message
    await poller.close()


@pytest.mark.asyncio
async def test_poll_force_bypasses_interval():
    """force=True bypasses poll interval."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    await poller.poll_feed("test")
    
    result = await poller.poll_feed("test", force=True)
    assert result.success
    await poller.close()


@pytest.mark.asyncio
async def test_poll_disabled_feed():
    """Disabled feed returns error, no HTTP call."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.HIGH,
        enabled=False,
    )
    
    result = await poller.poll_feed("test")
    
    assert not result.success
    assert "disabled" in result.error_message.lower()
    assert len(client.call_log) == 0
    await poller.close()


@pytest.mark.asyncio
async def test_default_feeds_disabled():
    """Default feeds (BBC, CNBC) are disabled by default."""
    conn = make_conn()
    clock = FixedClock()
    poller = make_poller(conn, clock=clock)
    
    for name in ["bbc", "cnbc"]:
        cfg = poller.get_feed_status(name)
        assert cfg is not None
        assert cfg.enabled is False
        assert cfg.risk in (FeedRisk.HIGH, FeedRisk.PENDING)
    
    await poller.close()


@pytest.mark.asyncio
async def test_enable_feed():
    """Enable a feed."""
    conn = make_conn()
    clock = FixedClock()
    poller = make_poller(conn, clock=clock)
    
    assert poller.get_feed_status("bbc").enabled is False
    
    poller.enable_feed("bbc", True)
    assert poller.get_feed_status("bbc").enabled is True
    
    poller.enable_feed("bbc", False)
    assert poller.get_feed_status("bbc").enabled is False
    
    await poller.close()


@pytest.mark.asyncio
async def test_poll_all_enabled():
    """Poll all enabled feeds."""
    conn = make_conn()
    clock = FixedClock()
    client = build_multiple_feeds_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    
    poller._feeds["feed1"] = FeedConfig(
        name="feed1",
        url="https://feed1.example.com/",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    poller._feeds["feed2"] = FeedConfig(
        name="feed2",
        url="https://feed2.example.com/",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    poller._feeds["feed3"] = FeedConfig(
        name="feed3",
        url="https://feed3.example.com/",
        risk=FeedRisk.LOW,
        enabled=False,
    )
    
    results = await poller.poll_all_enabled()
    
    assert len(results) == 2
    assert all(r.success for r in results)
    assert {r.feed_name for r in results} == {"feed1", "feed2"}
    await poller.close()


# ========== get_recent_entries Tests ==========

@pytest.mark.asyncio
async def test_get_recent_entries():
    """Retrieve recent entries from DB."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    await poller.poll_feed("test")
    
    entries = poller.get_recent_entries(feed_name="test", limit=10)
    assert len(entries) == 3
    assert all(e.feed_name == "test" for e in entries)
    await poller.close()


@pytest.mark.asyncio
async def test_get_recent_entries_since():
    """Retrieve entries since specific epoch."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    await poller.poll_feed("test")
    
    future = int(clock()) + 3600
    entries = poller.get_recent_entries(feed_name="test", since_epoch=future)
    assert len(entries) == 0
    
    past = int(clock()) - 3600
    entries = poller.get_recent_entries(feed_name="test", since_epoch=past)
    assert len(entries) == 3
    await poller.close()


# ========== Poll Log Tests ==========

@pytest.mark.asyncio
async def test_poll_logged():
    """Poll attempts are logged."""
    conn = make_conn()
    clock = FixedClock()
    client = build_rss20_client()
    poller = make_poller(conn, clock=clock, http_client=client)
    poller._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    
    await poller.poll_feed("test")
    
    logs = conn.execute("SELECT * FROM rss_poll_log WHERE feed_name = 'test'").fetchall()
    assert len(logs) == 1
    assert logs[0]["status_code"] == 200
    assert logs[0]["entries_count"] == 3
    assert logs[0]["is_304"] == 0
    await poller.close()


@pytest.mark.asyncio
async def test_304_logged():
    """304 responses are logged."""
    conn = make_conn()
    clock = FixedClock()
    
    client1 = build_rss20_client()
    poller1 = make_poller(conn, clock=clock, http_client=client1)
    poller1._feeds["test"] = FeedConfig(
        name="test",
        url="https://example.com/feed",
        risk=FeedRisk.LOW,
        enabled=True,
    )
    await poller1.poll_feed("test")
    await poller1.close()
    
    clock.advance(1000)
    client2 = build_304_client()
    poller2 = make_poller(conn, clock=clock, http_client=client2)
    await poller2.poll_feed("test")
    
    logs = conn.execute("SELECT * FROM rss_poll_log WHERE feed_name = 'test'").fetchall()
    assert len(logs) == 2
    assert logs[1]["status_code"] == 304
    assert logs[1]["is_304"] == 1
    await poller2.close()


# ========== Factory Test ==========

def test_create_rss_poller():
    """Factory creates poller with default feeds."""
    conn = make_conn()
    poller = create_rss_poller(conn)
    
    assert poller is not None
    for name in DEFAULT_FEEDS:
        cfg = poller.get_feed_status(name)
        assert cfg is not None
        assert cfg.enabled is False
    
    import asyncio
    asyncio.run(poller.close())


# ========== Risk Level Tests ==========

def test_feed_risk_levels():
    """Default feeds have correct risk levels."""
    conn = make_conn()
    init_rss_db(conn)
    
    bbc = get_feed_config(conn, "bbc")
    assert bbc.risk == FeedRisk.HIGH
    
    cnbc = get_feed_config(conn, "cnbc")
    assert cnbc.risk == FeedRisk.PENDING


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
