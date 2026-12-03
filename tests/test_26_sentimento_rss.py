import asyncio
import sqlite3

import pytest

from engine.data.news_sentiment import (
    NewsSentimentCollector, USER_AGENT, run_news_sentiment_loop,
)
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from engine.storage.db import connect


class Response:
    def __init__(self, content, error=None):
        self.content, self.error, self.checked = content, error, False

    def raise_for_status(self):
        self.checked = True
        if self.error:
            raise self.error


class Http:
    def __init__(self, responses):
        self.responses, self.calls = responses, []

    async def get(self, url, headers):
        self.calls.append((url, headers))
        response = self.responses[url]
        response.raise_for_status()
        return response


def xml(title, link="https://example.test/a", published="2025-01-01T00:00:00Z"):
    return (f'<rss xmlns="urn:test"><channel><item><title>{title}</title><link>{link}</link>'
            f'<published>{published}</published></item></channel></rss>').encode()


@pytest.mark.asyncio
async def test_feed_parse_score_cache_and_summary():
    conn = sqlite3.connect(":memory:")
    now = [1735689600]
    urls = [("A", "a"), ("B", "b")]
    http = Http({"a": Response(xml("  <b>BULLISH</b> surge surge crash  ")),
                 "b": Response(xml("drop rally", link="same"))})
    collector = NewsSentimentCollector(conn, http, urls, ttl_s=10, clock=lambda: now[0])
    assert conn.execute("select name from sqlite_master where name='news_sentiment_items'").fetchone()
    items = await collector.refresh()
    assert [x["sentiment"] for x in items] == [1, 0]
    assert items[0]["title"] == "BULLISH surge surge crash"
    assert len(http.calls) == 2
    assert all(call[1]["User-Agent"] == USER_AGENT for call in http.calls)
    await collector.refresh()
    assert len(http.calls) == 2
    assert "2 notícias, 1 positiva" in collector.recent_summary(now[0])
    now[0] += 11
    await collector.refresh()
    assert len(http.calls) == 4
    await collector.refresh(force=True)
    assert len(http.calls) == 6


@pytest.mark.asyncio
async def test_isolated_bad_feed_and_all_fail_preserve_rows():
    conn = sqlite3.connect(":memory:")
    http = Http({"bad": Response(b"<broken"), "good": Response(xml("adoption"))})
    collector = NewsSentimentCollector(conn, http, [("bad", "bad"), ("good", "good")])
    assert len(await collector.refresh()) == 1
    assert conn.execute("select count(*) from news_sentiment_items").fetchone()[0] == 1
    broken = NewsSentimentCollector(conn, Http({"bad": Response(b"<x", RuntimeError()),
                                                "good": Response(b"<x", RuntimeError())}),
                                    [("bad", "bad"), ("good", "good")])
    with pytest.raises(RuntimeError):
        await broken.refresh()
    assert conn.execute("select count(*) from news_sentiment_items").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_cache_kept_on_error_and_loop_stop_cancel():
    class Stub:
        calls = 0
        async def refresh(self):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("offline")
    stub, stop = Stub(), asyncio.Event()
    task = asyncio.create_task(run_news_sentiment_loop(stub, 30, stop))
    await asyncio.sleep(0)
    assert stub.calls == 1
    stop.set()
    await task
    assert stub.calls == 1
    task = asyncio.create_task(run_news_sentiment_loop(stub, 30))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_synthetic_ignores_rss_and_calendar_even_when_cached(tmp_path):
    conn = connect(str(tmp_path / "integration.sqlite"))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute("INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
                     ("R_100", 60, 1_800_000_000 + index * 60, close - .05, close + .15, close - .1, close))
    conn.commit()
    epoch = 1_800_000_000 + 79 * 60
    collector = NewsSentimentCollector(conn, Http({"bad": Response(b"<bad", RuntimeError("offline"))}),
                                       [("bad", "bad")])
    collector.conn.execute(
        "INSERT INTO news_sentiment_items VALUES(?,?,?,?,?,?)",
        ("Fed", "link", "old title", "2027-01-15T00:00:00Z", 1, epoch))
    # Use a published date inside the signal window and preserve it when refresh fails.
    from datetime import datetime, timezone
    published = datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    collector.conn.execute("UPDATE news_sentiment_items SET published=?", (published,))
    collector.conn.commit()

    class Spy:
        name = "spy"
        def __init__(self): self.contexts = []
        async def analyze(self, candidate, context):
            self.contexts.append(dict(context))
            return Vote(self.name, True, .9, "ok")

    spy = Spy()
    from types import SimpleNamespace
    from engine.models import EconEvent
    orchestrator = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"], agents=[spy],
                                payout_provider=lambda symbol: 1.9,
                                calendar=SimpleNamespace(events=[EconEvent(epoch, "USD", "Evento calendário", 1)]),
                                clock=datetime.fromtimestamp(epoch + 60, timezone.utc))
    orchestrator.news_sentiment = collector
    await orchestrator.run_cycle()
    summary = spy.contexts[0]["news_summary"]
    assert summary == ""
    assert spy.contexts[0]["news_items"] == []
    conn.close()

