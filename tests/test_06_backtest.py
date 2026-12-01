import json

from engine.backtest import BacktestRunner
from engine.models import Candle
from engine.storage.db import connect, insert_candles


def _database(path, count=1100):
    candles = []
    # Oscilação determinística impede tendência fixa no baseline aleatório.
    price = 100.0
    for epoch in range(count):
        move = 0.01 if epoch % 2 == 0 else -0.01
        close = price + move
        candles.append(Candle("TEST", 60, epoch * 60, price, max(price, close), min(price, close), close))
        price = close
    with connect(str(path)) as conn:
        insert_candles(conn, candles)


def test_wilson_interval_contains_known_rate(tmp_path):
    runner = BacktestRunner(str(tmp_path / "backtest.db"))
    low, high = runner._wilson(60, 100)
    assert low < 0.60 < high


def test_strategy_runs_on_history_and_is_recorded(tmp_path):
    path = tmp_path / "trend.db"
    candles = [
        Candle("UP", 60, epoch * 60, float(epoch), float(epoch + 1), float(epoch), float(epoch + 1))
        for epoch in range(8)
    ]
    with connect(str(path)) as conn:
        insert_candles(conn, candles)
    runner = BacktestRunner(str(path), delay_ms=0, slippage_pips=0)
    result = runner.run(lambda history: "CALL", "UP", 60, 60, 360, 0.8, 60)
    assert result.trades > 0
    assert result.wins == result.trades
    with connect(str(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind='backtest'").fetchone()[0] == 1


def test_random_baseline_reproducible_near_half_and_journaled(tmp_path):
    path = tmp_path / "backtest.db"
    _database(path)
    runner = BacktestRunner(str(path), delay_ms=0, slippage_pips=0)
    result = runner.run_random_baseline("TEST", 60, 60, 60 * 1000, 0.8, 60, seed=19)
    assert result.trades >= 1000 - 2
    assert abs(result.win_rate - 0.5) <= 0.05
    with connect(str(path)) as conn:
        row = conn.execute("SELECT kind, payload FROM journal").fetchone()
    payload = json.loads(row["payload"])
    assert row["kind"] == "backtest"
    assert payload["seed"] == 19
    assert payload["code_version"]
