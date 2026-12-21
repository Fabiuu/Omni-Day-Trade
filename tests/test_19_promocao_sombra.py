import json

from engine.agents.scoreboard import Scoreboard
from engine.models import Regime
from engine.storage.db import connect, log_journal


def evidence(conn, name="shadow:analyst", regime="trend", count=30, correct=17):
    offset = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    for index in range(count):
        sequence = offset + index
        conn.execute("INSERT INTO signals (symbol, epoch, regime, indicators) VALUES (?,?,?,?)",
                     ("R_100", sequence, regime, "{}"))
        signal_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (?,?,?,?,?)",
                     (signal_id, name, int(index < correct), .9, "fixture"))
        conn.execute("INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons) VALUES (?,?,?,?,?,?,?)",
                     (signal_id, "CALL", .9, 120, 1, 0, "[]"))
        decision_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        contract_id = 1000 + sequence
        conn.execute("INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open, duration_s, status) VALUES (?,?,?,?,?,?)",
                     (decision_id, contract_id, 1, sequence, 120, "won"))
        log_journal(conn, "result", {"contract_id": contract_id, "won": True})
    conn.commit()


def test_promotion_threshold_hysteresis_and_persistence(tmp_path):
    conn = connect(str(tmp_path / "db.sqlite"))
    board = Scoreboard(conn)
    assert board.is_active("shadow:analyst", Regime.TREND) is False
    evidence(conn, count=29, correct=29)
    assert not board.is_active("shadow:analyst", Regime.TREND)
    evidence(conn, count=1, correct=1)
    assert board.is_active("shadow:analyst", Regime.TREND)
    events = conn.execute("SELECT kind,payload FROM journal WHERE kind='promotion'").fetchall()
    assert len(events) == 1
    payload = json.loads(events[0]["payload"])
    assert isinstance(payload.pop("_mono_ns"), int)  # issue 432
    assert payload == {"agent_name": "shadow:analyst", "regime": "trend",
                       "eligible": 30, "correct": 30, "accuracy": 1.0}
    status = Scoreboard(conn).promotion_status("shadow:analyst", Regime.TREND)
    assert set(status) == {"agent_name", "regime", "active", "eligible", "correct", "accuracy"}
    assert status["active"] and status["eligible"] == 30


def test_exact_boundaries_and_demote_once(tmp_path):
    conn = connect(str(tmp_path / "db.sqlite"))
    board = Scoreboard(conn)
    evidence(conn, count=30, correct=17)
    assert board.is_active("shadow:analyst", Regime.TREND)  # 17/30 >= .55
    # Add 4 comprovados incorretos: acurácia 0.50 preserva o estado.
    evidence(conn, count=4, correct=0)
    assert board.is_active("shadow:analyst", Regime.TREND)
    # Mais um voto incorreto derruba abaixo de .50.
    evidence(conn, count=1, correct=0)
    assert not board.is_active("shadow:analyst", Regime.TREND)
    assert not board.is_active("shadow:analyst", Regime.TREND)
    assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind='demotion'").fetchone()[0] == 1


def test_status_isolated_and_malformed_events_ignored(tmp_path):
    conn = connect(str(tmp_path / "db.sqlite"))
    log_journal(conn, "promotion", {"agent_name": "a", "regime": "trend"})
    log_journal(conn, "promotion", {"agent_name": "broken"})
    log_journal(conn, "demotion", ["bad"])
    board = Scoreboard(conn)
    assert board.promotion_status("a", Regime.TREND)["active"]
    assert not board.promotion_status("a", Regime.SIDEWAYS)["active"]
    assert not board.promotion_status("b", Regime.TREND)["active"]
    assert board.accuracy_stats("a", Regime.TREND) == (0, 0, 0.0)
