"""GDELT DOC 2.0 API client for news context queries (Forex/macroeconomics).

API: https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/
Rate limits: 1 req/5s, max 250 records/query, >=6s between queries.
Polling: 15-20 min normal cadence. Context only, never trigger <5min.

Validates JSON even on HTTP 200 (GDELT returns errors in 200).
Stores only metadata/digests, dedupes by URL.
"""
import asyncio
import hashlib
import json
import os
from contextlib import closing
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from engine.ops.durable_json import write_text_durable

CONNECTOR_VERSION = "1.0.0"
DOC_API_BASE = "https://api.gdeltproject.org/api/v2/doc/doc"
DEFAULT_QUERY = "(forex OR currency OR central bank OR interest rate OR inflation OR GDP OR employment)"
MAX_RECORDS = 250
MIN_REQUEST_INTERVAL_S = 6.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2MB
DEFAULT_POLL_INTERVAL_S = 900  # 15 min

# Error patterns that GDELT returns in HTTP 200 responses
ERROR_INDICATORS = (
    "error",
    "Error",
    "ERROR",
    "quota",
    "limit",
    "blocked",
    "denied",
    "unavailable",
)


@dataclass(frozen=True)
class DocQueryResult:
    """Result of a DOC 2.0 query."""
    query: str
    fetched_at: int
    articles: list[dict[str, Any]]
    raw_response_hash: str
    status: str  # "ok", "empty", "error_in_200", "http_error", "parse_error"
    http_status: int | None = None  # so quando o HTTP nao foi 200 (ex.: 429)


@dataclass(frozen=True)
class DocArticle:
    """Normalized article metadata from DOC 2.0."""
    url: str
    title: str
    domain: str
    language: str
    published_epoch: int
    fetched_at: int
    connector_version: str
    source: str = "gdelt_doc"
    content_digest: str = ""  # SHA256 of title+url for dedupe


