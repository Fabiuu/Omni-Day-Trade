import json
import sqlite3

import pytest

from engine.agents import scoreboard as scoreboard_module
from engine.agents.scoreboard import Scoreboard
from engine.api import main
from engine.models import Regime
from engine.storage.db import SCHEMA_PATH


NOW = 2_000_000_000


@pytest.fixture
def db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    monkeypatch.setattr(scoreboard_module.time, "time", lambda: NOW)
    monkeypatch.setattr(main, "_db", lambda: conn)
    yield conn
    conn.close()


def trade(db, agent, regime="trend", approve=True, status="won", won=True,
          contract=1, close=NOW - 100, old_dates=True, result=True):
    epoch = 1 if old_dates else NOW - 10
    signal = db.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',?,?, '{}')",
        (epoch, regime),
    ).lastrowid
    db.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,1,'fixture')",
               (signal, agent, int(approve)))
    decision = db.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,60,1,1,'[]')",
                          (signal,)).lastrowid
    db.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,1,1,60,?)",
               (decision, contract, status))
    if result:
        payload = {"contract_id": contract, "won": won}
        if close is not None:
            payload["epoch_close"] = close
        db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)", (json.dumps(payload),))
    return contract


def test_windows_use_result_epoch_close_and_latest_contract_event(db):
    trade(db, "a", contract=1, close=NOW - 7 * 86400, approve=False)  # limite inclusivo
    trade(db, "a", contract=2, close=NOW - 8 * 86400)
    trade(db, "a", contract=3, close=NOW - 20 * 86400, approve=False)
    trade(db, "a", contract=4, close=NOW - 40 * 86400)
    trade(db, "a", contract=5, close=None)
    trade(db, "a", contract=6, close=NOW + 1)  # instante atual e futuro são exclusivos
    trade(db, "a", contract=7, close=NOW - 2 * 86400)
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(2,'result',?)",
               (json.dumps({"contract_id": 7, "won": False, "epoch_close": NOW - 2 * 86400}),))
    trade(db, "a", contract=8, close=NOW - 2 * 86400)
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(2,'result',?)",
               (json.dumps({"contract_id": 8, "won": "yes", "epoch_close": NOW - 2 * 86400}),))
    trade(db, "a", contract=9, close=NOW - 2 * 86400, status="lost", won=True)
    trade(db, "a", contract=10, close=NOW - 2 * 86400)
    db.commit()

    board = Scoreboard(db)
    assert board.accuracy_stats_window("a", Regime.TREND, 7) == (2, 1, .5)
    assert board.accuracy_stats_window("a", Regime.TREND, 30) == (4, 2, .5)


def test_windows_isolate_agent_regime_and_ignore_unproven_votes(db):
    trade(db, "a", contract=1, close=NOW - 100)
    trade(db, "b", contract=2, close=NOW - 100)
    trade(db, "a", regime="sideways", contract=3, close=NOW - 100)
    trade(db, "a", contract=4, result=False)
    trade(db, "a", contract=5, status="lost", won=True, close=NOW - 100)
    board = Scoreboard(db)
    assert board.accuracy_stats_window("a", Regime.TREND, 7) == (1, 1, 1.0)
    assert board.accuracy_stats_window("b", Regime.TREND, 7) == (1, 1, 1.0)
    assert board.accuracy_stats_window("a", Regime.SIDEWAYS, 7) == (1, 1, 1.0)
    assert board.accuracy_stats_window("missing", Regime.TREND, 7) == (0, 0, 0.0)
    for value in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            board.accuracy_stats_window("a", Regime.TREND, value)


def test_api_exposes_windows_read_only_and_keeps_accumulated_weight(db):
    trade(db, "a", contract=1, close=NOW - 2 * 86400)
    trade(db, "a", contract=2, close=NOW - 20 * 86400, approve=False, won=True)
    db.commit()
    board = Scoreboard(db)
    before = (board.accuracy_stats("a", Regime.TREND), board.weight("a", Regime.TREND))
    count = db.execute("SELECT COUNT(*) FROM journal").fetchone()[0]

    filtered = main.agents_accuracy(regime="trend", agent_name="a", view="legacy")["agents"]
    assert len(filtered) == 1
    assert filtered[0]["acuracia_7d"] == 1.0
    assert filtered[0]["acuracia_30d"] == .5
    assert {"eligible", "correct", "accuracy", "weight", "state"} <= filtered[0].keys()
    empty = main.agents_accuracy(agent_name="new", view="legacy")["agents"]
    assert all(item["acuracia_7d"] == item["acuracia_30d"] == 0.0 for item in empty)
    assert (board.accuracy_stats("a", Regime.TREND), board.weight("a", Regime.TREND)) == before
    assert db.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == count
