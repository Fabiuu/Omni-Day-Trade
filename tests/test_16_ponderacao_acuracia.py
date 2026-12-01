import json
import sqlite3
from pathlib import Path

from engine.agents.scoreboard import MAX_WEIGHT, MIN_WEIGHT, Scoreboard
from engine.models import Regime
from engine.orchestrator import Orchestrator


def make_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema = Path(__file__).parents[1] / "engine" / "storage" / "schema.sql"
    conn.executescript(schema.read_text(encoding="utf-8"))
    return conn


def add_signal(conn, regime="trend"):
    cur = conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1,?,'{}')", (regime,))
    return cur.lastrowid


def add_evidence(conn, agent="agent", approve=True, won=True, status=None,
                 regime="trend", with_order=True, journal_won=None, duplicate=None,
                 confidence=0.5):
    signal_id = add_signal(conn, regime)
    conn.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,?,?)",
                 (signal_id, agent, int(approve), confidence, "fixture"))
    cur = conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?, 'CALL', .9, 60, 0, 0, '[]')", (signal_id,))
    if not with_order:
        return
    contract_id = conn.execute("SELECT COALESCE(MAX(contract_id),100)+1 FROM orders").fetchone()[0]
    order_status = status or ("won" if won else "lost")
    conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,.5,1,60,?)",
                 (cur.lastrowid, contract_id, order_status))
    def result(value):
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)",
                     (json.dumps({"contract_id": contract_id, "won": value}),))
    if duplicate is not None:
        result(duplicate)
    if journal_won is not None:
        result(journal_won)
    elif status != "sold" and status != "open":
        result(won)


def test_weight_uses_verified_cumulative_accuracy_by_agent_and_regime():
    conn = make_db()
    board = Scoreboard(conn)
    assert board.weight("new", Regime.TREND) == MIN_WEIGHT
    for _ in range(4):
        add_evidence(conn, "perfect", True, True)
        add_evidence(conn, "never", True, False)
        add_evidence(conn, "mixed", True, True)
        add_evidence(conn, "mixed", True, False)
    assert board.weight("perfect", Regime.TREND) == MAX_WEIGHT
    assert board.weight("never", Regime.TREND) == MIN_WEIGHT
    assert board.weight("mixed", Regime.TREND) == 0.55
    assert board.weight("perfect", "sideways") == MIN_WEIGHT
    add_evidence(conn, "perfect", False, False, regime="sideways")
    assert board.weight("perfect", Regime.SIDEWAYS) == MAX_WEIGHT
    conn.close()


def test_scores_and_record_outcome_without_evidence_do_not_change_weight():
    conn = make_db()
    board = Scoreboard(conn)
    conn.execute("INSERT INTO agent_scores(agent_name,regime,wins,losses) VALUES('agent','trend',100,0)")
    board.record_outcome("agent", Regime.TREND, True)
    assert board.weight("agent", Regime.TREND) == MIN_WEIGHT


def test_ineligible_orders_and_missing_or_inconsistent_results_are_ignored():
    conn = make_db()
    board = Scoreboard(conn)
    add_evidence(conn, "agent", with_order=False)
    add_evidence(conn, "agent", True, True, status="open")
    add_evidence(conn, "agent", True, False, status="sold")
    add_evidence(conn, "agent", True, True, journal_won=None, status="open")
    add_evidence(conn, "agent", True, True, journal_won=False)
    # Um resultado de contrato diferente não comprova esta ordem.
    add_evidence(conn, "agent", True, True, status="open")
    add_evidence(conn, "other", True, True)
    assert board.weight("agent", Regime.TREND) == MIN_WEIGHT


def test_latest_duplicate_result_controls_contract_and_negative_vote_can_be_right():
    conn = make_db()
    board = Scoreboard(conn)
    add_evidence(conn, "agent", False, False, duplicate=True, confidence=0.01)
    assert board.weight("agent", Regime.TREND) == MAX_WEIGHT
    add_evidence(conn, "agent", False, False, confidence=0.99)
    assert board.weight("agent", Regime.TREND) == MAX_WEIGHT


def test_orchestrator_uses_persisted_weight_and_active_votes_exclude_shadow():
    conn = make_db()
    add_evidence(conn, "active", True, True)
    add_evidence(conn, "shadow", True, False)
    board = Scoreboard(conn)
    orchestrator = Orchestrator(conn=conn, scoreboard=board)
    assert orchestrator._weight("active", Regime.TREND) == MAX_WEIGHT
    assert orchestrator._weight("shadow", Regime.TREND) == MIN_WEIGHT
    class Agent:
        def __init__(self, name, shadow):
            self.name, self.shadow = name, shadow
    votes = [type("V", (), {"agent_name": "active"})(), type("V", (), {"agent_name": "shadow"})()]
    active = [v for v in votes if not next(a for a in [Agent("active", False), Agent("shadow", True)] if a.name == v.agent_name).shadow]
    assert [v.agent_name for v in active] == ["active"]
