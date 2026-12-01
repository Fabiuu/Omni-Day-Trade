import sqlite3
from pathlib import Path

from engine.stats.history import compute_regime_hour_table, load_csv_candles, similar_situations


SAMPLE = Path(__file__).parents[1] / "references" / "samples-neutro-1m.csv"


def test_history_table_and_neighbors():
    candles = load_csv_candles(str(SAMPLE), "TESTSYM")
    conn = sqlite3.connect(":memory:")
    conn.executescript(Path(__file__).parents[1].joinpath("engine/storage/schema.sql").read_text())
    conn.executemany(
        "INSERT INTO candles(symbol, granularity_s, epoch, open, high, low, close) VALUES(?,?,?,?,?,?,?)",
        [(c.symbol, 60, c.epoch, c.open, c.high, c.low, c.close) for c in candles],
    )
    count = compute_regime_hour_table(conn, "TESTSYM", 60)
    assert count > 0
    assert conn.execute("SELECT SUM(samples) FROM stats_regime_hour").fetchone()[0] == len(candles) - 50
    result = similar_situations(candles, k=10)
    assert set(result) == {"n", "win_rate_up", "win_rate_down", "avg_move_next", "regime", "hour_utc"}
    assert result["n"] <= 10
