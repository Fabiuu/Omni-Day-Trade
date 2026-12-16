"""Generic RSS Engine (Wave 1) - Public feeds, no API key.

Constraints:
- >=15min per feed
- ETag/If-Modified-Since when offered
- Single shared poller
- Bounded XML parser, handles 304, dedupe, attribution
- ONLY metadata; no article body
- Feeds disabled by default (BBC=HIGH, CNBC=PENDING)
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Callable
from urllib.parse import urljoin

if TYPE_CHECKING:  # import leve: parser nao puxa httpx (NewsRuntime)
    import httpx


# ===================== Constants =====================

RSS_POLL_INTERVAL_S = 900  # 15 min minimum
MAX_FEED_SIZE = 2 * 1024 * 1024  # 2 MB max feed size
MAX_ENTRIES_PER_FEED = 500  # Max entries to parse per feed
MAX_TITLE_LEN = 500
MAX_LINK_LEN = 2048
MAX_SUMMARY_LEN = 2000
USER_AGENT = "OmniDayT/1.0 RSS (personal demo)"
REQUEST_TIMEOUT_S = 5.0  # v22x36zz (decisão registrada): socket curto; falha = neutro
CONNECTOR_VERSION = "1.0.0"

# Feed risk levels (terms of service risk)
class FeedRisk(str, Enum):
    LOW = "low"
    HIGH = "high"
    PENDING = "pending"
    DISABLED = "disabled"

# Default feeds with risk levels (DISABLED by default)
DEFAULT_FEEDS = {
    "bbc": {
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "risk": FeedRisk.HIGH,  # Explicit AI restriction
        "enabled": False,
    },
    "cnbc": {
        "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
        "risk": FeedRisk.PENDING,  # Terms/scope to be confirmed
        "enabled": False,
    },
}

# Provenance
PROVENANCE_PREFIX = "rss_wave1"


# ===================== Data Classes =====================

@dataclass(frozen=True)
class FeedConfig:
    """RSS feed configuration."""
    name: str
    url: str
    risk: FeedRisk = FeedRisk.DISABLED
    enabled: bool = False
    etag: str | None = None
    last_modified: str | None = None
    last_poll_at: int = 0
    error_count: int = 0
    last_error: str | None = None


@dataclass(frozen=True)
class RssEntry:
    """Normalized RSS entry (metadata only, no body)."""
    feed_name: str
    feed_url: str
    entry_id: str  # GUID or link hash
    title: str
    link: str
    published_at: int  # epoch
    fetched_at: int
    summary: str = ""  # Description/snippet only
    author: str = ""
    categories: tuple[str, ...] = ()
    provenance: str = ""
    version: str = ""
    content_hash: str = ""  # Hash of title+link for dedupe


@dataclass(frozen=True)
class PollResult:
    """Result of polling a single feed."""
    feed_name: str
    success: bool
    entries: tuple[RssEntry, ...]
    fetched_at: int
    status_code: int
    etag: str | None = None
    last_modified: str | None = None
    error_message: str | None = None
    is_304: bool = False


# ===================== Exceptions =====================

class RssError(Exception):
    """Base RSS error."""
    pass


class RssFeedDisabledError(RssError):
    """Feed is disabled (risk or config)."""
    pass


class RssParseError(RssError):
    """XML parsing error."""
    pass


class RssNetworkError(RssError):
    """Network/HTTP error."""
    pass


class RssSizeError(RssError):
    """Feed exceeds size limit."""
    pass


# ===================== Bounded XML Parser =====================

def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1].lower() if isinstance(tag, str) else ''


def _filhos(elem: ET.Element, nome: str) -> list[ET.Element]:
    return [c for c in list(elem) if _local(c.tag) == nome]


def _texto(elem: ET.Element, *nomes: str) -> str:
    for nome in nomes:
        for c in _filhos(elem, nome):
            valor = ''.join(c.itertext()).strip()
            if valor:
                return valor
    return ''


def parse_rss_xml(xml_content: bytes, feed_name: str, feed_url: str, fetched_at: int) -> tuple[RssEntry, ...]:
    """Parse RSS 2.0, RDF/RSS 1.0 e Atom 1.0 com limites de tamanho.

    Namespace-agnostico por nome local: feeds RDF de bancos centrais
    aprovados trazem item/title/link com namespace e a data em dc:date.
    Somente metadados; published_at=0 quando o feed nao traz data valida
    (nunca inventa frescor a partir do fetched_at).
    """
    if len(xml_content) > MAX_FEED_SIZE:
        raise RssSizeError(f"Feed exceeds {MAX_FEED_SIZE} bytes")
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as exc:
        raise RssParseError(f"Invalid XML: {exc}") from exc
    entries = []
    for elem in root.iter():
        if len(entries) >= MAX_ENTRIES_PER_FEED:
            break
        nome = _local(elem.tag)
        if nome == 'item':
            entry = _parse_rss_item(elem, feed_name, feed_url, fetched_at)
        elif nome == 'entry':
            entry = _parse_atom_entry(elem, feed_name, feed_url, fetched_at)
        else:
            continue
        if entry:
            entries.append(entry)
    return tuple(entries)


def _entrada(feed_name, feed_url, fetched_at, *, title, link, entry_id,
             pub_date, summary, author, categories):
    title = title.strip()[:MAX_TITLE_LEN]
    link = link.strip()
    if not title or not link or len(link) > MAX_LINK_LEN:
        return None
    link = urljoin(feed_url, link)
    if len(link) > MAX_LINK_LEN:
        return None
    entry_id = (entry_id.strip() or hashlib.sha256(link.encode()).hexdigest()[:16])[:128]
    return RssEntry(
        feed_name=feed_name, feed_url=feed_url, entry_id=entry_id,
        title=title, link=link, published_at=pub_date, fetched_at=fetched_at,
        summary=summary.strip()[:MAX_SUMMARY_LEN], author=author.strip()[:256],
        categories=tuple(c.strip()[:128] for c in categories if c.strip()),
        provenance=f"{PROVENANCE_PREFIX}_{feed_name}", version=CONNECTOR_VERSION,
        content_hash=hashlib.sha256(f"{title}|{link}".encode()).hexdigest()[:16])


def _parse_rss_item(item: ET.Element, feed_name: str, feed_url: str, fetched_at: int) -> RssEntry | None:
    pub_date = 0
    for campo in ('pubdate', 'published', 'date', 'updated'):
        valor = _texto(item, campo)
        if valor:
            pub_date = _parse_date(valor)
            if pub_date > 0:
                break
    return _entrada(
        feed_name, feed_url, fetched_at,
        title=_texto(item, 'title'), link=_texto(item, 'link'),
        entry_id=_texto(item, 'guid'),
        pub_date=pub_date,
        summary=_texto(item, 'description', 'summary', 'encoded'),
        author=_texto(item, 'author', 'creator'),
        categories=[ ''.join(c.itertext()) for c in _filhos(item, 'category')])


def _parse_atom_entry(entry: ET.Element, feed_name: str, feed_url: str, fetched_at: int) -> RssEntry | None:
    link = ''
    for link_elem in _filhos(entry, 'link'):
        href = (link_elem.get('href') or '').strip()
        if href and link_elem.get('rel', '') in ('alternate', ''):
            link = href
            break
    if not link:
        link = _texto(entry, 'link') or _texto(entry, 'id')
    pub_date = 0
    for campo in ('published', 'updated', 'date'):
        valor = _texto(entry, campo)
        if valor:
            pub_date = _parse_date(valor)
            if pub_date > 0:
                break
    author = ''
    for autor in _filhos(entry, 'author'):
        author = _texto(autor, 'name') or ''.join(autor.itertext()).strip()
        if author:
            break
    categories = [(c.get('term') or ''.join(c.itertext()))
                  for c in _filhos(entry, 'category')]
    return _entrada(
        feed_name, feed_url, fetched_at,
        title=_texto(entry, 'title'), link=link,
        entry_id=_texto(entry, 'id'), pub_date=pub_date,
        summary=_texto(entry, 'summary', 'content'),
        author=author, categories=categories)


def _parse_date(date_str: str) -> int:
    """Parse various date formats to epoch."""
    date_str = date_str.strip()
    # Common formats
    formats = [
        "%a, %d %b %Y %H:%M:%S %z",  # RFC 822/2822
        "%a, %d %b %Y %H:%M:%S %Z",
        "%Y-%m-%dT%H:%M:%S%z",  # ISO 8601
        "%Y-%m-%dT%H:%M%z",  # ISO 8601 sem segundos (dc:date RDF)
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            continue
    # Try regex for common variations
    # Remove timezone name, keep offset
    date_str = re.sub(r'\s+[A-Z]{3,4}$', '', date_str)
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            continue
    return 0


# ===================== Database =====================

def init_rss_db(conn: sqlite3.Connection) -> None:
    """Initialize RSS database tables and default feeds."""
    conn.execute("""CREATE TABLE IF NOT EXISTS rss_feeds (
        name TEXT PRIMARY KEY,
        url TEXT NOT NULL,
        risk TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        etag TEXT,
        last_modified TEXT,
        last_poll_at INTEGER DEFAULT 0,
        error_count INTEGER DEFAULT 0,
        last_error TEXT
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS rss_entries (
        feed_name TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        title TEXT NOT NULL,
        link TEXT NOT NULL,
        published_at INTEGER NOT NULL,
        fetched_at INTEGER NOT NULL,
        summary TEXT,
        author TEXT,
        categories TEXT,  -- JSON array
        provenance TEXT NOT NULL,
        version TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        PRIMARY KEY (feed_name, entry_id)
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rss_entries_fetched ON rss_entries(fetched_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rss_entries_published ON rss_entries(published_at)")
    conn.execute("""CREATE TABLE IF NOT EXISTS rss_poll_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        feed_name TEXT NOT NULL,
        polled_at INTEGER NOT NULL,
        status_code INTEGER,
        entries_count INTEGER DEFAULT 0,
        is_304 INTEGER DEFAULT 0,
        error_message TEXT
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rss_poll_log_feed ON rss_poll_log(feed_name, polled_at)")
    
    # Insert default feeds if not present
    for name, cfg in DEFAULT_FEEDS.items():
        conn.execute("""INSERT OR IGNORE INTO rss_feeds
            (name, url, risk, enabled) VALUES (?, ?, ?, ?)
        """, (name, cfg["url"], cfg["risk"].value, int(cfg["enabled"])))
    
    conn.commit()


def upsert_feed_config(conn: sqlite3.Connection, config: FeedConfig) -> None:
    """Insert or update feed configuration."""
    conn.execute("""INSERT INTO rss_feeds
        (name, url, risk, enabled, etag, last_modified, last_poll_at, error_count, last_error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            url=excluded.url,
            risk=excluded.risk,
            enabled=excluded.enabled,
            etag=excluded.etag,
            last_modified=excluded.last_modified,
            last_poll_at=excluded.last_poll_at,
            error_count=excluded.error_count,
            last_error=excluded.last_error
    """, (config.name, config.url, config.risk.value, int(config.enabled),
          config.etag, config.last_modified, config.last_poll_at,
          config.error_count, config.last_error))
    conn.commit()


def get_feed_config(conn: sqlite3.Connection, name: str) -> FeedConfig | None:
    """Get feed configuration."""
    row = conn.execute("SELECT * FROM rss_feeds WHERE name = ?", (name,)).fetchone()
    if not row:
        return None
    return FeedConfig(
        name=row[0],
        url=row[1],
        risk=FeedRisk(row[2]),
        enabled=bool(row[3]),
        etag=row[4],
        last_modified=row[5],
        last_poll_at=row[6],
        error_count=row[7],
        last_error=row[8],
    )


def get_enabled_feeds(conn: sqlite3.Connection) -> list[FeedConfig]:
    """Get all enabled feeds."""
    rows = conn.execute("SELECT * FROM rss_feeds WHERE enabled = 1").fetchall()
    return [FeedConfig(
        name=r[0], url=r[1], risk=FeedRisk(r[2]), enabled=bool(r[3]),
        etag=r[4], last_modified=r[5], last_poll_at=r[6],
        error_count=r[7], last_error=r[8]
    ) for r in rows]


def persist_entries(conn: sqlite3.Connection, entries: tuple[RssEntry, ...]) -> int:
    """Persist entries with deduplication (PK: feed_name, entry_id)."""
    if not entries:
        return 0
    import json
    # Get count before
    before = conn.execute("SELECT COUNT(*) FROM rss_entries").fetchone()[0]
    conn.executemany("""INSERT OR IGNORE INTO rss_entries
        (feed_name, entry_id, title, link, published_at, fetched_at,
         summary, author, categories, provenance, version, content_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, [(e.feed_name, e.entry_id, e.title, e.link, e.published_at, e.fetched_at,
           e.summary, e.author, json.dumps(e.categories), e.provenance, e.version, e.content_hash)
          for e in entries])
    conn.commit()
    after = conn.execute("SELECT COUNT(*) FROM rss_entries").fetchone()[0]
    return after - before


def log_poll(conn: sqlite3.Connection, feed_name: str, polled_at: int, status_code: int,
             entries_count: int, is_304: bool, error_message: str | None) -> None:
    """Log poll attempt."""
    conn.execute("""INSERT INTO rss_poll_log
        (feed_name, polled_at, status_code, entries_count, is_304, error_message)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (feed_name, polled_at, status_code, entries_count, int(is_304), error_message))
    conn.commit()


# ===================== RSS Poller =====================

class RssPoller:
    """Shared RSS poller for multiple feeds.
    
    Enforces 15min minimum interval per feed.
    Uses ETag/If-Modified-Since for conditional requests.
    """
    
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
        poll_interval_s: float = RSS_POLL_INTERVAL_S,
    ) -> None:
        self.conn = conn
        self._http_client = http_client
        self._owns_client = http_client is None
        self.clock = clock
        self.poll_interval_s = max(poll_interval_s, RSS_POLL_INTERVAL_S)
        self._init_db()
        self._load_feeds()
    
    def _init_db(self) -> None:
        init_rss_db(self.conn)
        # Ensure default feeds exist
        for name, cfg in DEFAULT_FEEDS.items():
            upsert_feed_config(self.conn, FeedConfig(
                name=name,
                url=cfg["url"],
                risk=cfg["risk"],
                enabled=cfg["enabled"],
            ))
    
    def _load_feeds(self) -> None:
        """Load feed configs from DB."""
        self._feeds = {}
        # Load all feeds from DB, not just defaults
        rows = self.conn.execute("SELECT * FROM rss_feeds").fetchall()
        for row in rows:
            cfg = FeedConfig(
                name=row[0],
                url=row[1],
                risk=FeedRisk(row[2]),
                enabled=bool(row[3]),
                etag=row[4],
                last_modified=row[5],
                last_poll_at=row[6],
                error_count=row[7],
                last_error=row[8],
            )
            self._feeds[cfg.name] = cfg
    
    def _get_http_client(self) -> httpx.AsyncClient:
        import httpx
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=REQUEST_TIMEOUT_S,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            )
        return self._http_client
    
    async def close(self) -> None:
        if self._owns_client and self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None
    
    async def __aenter__(self) -> "RssPoller":
        return self
    
    async def __aexit__(self, *args) -> None:
        await self.close()
    
    def can_poll(self, feed_name: str) -> bool:
        """Check if enough time has passed since last poll for this feed."""
        cfg = self._feeds.get(feed_name)
        if not cfg or not cfg.enabled:
            return False
        now = self.clock()
        return now - cfg.last_poll_at >= self.poll_interval_s
    
    async def poll_feed(self, feed_name: str, force: bool = False) -> PollResult:
        """Poll a single feed."""
        import httpx  # so no poll; importar o parser nao puxa httpx
        cfg = self._feeds.get(feed_name)
        if not cfg:
            return PollResult(
                feed_name=feed_name,
                success=False,
                entries=(),
                fetched_at=int(self.clock()),
                status_code=0,
                error_message="Feed not configured",
            )
        
        if not cfg.enabled:
            return PollResult(
                feed_name=feed_name,
                success=False,
                entries=(),
                fetched_at=int(self.clock()),
                status_code=0,
                error_message=f"Feed disabled (risk: {cfg.risk.value})",
            )
        
        now = self.clock()
        if not force and now - cfg.last_poll_at < self.poll_interval_s:
            return PollResult(
                feed_name=feed_name,
                success=False,
                entries=(),
                fetched_at=int(now),
                status_code=0,
                error_message=f"Poll interval not elapsed ({self.poll_interval_s}s)",
            )
        
        # Prepare conditional request headers
        headers = {}
        if cfg.etag:
            headers["If-None-Match"] = cfg.etag
        if cfg.last_modified:
            headers["If-Modified-Since"] = cfg.last_modified
        
        client = self._get_http_client()
        fetched_at = int(now)
        
        try:
            response = await client.get(cfg.url, headers=headers)
            status_code = response.status_code
            
            if status_code == 304:
                # Not modified - update last_poll_at
                new_cfg = FeedConfig(
                    name=cfg.name, url=cfg.url, risk=cfg.risk, enabled=cfg.enabled,
                    etag=cfg.etag, last_modified=cfg.last_modified,
                    last_poll_at=fetched_at, error_count=0, last_error=None,
                )
                upsert_feed_config(self.conn, new_cfg)
                self._feeds[feed_name] = new_cfg
                log_poll(self.conn, feed_name, fetched_at, 304, 0, True, None)
                return PollResult(
                    feed_name=feed_name,
                    success=True,
                    entries=(),
                    fetched_at=fetched_at,
                    status_code=304,
                    etag=cfg.etag,
                    last_modified=cfg.last_modified,
                    is_304=True,
                )
            
            response.raise_for_status()
            
            # Check response size
            content = response.content
            if len(content) > MAX_FEED_SIZE:
                raise RssSizeError(f"Feed exceeds {MAX_FEED_SIZE} bytes")
            
            # Parse
            entries = parse_rss_xml(content, feed_name, cfg.url, fetched_at)
            
            # Persist
            persist_entries(self.conn, entries)
            
            # Update feed config with new ETag/Last-Modified
            new_etag = response.headers.get("ETag") or response.headers.get("etag")
            new_last_modified = response.headers.get("Last-Modified") or response.headers.get("last-modified")
            
            new_cfg = FeedConfig(
                name=cfg.name, url=cfg.url, risk=cfg.risk, enabled=cfg.enabled,
                etag=new_etag, last_modified=new_last_modified,
                last_poll_at=fetched_at, error_count=0, last_error=None,
            )
            upsert_feed_config(self.conn, new_cfg)
            self._feeds[feed_name] = new_cfg
            
            log_poll(self.conn, feed_name, fetched_at, status_code, len(entries), False, None)
            
            return PollResult(
                feed_name=feed_name,
                success=True,
                entries=entries,
                fetched_at=fetched_at,
                status_code=status_code,
                etag=new_etag,
                last_modified=new_last_modified,
            )
            
        except httpx.HTTPStatusError as exc:
            error_msg = f"HTTP {exc.response.status_code}"
            new_cfg = FeedConfig(
                name=cfg.name, url=cfg.url, risk=cfg.risk, enabled=cfg.enabled,
                etag=cfg.etag, last_modified=cfg.last_modified,
                last_poll_at=fetched_at, error_count=cfg.error_count + 1,
                last_error=error_msg,
            )
            upsert_feed_config(self.conn, new_cfg)
            self._feeds[feed_name] = new_cfg
            log_poll(self.conn, feed_name, fetched_at, exc.response.status_code, 0, False, error_msg)
            return PollResult(
                feed_name=feed_name,
                success=False,
                entries=(),
                fetched_at=fetched_at,
                status_code=exc.response.status_code,
                error_message=error_msg,
            )
        except (httpx.RequestError, RssParseError, RssSizeError) as exc:
            error_msg = f"{type(exc).__name__}: {exc}"
            new_cfg = FeedConfig(
                name=cfg.name, url=cfg.url, risk=cfg.risk, enabled=cfg.enabled,
                etag=cfg.etag, last_modified=cfg.last_modified,
                last_poll_at=fetched_at, error_count=cfg.error_count + 1,
                last_error=error_msg,
            )
            upsert_feed_config(self.conn, new_cfg)
            self._feeds[feed_name] = new_cfg
            log_poll(self.conn, feed_name, fetched_at, 0, 0, False, error_msg)
            return PollResult(
                feed_name=feed_name,
                success=False,
                entries=(),
                fetched_at=fetched_at,
                status_code=0,
                error_message=error_msg,
            )
    
    async def poll_all_enabled(self, force: bool = False) -> list[PollResult]:
        """Poll all enabled feeds."""
        results = []
        for name, cfg in self._feeds.items():
            if cfg.enabled:
                result = await self.poll_feed(name, force=force)
                results.append(result)
                # Small delay between feeds to be polite
                if not force:
                    import asyncio
                    await asyncio.sleep(0.5)
        return results
    
    def enable_feed(self, feed_name: str, enabled: bool = True) -> bool:
        """Enable or disable a feed."""
        if feed_name not in self._feeds:
            return False
        cfg = self._feeds[feed_name]
        new_cfg = FeedConfig(
            name=cfg.name, url=cfg.url, risk=cfg.risk, enabled=enabled,
            etag=cfg.etag, last_modified=cfg.last_modified,
            last_poll_at=cfg.last_poll_at, error_count=cfg.error_count,
            last_error=cfg.last_error,
        )
        upsert_feed_config(self.conn, new_cfg)
        self._feeds[feed_name] = new_cfg
        return True
    
    def get_feed_status(self, feed_name: str) -> FeedConfig | None:
        """Get current feed status."""
        return self._feeds.get(feed_name)
    
    def get_recent_entries(
        self,
        feed_name: str | None = None,
        limit: int = 100,
        since_epoch: int | None = None,
    ) -> list[RssEntry]:
        """Get recent entries from DB."""
        import json
        where = []
        params = []
        if feed_name:
            where.append("feed_name = ?")
            params.append(feed_name)
        if since_epoch:
            where.append("fetched_at >= ?")
            params.append(since_epoch)
        where_clause = "WHERE " + " AND ".join(where) if where else ""
        params.append(limit)
        
        rows = self.conn.execute(f"""
            SELECT feed_name, entry_id, title, link, published_at, fetched_at,
                   summary, author, categories, provenance, version, content_hash
            FROM rss_entries
            {where_clause}
            ORDER BY fetched_at DESC
            LIMIT ?
        """, params).fetchall()
        
        return [RssEntry(
            feed_name=r[0], feed_url="",  # feed_url not stored in entries
            entry_id=r[1], title=r[2], link=r[3],
            published_at=r[4], fetched_at=r[5],
            summary=r[6] or "", author=r[7] or "",
            categories=tuple(json.loads(r[8])) if r[8] else (),
            provenance=r[9], version=r[10], content_hash=r[11],
        ) for r in rows]


# ===================== Factory =====================

def create_rss_poller(
    conn: sqlite3.Connection,
    *,
    http_client: httpx.AsyncClient | None = None,
    clock: Callable[[], float] = time.time,
    poll_interval_s: float = RSS_POLL_INTERVAL_S,
) -> RssPoller:
    """Create RSS poller with default feeds (disabled)."""
    return RssPoller(
        conn,
        http_client=http_client,
        clock=clock,
        poll_interval_s=poll_interval_s,
    )
