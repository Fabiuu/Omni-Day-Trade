"""Optional context collectors. No network unless sources are explicitly enabled.

RSS and calendar reuse terms must be checked before enabling. This module
never creates an order or a model call.
"""
from __future__ import annotations
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from engine.data.news_sentiment import NewsSentimentCollector, run_news_sentiment_loop
from engine.data.economic_calendar import EconomicCalendarCollector, run_calendar_loop
from engine.data.source_registry import approved_feeds
from engine.data.market_domain import MarketDomain
from engine.data.local_source_context import LocalSourceContext
from engine.data.official_calendar_runtime import OfficialCalendarRuntime


@asynccontextmanager
async def start_context_collectors(conn, http_client, orchestrator, *,
                                   feeds=(), enable_market=False, enable_calendar=False,
                                   market_domain: MarketDomain | None = None,
                                   profile='legacy', source_db=None,
                                   calendar_ttl_s=None, calendar_timeout_s=None):
    """Start selected context collectors with proper cleanup.

    Args:
        conn: Database connection
        http_client: httpx.AsyncClient with timeout
        orchestrator: Orchestrator instance to inject collectors into
        feeds: List of (name, url) tuples for news sentiment (approved feeds by default)
        enable_market: ignored (no external market context collector exists)
        enable_calendar: Enable economic calendar (default False)
        market_domain: Market domain (BINARY only)
    """
    if profile not in ('legacy','forex_v1'):raise ValueError('unknown profile')
    actual_domain = MarketDomain(getattr(orchestrator, "market_domain", MarketDomain.BINARY))
    market_domain = actual_domain if market_domain is None else MarketDomain(market_domain)
    if market_domain != actual_domain and hasattr(orchestrator, "market_domain"):
        raise ValueError("Collector and orchestrator domains disagree")
    # Synthetic Rise/Fall does not consume macro/RSS/forex context.
    if market_domain == MarketDomain.BINARY and profile=='legacy':
        yield {}
        return
    if profile=='forex_v1' and (market_domain!=MarketDomain.BINARY or feeds or enable_market or source_db is None):
        raise ValueError('forex_v1 requires BINARY, source_db, no feeds/market')
    missing = object()
    previous = {}
    tasks = []
    collectors = {}

    def inject(name, value):
        previous[name] = getattr(orchestrator, name, missing)
        setattr(orchestrator, name, value)

    try:
        if profile=='forex_v1':
            news = LocalSourceContext(source_db, asset_class='forex')
            calendar = OfficialCalendarRuntime(http_client, ttl_s=calendar_ttl_s, timeout_s=calendar_timeout_s)
            inject('forex_news_context', news)
            inject('official_calendar_runtime', calendar)
            yield {'news': news, 'calendar': calendar}
            return
        if feeds:
            news = NewsSentimentCollector(conn, http_client, feeds=feeds)
            collectors['news'] = news
            inject('news_sentiment', news)
            tasks.append(asyncio.create_task(run_news_sentiment_loop(news), name='context-news'))
        if enable_calendar:
            calendar = EconomicCalendarCollector(conn, http_client)
            collectors['calendar'] = calendar
            inject('context_calendar_collector', calendar)
            tasks.append(asyncio.create_task(run_calendar_loop(calendar), name='context-calendar'))
        yield collectors
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for name, value in previous.items():
            if value is missing:
                delattr(orchestrator, name)
            else:
                setattr(orchestrator, name, value)
