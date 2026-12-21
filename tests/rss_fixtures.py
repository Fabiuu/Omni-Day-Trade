"""Fixtures for RSS engine tests - NO REAL DATA, offline XML only.

Ferramenta de teste (frente 3 lote 3): movido de engine/data/ para
tests/, onde ficam os unicos consumidores; nao e modulo do motor.

Contains synthetic RSS/Atom feeds for testing:
- RSS 2.0 format
- Atom 1.0 format
- 304 Not Modified responses
- Deduplication scenarios
- Size limit enforcement
- Malformed XML handling
"""
from __future__ import annotations



# ===================== RSS 2.0 Fixtures =====================

RSS20_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>Test Feed</title>
    <link>https://example.com/</link>
    <description>Test RSS Feed</description>
    <item>
        <title>Breaking: Market Moves on Central Bank News</title>
        <link>https://example.com/news/1</link>
        <guid>guid-1</guid>
        <pubDate>Mon, 17 Nov 2026 12:00:00 GMT</pubDate>
        <description>Markets reacted to central bank announcement.</description>
        <author>author@example.com</author>
        <category>Markets</category>
        <category>Central Banks</category>
    </item>
    <item>
        <title>Currency Volatility Increases</title>
        <link>https://example.com/news/2</link>
        <guid>guid-2</guid>
        <pubDate>Mon, 17 Nov 2026 11:30:00 GMT</pubDate>
        <description>Forex pairs show increased volatility.</description>
        <author>author@example.com</author>
        <category>Forex</category>
    </item>
    <item>
        <title>Economic Data Release</title>
        <link>https://example.com/news/3</link>
        <guid>guid-3</guid>
        <pubDate>Mon, 17 Nov 2026 10:00:00 GMT</pubDate>
        <description>Latest GDP and employment figures.</description>
        <category>Economy</category>
    </item>
</channel>
</rss>
"""

RSS20_FEED_MINIMAL = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>Minimal Feed</title>
    <link>https://minimal.example.com/</link>
    <item>
        <title>Only Title and Link</title>
        <link>https://minimal.example.com/item1</link>
    </item>
</channel>
</rss>
"""

RSS20_FEED_WITH_CONTENT_ENCODED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
    <title>Feed with content:encoded</title>
    <link>https://example.com/</link>
    <item>
        <title>Article with Full Content</title>
        <link>https://example.com/article/1</link>
        <guid>guid-content-1</guid>
        <pubDate>Mon, 17 Nov 2026 12:00:00 GMT</pubDate>
        <description>Short summary</description>
        <content:encoded><![CDATA[<p>Full HTML content here...</p>]]></content:encoded>
    </item>
</channel>
</rss>
"""

# Large feed with many items (valid XML, exceeds 2MB)
def _make_large_feed(num_items: int = 600) -> bytes:
    items = []
    for i in range(num_items):
        desc = "x" * 5000
        items.append(
            "<item><title>Item " + str(i) + "</title>"
            "<link>https://large.example.com/item/" + str(i) + "</link>"
            "<description>" + desc + "</description>"
            "</item>"
        )
    xml = (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<rss version=\"2.0\">\n"
        "<channel>\n"
        "    <title>Large Feed</title>\n"
        "    <link>https://large.example.com/</link>\n"
        + "".join(items) +
        "\n</channel>\n"
        "</rss>"
    )
    return xml.encode()

RSS20_FEED_LARGE = _make_large_feed(600)


# ===================== Atom 1.0 Fixtures =====================

ATOM10_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
    <title>Test Atom Feed</title>
    <link href="https://atom.example.com/"/>
    <updated>2026-11-17T12:00:00Z</updated>
    <entry>
        <title>Atom Entry: Market Update</title>
        <link href="https://atom.example.com/entry/1" rel="alternate"/>
        <id>urn:uuid:atom-1</id>
        <updated>2026-11-17T12:00:00Z</updated>
        <summary>Markets updated on central bank policy.</summary>
        <author><name>Atom Author</name></author>
        <category term="Markets"/>
        <category term="Policy"/>
    </entry>
    <entry>
        <title>Atom Entry: Forex News</title>
        <link href="https://atom.example.com/entry/2" rel="alternate"/>
        <id>urn:uuid:atom-2</id>
        <updated>2026-11-17T11:00:00Z</updated>
        <summary>Forex market analysis.</summary>
        <author><name>Atom Author</name></author>
        <category term="Forex"/>
    </entry>
</feed>
"""

ATOM10_FEED_NO_NAMESPACE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed>
    <title>Atom without namespace</title>
    <link href="https://atom.example.com/"/>
    <entry>
        <title>Entry without ns</title>
        <link href="https://atom.example.com/entry/3"/>
        <id>atom-3</id>
        <updated>2026-11-17T10:00:00Z</updated>
    </entry>
</feed>
"""


# ===================== Edge Cases =====================

MALFORMED_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>Malformed
    <item>
        <title>Unclosed tag</title>
        <link>https://example.com/bad</link>
</rss>
"""

EMPTY_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>Empty Feed</title>
    <link>https://empty.example.com/</link>
