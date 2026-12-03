import json
import sqlite3

import pytest

from engine.agents.llm import FakeLlmClient
from engine.backtest.team_comparison import TeamComparisonBacktest
from engine.models import Candle
from engine.storage.db import SCHEMA_PATH, insert_candles


def candles(count=90):
    result = []
    price = 100.0
    for index in range(count):
        close = price + .1
        result.append(Candle("TEST", 60, index * 60, price, close, price, close))
        price = close
    return result


def database(path, data):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    insert_candles(conn, data)
    for regime in ("trend", "sideways", "volatile", "unknown"):
        conn.execute("INSERT INTO stats_regime_hour VALUES('TEST',?,0,100,90)", (regime,))
    conn.commit()
    return conn


def test_csv_and_sqlite_loaders_preserve_order_values_and_fail_clearly(tmp_path):
    csv_path = tmp_path / "candles.csv"
    csv_path.write_text("open_time_ms,open,high,low,close\n60000,1,2,.5,1.5\n0,2,3,1,2.5\n")
    loaded = TeamComparisonBacktest.load_csv(str(csv_path), "TEST", 60)
    assert [(c.epoch, c.open, c.high, c.low, c.close) for c in loaded] == [
        (0, 2, 3, 1, 2.5), (60, 1, 2, .5, 1.5)]
    db = tmp_path / "local.sqlite"
    conn = database(db, candles(4)); conn.close()
    from_db = TeamComparisonBacktest.load_sqlite(str(db), "TEST", 60, 0, 180)
    assert [c.epoch for c in from_db] == [0, 60, 120, 180]
    with pytest.raises(FileNotFoundError, match="não encontrado"):
        TeamComparisonBacktest.load_csv(str(tmp_path / "missing.csv"), "TEST", 60)
    with pytest.raises(ValueError, match="não contém candles"):
        TeamComparisonBacktest.load_sqlite(str(db), "OTHER", 60, 0, 180)


def test_comparison_uses_same_candidates_and_offline_fake_client(tmp_path):
    data = candles()
    db = tmp_path / "test.sqlite"
    conn = database(db, data)
    client = FakeLlmClient()
    backtest = TeamComparisonBacktest(str(db), delay_ms=0, slippage_pips=0, stake=2)
    report = backtest.run(data, "TEST", 60, 3000, 5100, 1.9, 60, client, "fake")
    assert report.old_team.signals == report.full_team.signals
    assert report.old_team.trades == report.full_team.trades == report.old_team.signals > 0
    assert report.old_team.wins == report.full_team.wins == 27
    assert report.old_team.win_rate == report.full_team.win_rate == pytest.approx(27 / 35)
    assert report.old_team.simulated_profit == pytest.approx(32.6)
    assert report.full_team.simulated_profit == pytest.approx(32.6)
    assert client.calls and all(call[2] == "fake" for call in client.calls)
    assert {item.agent_name for item in report.shadow_agents} == {
        "analyst_technical", "analyst_volatility", "analyst_news", "entry_timer",
        "timemachine", "analyst_context_score", "synthesis"}
    assert all(item.eligible > 0 and 0 <= item.accuracy <= 1 for item in report.shadow_agents)
    for table in ("signals", "votes", "decisions", "orders", "journal"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    conn.close()


def test_no_trades_are_reported_as_zero_metrics(tmp_path):
    data = candles()
    backtest = TeamComparisonBacktest(delay_ms=0, slippage_pips=0)
    report = backtest.run(data, "TEST", 60, 3000, 5100, 1.9, 60,
                          FakeLlmClient('{"approve":false,"confidence":0.8,"rationale":"não"}'), "fake")
    assert report.old_team.trades == report.full_team.trades == 0
    assert report.old_team.win_rate == report.full_team.win_rate == 0
    assert report.old_team.simulated_profit == report.full_team.simulated_profit == 0


def test_weights_use_only_results_strictly_before_signal_and_not_simulated_results(tmp_path):
    data = candles()
    db = tmp_path / "evidence.sqlite"
    conn = database(db, data)
    # Um voto perfeito tem peso 1 apenas depois de seu epoch_close.
    for end_epoch in (2950, 5000):
        sid = conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('TEST',1,'trend','{}')").lastrowid
        conn.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?, 'favor',1,1,'ok')", (sid,))
        did = conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',1.9,60,1,1,'[]')", (sid,)).lastrowid
        contract = end_epoch
        conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,1,0,60,'won')", (did, contract))
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(0,'result',?)", (json.dumps({"contract_id": contract,"epoch_close":end_epoch,"won":True}),))
    conn.commit(); conn.close()
    board_early = TeamComparisonBacktest(str(db))._scoreboard_at(str(db), 2950, __import__('engine.models', fromlist=['Regime']).Regime.TREND)
    board_late = TeamComparisonBacktest(str(db))._scoreboard_at(str(db), 5000, __import__('engine.models', fromlist=['Regime']).Regime.TREND)
    from engine.models import Regime
    assert board_early.weight("favor", Regime.TREND) == .1
    assert board_late.weight("favor", Regime.TREND) == 1.0
