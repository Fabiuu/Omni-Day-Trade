"""Coleta RSS e calcula sentimento determinístico para títulos de notícias."""
from __future__ import annotations

import asyncio
import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

# Feeds RSS testados em 17:47 (HTTP 200, XML com itens).
# Formato: (nome, url, categoria, lingua). A API pública continua a aceitar
# tuplas de 2 elementos (nome, url) para compatibilidade com código existente.
CANDIDATE_FEEDS = [
    ("AgenciaBrasilEconomia", "https://agenciabrasil.ebc.com.br/rss/economia/feed.xml", "economia", "pt"),
    ("AgenciaBrasilInternacional", "https://agenciabrasil.ebc.com.br/rss/internacional/feed.xml", "internacional", "pt"),
    ("BBCBusiness", "https://feeds.bbci.co.uk/news/business/rss.xml", "business", "en"),
    ("BBCWorld", "https://feeds.bbci.co.uk/news/world/rss.xml", "world", "en"),
    ("CNBCmarkets", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "markets", "en"),
    ("Fed", "https://www.federalreserve.gov/feeds/press_all.xml", "central_bank", "en"),
    ("ECB", "https://www.ecb.europa.eu/rss/press.html", "central_bank", "en"),
]
FEEDS = []  # opt-in after source terms review; availability is not permission
REFRESH_INTERVAL_S = 900
USER_AGENT = "OmniDayT/1.0 (personal demo project)"
POSITIVE_WORDS = ("surge", "rally", "gain", "growth", "bullish", "adoption", "approval", "breakout")
NEGATIVE_WORDS = ("crash", "drop", "loss", "decline", "bearish", "hack", "lawsuit", "ban", "collapse", "sell-off")

_TAG = re.compile(r"<[^>]*>")
_WORD = re.compile(r"[a-z]+(?:-[a-z]+)*", re.ASCII)


def _clean_title(value: str) -> str:
    decoded = html.unescape(value)
    return " ".join(_TAG.sub(" ", decoded).split())


def _epoch(value: str) -> int | None:
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.timestamp())
        except (TypeError, ValueError, OverflowError):
            return None


def _sentiment(title: str) -> int:
    """
    Sentimento léxico em INGLÊS (não semântico em português).
    Palavras-chave em POSITIVE_WORDS / NEGATIVE_WORDS são apenas inglês.
    Retorna: 1 (positivo), -1 (negativo), 0 (neutro/desconhecido).
    Neutro significa: sem palavras-chave conhecidas no título, NÃO "sentimento neutro medido".
    """
    words = _WORD.findall(title.lower())
    positives = sum(words.count(word) for word in POSITIVE_WORDS)
    negatives = sum(words.count(word) for word in NEGATIVE_WORDS)
    return (positives > negatives) - (positives < negatives)


