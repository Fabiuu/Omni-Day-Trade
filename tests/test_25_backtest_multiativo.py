import sqlite3

import pytest

from engine.agents.llm import FakeLlmClient
from engine.backtest.team_comparison import TeamComparisonBacktest
from engine.models import Candle
from engine.storage.db import SCHEMA_PATH, insert_candles


def make_candles(symbol, granularity, count):
    values = []
    price = 100.0
    for i in range(count):
        close = price + 0.1
        values.append(Candle(symbol, granularity, i * granularity, price, close, price, close))
        price = close
    return values


def make_db(path, records):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    for candles in records:
        insert_candles(conn, candles)
    for symbol in ("AAA", "BBB", "SHORT"):
        for regime in ("trend", "sideways", "volatile", "unknown"):
            conn.execute("INSERT OR IGNORE INTO stats_regime_hour VALUES(?,?,0,100,90)", (symbol, regime))
    conn.commit()
    return conn


def test_multiativo_processa_pares_totais_e_omite_insuficientes(tmp_path):
    db = tmp_path / "multi.sqlite"
    conn = make_db(db, [make_candles("AAA", 60, 90), make_candles("BBB", 120, 90),
                        make_candles("SHORT", 60, 2)])
    backtest = TeamComparisonBacktest(str(db), delay_ms=0, slippage_pips=0)
    report = backtest.run_multi(0, 10000, 1.9, 60, FakeLlmClient(), "fake")
    assert [(symbol, gran) for symbol, gran, *_ in report.pair_metrics] == [("AAA", 60), ("BBB", 120)]
    assert report.old_team.signals == sum(row[2].signals for row in report.pair_metrics)
    trades = sum(row[2].trades for row in report.pair_metrics)
    wins = sum(row[2].wins for row in report.pair_metrics)
    assert report.old_team.win_rate == pytest.approx(wins / trades)
    assert [(s, g) for s, g, _ in report.omitted_pairs] == [("SHORT", 60)]
    assert {row.symbol for row in report.agent_groups} == {"AAA", "BBB"}
    assert all(row.eligible >= row.correct >= 0 and row.accuracy == pytest.approx(row.correct / row.eligible)
               for row in report.agent_groups if row.eligible)
    before = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
              for table in ("signals", "votes", "decisions", "orders", "journal")}
    again = backtest.run_multi(0, 10000, 1.9, 60, FakeLlmClient(), "fake")
    assert again.pair_metrics == report.pair_metrics
    assert again.agent_groups == report.agent_groups
    assert before == {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                      for table in before}
    conn.close()


def test_banco_sem_par_elegivel_falha_claramente(tmp_path):
    db = tmp_path / "vazio.sqlite"
    conn = make_db(db, [make_candles("SHORT", 60, 2)])
    conn.close()
    with pytest.raises(ValueError, match="nenhum par.*SHORT/60s"):
        TeamComparisonBacktest(str(db)).run_multi(0, 180, 1.9, 60, FakeLlmClient(), "fake")
