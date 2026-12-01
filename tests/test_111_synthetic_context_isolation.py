from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
from engine.orchestrator import Orchestrator
from engine.data.context_runtime import start_context_collectors
from test_10_orquestrador import setup_db, CANDLE_NOW
from test_107_orchestrator_granularity import ShadowSpy

@pytest.mark.asyncio
async def test_synthetic_never_reads_external_market_sources(tmp_path):
    conn = setup_db(tmp_path/'db')
    conn.execute('CREATE TABLE economic_calendar_events(title TEXT,impact INTEGER,epoch INTEGER,currency TEXT)')
    conn.execute('INSERT INTO economic_calendar_events VALUES(?,?,?,?)',('NFP foreign',3,int(CANDLE_NOW.timestamp())-60,'USD'))
    conn.commit()
    calls = []
    class Calendar:
        async def refresh(self):
            calls.append('calendar')
            return []
    class News:
        async def refresh(self): calls.append('rss_refresh')
        def recent_items(self, *args, **kwargs):
            calls.append('rss_read')
            return [dict(source='Fed', title='foreign macro')]
    spy = ShadowSpy()
    orch = Orchestrator(conn=conn, symbols=['R_100'], agents=[spy],
                        calendar=Calendar(), clock=CANDLE_NOW)
    orch.news_sentiment = News()
    orch.forex_sentiment = {'EURUSD': {'sentiment': 1}}
    await orch.run_cycle()
    assert calls == []
    assert spy.seen
    assert spy.seen[0]['news_items'] == []
    assert spy.seen[0]['news_summary'] == ''
    assert spy.seen[0]['market_context'] == {}
    assert 'forex_sentiment' not in spy.seen[0]
    conn.close()

@pytest.mark.asyncio
async def test_binary_context_runtime_never_constructs_external_collectors(monkeypatch):
    import engine.data.context_runtime as runtime
    calls=[]
    class Collector:
        def __init__(self, *args, **kwargs): calls.append('constructed')
    async def loop(*args): pass
    for name in ('NewsSentimentCollector', 'EconomicCalendarCollector'):
        monkeypatch.setattr(runtime, name, Collector)
    for name in ('run_news_sentiment_loop', 'run_calendar_loop'):
        monkeypatch.setattr(runtime, name, loop)
    async with start_context_collectors(None, None, SimpleNamespace(market_domain='binary'),
                                        feeds=[('Fed', 'https://test.invalid')],
                                        enable_market=True, enable_calendar=True) as collectors:
        assert collectors == {}
    assert calls == []