class NewsSentimentCollector:
    def __init__(self, conn, http_client, feeds=None,
                 ttl_s: float = REFRESH_INTERVAL_S, clock=None) -> None:
        self.conn = conn
        self.http_client = http_client
        # Aceita tanto tuplas de 2 (nome, url) quanto de 4 (nome, url, categoria, lingua)
        raw_feeds = FEEDS if feeds is None else feeds
        self.feeds = [(f[0], f[1]) for f in raw_feeds]
        self._feed_meta = {f[0]: {"category": f[2] if len(f) > 2 else "", "lang": f[3] if len(f) > 3 else ""} for f in raw_feeds}
        self.ttl_s = ttl_s
        self.clock = clock or time.time
        self._cache: list[dict[str, str | int]] | None = None
        self._cache_at = 0.0
        self.conn.execute("""CREATE TABLE IF NOT EXISTS news_sentiment_items (
            source TEXT NOT NULL, link TEXT NOT NULL, title TEXT NOT NULL,
            published TEXT NOT NULL, sentiment INTEGER NOT NULL, fetched_at INTEGER NOT NULL,
            PRIMARY KEY (source, link))""")
        self.conn.commit()

    async def refresh(self, force: bool = False) -> list[dict[str, str | int]]:
        now = float(self.clock())
        if not force and self._cache is not None and now - self._cache_at < self.ttl_s:
            return [dict(item) for item in self._cache]
        collected: list[dict[str, str | int]] = []
        seen: set[tuple[str, str]] = set()
        failures = 0
        for source, url in self.feeds:
            try:
                response = await self.http_client.get(url, headers={"User-Agent": USER_AGENT})
                response.raise_for_status()
                root = ET.fromstring(response.content)
                for item in root.iter():
                    if item.tag.split("}")[-1].lower() != "item":
                        continue
                    fields = {child.tag.split("}")[-1].lower(): "".join(child.itertext()).strip()
                              for child in list(item)}
                    title = _clean_title(fields.get("title", ""))
                    link = fields.get("link", "").strip()
                    published = fields.get("pubdate") or fields.get("published") or ""
                    if not title or not link:
                        continue
                    identity = (str(source), link)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    collected.append({"source": str(source), "link": link, "title": title,
                                      "published": published, "sentiment": _sentiment(title),
                                      "fetched_at": int(now)})
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
        if failures == len(self.feeds) and self.feeds:
            raise RuntimeError("falha em todos os feeds RSS")
        self.conn.executemany(
            "INSERT OR IGNORE INTO news_sentiment_items "
            "(source, link, title, published, sentiment, fetched_at) VALUES (?,?,?,?,?,?)",
            [(x["source"], x["link"], x["title"], x["published"], x["sentiment"], x["fetched_at"])
             for x in collected])
        self.conn.commit()
        collected.sort(key=lambda x: (_epoch(str(x["published"])) is None,
                                      _epoch(str(x["published"])) or 0))
        self._cache = [dict(item) for item in collected]
        self._cache_at = now
        return [dict(item) for item in collected]

    def recent_summary(self, now_epoch: int, window_s: int = 6 * 3600,
                       limit: int = 20) -> str:
        rows = self.conn.execute("SELECT source, link, title, published, sentiment, fetched_at "
                                 "FROM news_sentiment_items").fetchall()
        items = []
        for row in rows:
            timestamp = _epoch(row[3])
            if timestamp is not None and now_epoch - window_s <= timestamp <= now_epoch and int(row[5]) <= now_epoch:
                items.append((timestamp, row))
        items.sort(key=lambda pair: pair[0], reverse=True)
        selected = [row for _, row in items[:min(50, max(0, int(limit)))]]
        if not selected:
            return ""
        scores = [int(row[4]) for row in selected]
        positive, neutral, negative = scores.count(1), scores.count(0), scores.count(-1)
        average = sum(scores) / len(scores)
        rendered = f"{average:+.2f}".replace(".", ",")
        return (f"Sentimento RSS (6h): {len(scores)} notícias, {positive} positivas, "
                f"{neutral} neutras/desconhecidas (léxico EN), {negative} negativas; escore médio {rendered}")

    def recent_items(self, now_epoch: int, window_s: int = 6 * 3600,
                     limit: int = 20) -> list[dict[str, str | int]]:
        """
        Retorna itens mais recentes primeiro (decrescente por published),
        limitados pela janela de tempo e pelo limite.
        Cada item: source, link, title, published, fetched_at.
        Preserva metadados originais por item.
        """
        rows = self.conn.execute(
            "SELECT source, link, title, published, sentiment, fetched_at "
            "FROM news_sentiment_items"
        ).fetchall()
        items = []
        for row in rows:
            timestamp = _epoch(row[3])
            if timestamp is not None and now_epoch - window_s <= timestamp <= now_epoch and int(row[5]) <= now_epoch:
                items.append((timestamp, row))
        # Mais recentes primeiro (decrescente)
        items.sort(key=lambda pair: pair[0], reverse=True)
        selected = [row for _, row in items[:min(50, max(0, int(limit)))]]
        return [
            {
                "source": row[0],
                "link": row[1],
                "title": row[2],
                "published": row[3],
                "sentiment": int(row[4]),
                "fetched_at": row[5],
            }
            for row in selected
        ]


async def run_news_sentiment_loop(collector: NewsSentimentCollector,
                                  interval_s: float = REFRESH_INTERVAL_S,
                                  stop_event=None) -> None:
    while True:
        try:
            await collector.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if stop_event is None:
            await asyncio.sleep(interval_s)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue
            return
