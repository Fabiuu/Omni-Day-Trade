import asyncio
import sqlite3

from engine.alerts import AlertQueue
from engine.collector_health import check_collector_health
from engine.orchestrator import Orchestrator


def make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE economic_calendar_events(epoch INTEGER)")
    conn.execute("CREATE TABLE news_sentiment_items(source TEXT, fetched_at INTEGER)")
    conn.execute("CREATE TABLE candles(symbol TEXT, granularity_s INTEGER, epoch INTEGER)")
    conn.execute("CREATE TABLE ticks(symbol TEXT, epoch INTEGER)")
    return conn


def messages(queue):
    return list(queue.queue._queue)


def test_freshness_thresholds_missing_and_persistent_deduplication(tmp_path):
    conn = make_db(tmp_path / "health.sqlite")
    now = 2_000_000_000
    conn.execute("INSERT INTO news_sentiment_items VALUES('feed', ?)", (now - 7201,))
    conn.execute("INSERT INTO economic_calendar_events VALUES(?)", (now - 100,))
    conn.executemany("INSERT INTO candles VALUES(?,?,?)",
                     [("R_100", 60, now - 301), ("R_100", 300, now - 601)])
    conn.execute("INSERT INTO ticks VALUES('R_100',?)", (now - 301,))
    q = AlertQueue.create()
    assert asyncio.run(check_collector_health(conn, now=now, queue=q)) == 4
    text = "\n".join(messages(q))
    assert "sentimento RSS" in text
    assert "economic_calendar" not in text
    assert "R_100:60" in text and "R_100:300" in text
    assert "ticks Deriv" in text
    assert "idade" in text and "limiar" in text

    # Persisted alert keys survive a new queue and a new connection.
    conn.commit()
    reopened = sqlite3.connect(tmp_path / "health.sqlite")
    q2 = AlertQueue.create()
    assert asyncio.run(check_collector_health(reopened, now=now + 100, queue=q2)) == 0
    assert asyncio.run(check_collector_health(reopened, now=now + 21600, queue=q2)) >= 1
    reopened.close()
    conn.close()


def test_overrides_invalid_future_and_absent_sources(tmp_path):
    conn = make_db(tmp_path / "health.sqlite")
    now = 2_000_000_000
    conn.executemany("INSERT INTO ticks VALUES(?,?)", [
        ("future", now + 100), ("invalid", "bad"), ("old", now - 301)])
    conn.execute("INSERT INTO candles VALUES('X', 60, ?)", (now - 500,))
    q = AlertQueue.create()
    assert asyncio.run(check_collector_health(
        conn, {"deriv_ticks": 400, "candles": {60: 600}}, now=now, queue=q)) == 2
    joined = "\n".join(messages(q))
    assert "deriv_ticks" not in joined and "deriv_candles" not in joined
    assert "Não há registro recente do coletor sentimento RSS" in joined
    assert "Não há registro recente do coletor calendário econômico" in joined
    conn.close()


def test_missing_table_isolated_and_observe_integration(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "minimal.sqlite")
    conn.execute("CREATE TABLE economic_calendar_events(epoch INTEGER)")
    conn.execute("INSERT INTO economic_calendar_events VALUES(1)")
    q = AlertQueue.create()
    assert asyncio.run(check_collector_health(conn, now=100000, queue=q)) >= 1

    calls = []
    async def fake_health(db, limits=None, *, now=None, queue=None):
        calls.append((db, queue))
        raise RuntimeError("falha isolada")
    monkeypatch.setattr("engine.collector_health.check_collector_health", fake_health)
    # Skip candle discovery so this empty-symbol observe cycle returns normally.
    conn.execute("CREATE TABLE candles(symbol TEXT, granularity_s INTEGER, epoch INTEGER)")
    orchestrator = Orchestrator(conn=conn, symbols=[], alert_queue=q)
    asyncio.run(orchestrator.run_cycle())
    assert len(calls) == 1 and calls[0][1] is q
    conn.close()