class GdeltDocClient:
    """GDELT DOC 2.0 API client with rate limiting, validation, and persistence."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: callable = time.time,
        min_interval_s: float = MIN_REQUEST_INTERVAL_S,
        max_records: int = MAX_RECORDS,
        poll_interval_s: int = DEFAULT_POLL_INTERVAL_S,
    ):
        self.db_path = Path(db_path)
        self._client = http_client
        self._owns_client = http_client is None
        self.clock = clock
        self.min_interval_s = min_interval_s
        self.max_records = max_records
        self.poll_interval_s = poll_interval_s
        self._last_request_time = 0.0
        self._init_db()
        self._sleep = asyncio.sleep

    def _init_db(self) -> None:
        """Initialize SQLite database with provenance tracking."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_doc_articles (
                    url TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    domain TEXT,
                    language TEXT,
                    published_epoch INTEGER NOT NULL,
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'gdelt_doc',
                    content_digest TEXT NOT NULL,
                    raw_response_hash TEXT,
                    query_used TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS gdelt_doc_queries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL,
                    fetched_at INTEGER NOT NULL,
                    connector_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    articles_count INTEGER DEFAULT 0,
                    raw_response_hash TEXT,
                    error_message TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_doc_published
                ON gdelt_doc_articles(published_epoch)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_gdelt_doc_fetched
                ON gdelt_doc_articles(fetched_at)
            """)
            conn.commit()

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0, connect=10.0),
                headers={"User-Agent": "OmniDayT/1.0 GDELT-DOC personal research (15-min cadence)"},
            )
        return self._client

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "GdeltDocClient":
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()

    def _rate_limit(self) -> float:
        """Calculate sleep time to respect rate limit. Returns seconds to wait."""
        now = self.clock()
        elapsed = now - self._last_request_time
        if elapsed < self.min_interval_s:
            return self.min_interval_s - elapsed
        return 0.0

    def _validate_response(self, response: httpx.Response) -> tuple[bool, str]:
        """Validate GDELT response. Returns (is_valid, error_message).
        
        GDELT returns errors in HTTP 200, so we must check content.
        """
        if response.status_code != 200:
            return False, "http_error"
        
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            return False, "parse_error"
        
        try:
            data = response.json()
        except json.JSONDecodeError as e:
            return False, "parse_error"
        
        # Check for error indicators in the JSON response
        response_text = json.dumps(data).lower()
        for indicator in ERROR_INDICATORS:
            if indicator in response_text:
                # Check if it's actually an error structure
                if isinstance(data, dict) and data.get("error"):
                    return False, "error_in_200"
                if isinstance(data, dict) and "message" in data and "error" in str(data.get("message", "")).lower():
                    return False, "error_in_200"
        
        # Check for empty or invalid articles array
        articles = data.get("articles", [])
        if not isinstance(articles, list):
            return False, "parse_error"
        
        return True, ""

    def _normalize_article(self, article: dict[str, Any], fetched_at: int, query: str) -> DocArticle | None:
        """Normalize a raw GDELT article to DocArticle. Returns None if invalid."""
        url = article.get("url", "").strip()
        title = article.get("title", "").strip()
        domain = article.get("domain", "").strip()
        language = article.get("language", "").strip()
        
        # Parse published date
        published = article.get("seendate") or article.get("published") or article.get("date")
        published_epoch = 0
        if published:
            try:
                # GDELT uses format like "20261117120000" or ISO format
                pub_str = str(published).strip()
                if len(pub_str) == 14 and pub_str.isdigit():
                    # Format: YYYYMMDDHHMMSS
                    published_epoch = int(datetime.strptime(pub_str, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp())
                else:
                    # Try ISO format
                    published_epoch = int(datetime.fromisoformat(pub_str.replace("Z", "+00:00")).timestamp())
            except (ValueError, TypeError):
                published_epoch = int(self.clock())
        
        if not url or not url.startswith("https://") or len(url) > 2048:
            return None
        if not title or len(title) > 1000:
            return None
        if published_epoch <= 0 or published_epoch > int(self.clock()) + 3600:
            return None
        
        # Create content digest for dedupe
        content_digest = hashlib.sha256(f"{title}|{url}".encode()).hexdigest()[:16]
        
        return DocArticle(
            url=url,
            title=title[:1000],
            domain=domain[:256],
            language=language[:16],
            published_epoch=published_epoch,
            fetched_at=fetched_at,
            connector_version=CONNECTOR_VERSION,
            content_digest=content_digest,
        )

    async def query(
        self,
        query: str = DEFAULT_QUERY,
        *,
        mode: str = "artlist",
        format: str = "json",
        timespan: str = "6h",
        sort: str = "datedesc",
        max_records: int | None = None,
    ) -> DocQueryResult:
        """Execute a DOC 2.0 query with rate limiting and validation."""
        # Rate limiting
        wait_s = self._rate_limit()
        if wait_s > 0:
                await self._sleep(wait_s)
        
        client = await self._get_client()
        max_rec = min(max_records or self.max_records, MAX_RECORDS)
        
        params = {
            "query": query,
            "mode": mode,
            "format": format,
            "maxrecords": str(max_rec),
            "timespan": timespan,
            "sort": sort,
        }
        url = f"{DOC_API_BASE}?{urlencode(params)}"
        
        fetched_at = int(self.clock())
        self._last_request_time = fetched_at
        
        try:
            response = await client.get(url)
            raw_bytes = response.content
            raw_hash = hashlib.sha256(raw_bytes).hexdigest()[:32]
            
            # Validate response (even on HTTP 200)
            is_valid, error_msg = self._validate_response(response)
            
            if not is_valid:
                result = DocQueryResult(
                    query=query,
                    fetched_at=fetched_at,
                    articles=[],
                    raw_response_hash=raw_hash,
                    status=error_msg,
                    http_status=(response.status_code
                                 if response.status_code != 200 else None),
                )
                self._log_query(query, fetched_at, 0, raw_hash, error_msg)
                return result
            
            data = response.json()
            articles_raw = data.get("articles", [])
            
            # Normalize and filter articles
            normalized = []
            seen_urls = set()
            for art in articles_raw:
                norm = self._normalize_article(art, fetched_at, query)
                if norm and norm.url not in seen_urls:
                    seen_urls.add(norm.url)
                    normalized.append(norm)
            # Enforce max_records limit locally (in case API returns more)
            if len(normalized) > max_rec:
                normalized = normalized[:max_rec]
            
            result = DocQueryResult(
                query=query,
                fetched_at=fetched_at,
                articles=[self._article_to_dict(a) for a in normalized],
                raw_response_hash=raw_hash,
                status="ok" if normalized else "empty",
            )
            
            # Persist articles
            self._persist_articles(normalized, query, raw_hash)
            self._log_query(query, fetched_at, len(normalized), raw_hash, result.status)
            
            return result
            
        except httpx.TimeoutException:
            result = DocQueryResult(query, fetched_at, [], "", "timeout")
            self._log_query(query, fetched_at, 0, "", "timeout")
            return result
        except httpx.RequestError as e:
            result = DocQueryResult(query, fetched_at, [], "", "request_error")
            self._log_query(query, fetched_at, 0, "", "request_error")
            return result
        except Exception as e:
            result = DocQueryResult(query, fetched_at, [], "", "parse_error")
            self._log_query(query, fetched_at, 0, "", "parse_error")
            return result

    def _article_to_dict(self, article: DocArticle) -> dict[str, Any]:
        return {
            "url": article.url,
            "title": article.title,
            "domain": article.domain,
            "language": article.language,
            "published_epoch": article.published_epoch,
            "fetched_at": article.fetched_at,
            "connector_version": article.connector_version,
            "content_digest": article.content_digest,
            "source": article.source,
        }

    def _persist_articles(self, articles: list[DocArticle], query: str, raw_hash: str) -> None:
        """Persist articles with idempotency (ON CONFLICT DO UPDATE)."""
        if not articles:
            return
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.executemany("""
                INSERT INTO gdelt_doc_articles
                (url, title, domain, language, published_epoch, fetched_at,
                 connector_version, source, content_digest, raw_response_hash, query_used)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    fetched_at=excluded.fetched_at,
                    connector_version=excluded.connector_version,
                    raw_response_hash=excluded.raw_response_hash,
                    query_used=excluded.query_used
            """, [
                (a.url, a.title, a.domain, a.language, a.published_epoch, a.fetched_at,
                 a.connector_version, a.source, a.content_digest, raw_hash, query)
                for a in articles
            ])
            conn.commit()

    def _log_query(self, query: str, fetched_at: int, count: int, raw_hash: str, status: str, error: str | None = None) -> None:
        """Log query execution for provenance."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                INSERT INTO gdelt_doc_queries
                (query, fetched_at, connector_version, status, articles_count, raw_response_hash, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (query, fetched_at, CONNECTOR_VERSION, status, count, raw_hash, error))
            conn.commit()

    def get_recent_articles(
        self,
        window_s: int = 6 * 3600,
        limit: int = 50,
        now_epoch: int | None = None,
    ) -> list[dict[str, Any]]:
        """Get recent articles for agent context (read-only)."""
        now = now_epoch or int(self.clock())
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT url, title, domain, language, published_epoch, fetched_at,
                       connector_version, content_digest, query_used, source
                FROM gdelt_doc_articles
                WHERE published_epoch BETWEEN ? AND ?
                  AND fetched_at BETWEEN ? AND ?
                ORDER BY published_epoch DESC
                LIMIT ?
            """, (now - window_s, now, now - 3600, now, limit)).fetchall()
        return [dict(r) for r in rows]

    def get_query_history(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get query execution history."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT query, fetched_at, connector_version, status, articles_count,
                       raw_response_hash, error_message
                FROM gdelt_doc_queries
                ORDER BY fetched_at DESC, id DESC
                LIMIT ?
            """, (limit,)).fetchall()
        return [dict(r) for r in rows]


async def run_doc_cycle(
    db_path: str | Path,
    queries: list[str] | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
    clock: callable = time.time,
    sleep: callable = asyncio.sleep,
) -> dict[str, Any]:
    """Run a complete DOC 2.0 polling cycle with multiple queries.
    
    Spaces queries >=6s apart. Returns summary of cycle.
    """
    queries = queries or [DEFAULT_QUERY]
    async with GdeltDocClient(db_path, http_client=http_client, clock=clock) as client:
        results = []
        for i, query in enumerate(queries):
            result = await client.query(query)
            results.append({
                "query": query,
                "status": result.status,
                "articles_count": len(result.articles),
                "fetched_at": result.fetched_at,
            })
            if result.http_status is not None:
                results[-1]["http_status"] = result.http_status
            # Space queries >=6s apart (except after last)
            if i < len(queries) - 1:
                await sleep(6.0)
        return {
            "cycle_completed_at": int(clock()),
            "connector_version": CONNECTOR_VERSION,
            "queries_executed": len(results),
            "total_articles": sum(r["articles_count"] for r in results),
            "results": results,
        }