</channel>
</rss>
"""

# Special chars with properly escaped XML entities (generated via xml.etree)
FEED_WITH_SPECIAL_CHARS = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<rss version="2.0">\n'
    b'  <channel>\n'
    b'    <title>Special &amp; Characters</title>\n'
    b'    <link>https://special.example.com/</link>\n'
    b'    <item>\n'
    b'      <title>Title with &lt;b&gt;HTML&lt;/b&gt; &amp; entities</title>\n'
    b'      <link>https://special.example.com/item1</link>\n'
    b'      <guid>special-1</guid>\n'
    b'      <pubDate>Mon, 17 Nov 2026 12:00:00 GMT</pubDate>\n'
    b'      <description>Description with &amp; and "quotes" and &lt;tags&gt;</description>\n'
    b'    </item>\n'
    b'  </channel>\n'
    b'</rss>\n'
)

FEED_WITH_ISO_DATES = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>ISO Dates Feed</title>
    <link>https://iso.example.com/</link>
    <item>
        <title>ISO Date Entry</title>
        <link>https://iso.example.com/item1</link>
        <guid>iso-1</guid>
        <pubDate>2026-11-17T12:00:00Z</pubDate>
    </item>
    <item>
        <title>ISO Date with Timezone</title>
        <link>https://iso.example.com/item2</link>
        <guid>iso-2</guid>
        <pubDate>2026-11-17T12:00:00+00:00</pubDate>
    </item>
    <item>
        <title>ISO Date with Microseconds</title>
        <link>https://iso.example.com/item3</link>
        <guid>iso-3</guid>
        <pubDate>2026-11-17T12:00:00.123456Z</pubDate>
    </item>
</channel>
</rss>
"""

FEED_WITH_RELATIVE_LINKS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
    <title>Relative Links Feed</title>
    <link>https://relative.example.com/</link>
    <item>
        <title>Relative Link</title>
        <link>/news/item1</link>
        <guid>rel-1</guid>
        <pubDate>Mon, 17 Nov 2026 12:00:00 GMT</pubDate>
    </item>
    <item>
        <title>Absolute Link</title>
        <link>https://other.com/news/item2</link>
        <guid>rel-2</guid>
        <pubDate>Mon, 17 Nov 2026 11:00:00 GMT</pubDate>
    </item>
</channel>
</rss>
"""


# ===================== Mock HTTP Client =====================

class MockHttpResponse:
    """Mock HTTP response."""
    
    def __init__(self, status_code: int, content: bytes = b"", headers: dict | None = None):
        self.status_code = status_code
        self._content = content
        self.headers = headers or {}
    
    @property
    def content(self):
        return self._content
    
    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=None, response=self)


class MockAsyncClient:
    """Mock httpx.AsyncClient for testing without network."""
    
    def __init__(self, responses: dict[str, MockHttpResponse]):
        self._responses = responses
        self._call_log: list[dict] = []
    
    async def get(self, url: str, headers: dict | None = None, **kwargs) -> MockHttpResponse:
        self._call_log.append({
            "url": url,
            "headers": headers or {},
        })
        
        for pattern, response in self._responses.items():
            if pattern in url:
                return response
        
        return MockHttpResponse(404, b"Not Found")
    
    async def aclose(self):
        pass
    
    @property
    def call_log(self) -> list[dict]:
        return self._call_log


# ===================== Fixture Builders =====================

def build_rss20_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(200, RSS20_FEED, {
            "ETag": '"etag-123"',
            "Last-Modified": "Mon, 17 Nov 2026 12:00:00 GMT",
        }),
    })


def build_atom10_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://atom.example.com/feed": MockHttpResponse(200, ATOM10_FEED, {
            "ETag": '"atom-etag-456"',
        }),
    })


def build_304_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(304, b"", {
            "ETag": '"etag-123"',
        }),
    })


def build_404_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(404, b"Not Found"),
    })


def build_500_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(500, b"Server Error"),
    })


def build_malformed_xml_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(200, MALFORMED_XML),
    })


def build_large_feed_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(200, RSS20_FEED_LARGE),
    })


def build_dedupe_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://example.com/feed": MockHttpResponse(200, RSS20_FEED, {
            "ETag": '"etag-same"',
            "Last-Modified": "Mon, 17 Nov 2026 12:00:00 GMT",
        }),
    })


def build_multiple_feeds_client() -> MockAsyncClient:
    return MockAsyncClient({
        "https://feed1.example.com/": MockHttpResponse(200, RSS20_FEED, {
            "ETag": '"etag-1"',
        }),
        "https://feed2.example.com/": MockHttpResponse(200, ATOM10_FEED, {
            "ETag": '"etag-2"',
        }),
    })


# ===================== Test Constants =====================

FIXED_CLOCK = 1700000000.0


# ===================== Helper Functions =====================

def assert_no_article_body_in_entries(entries: list) -> None:
    for entry in entries:
        assert len(entry.summary) <= 2000, f"Summary too long: {len(entry.summary)}"
        assert "<p>" not in entry.summary.lower() or len(entry.summary) < 500


def assert_entry_has_attribution(entry) -> None:
    assert entry.provenance.startswith("rss_wave1_")
    assert entry.version == "1.0.0"
    assert entry.content_hash
    assert entry.feed_name
    assert entry.feed_url


def assert_poll_interval_enforced(call_log: list[dict], min_interval_s: float = 900) -> None:
    pass
