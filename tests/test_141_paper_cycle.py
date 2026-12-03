"""Tarefa 141: ciclo paper por preço (orquestrador -> posição -> memória proxy -> scorecard)."""
import json
import sqlite3

import pytest

from engine.jobs.paper_cycle import PaperCycle, PROVENANCE
from engine.models import Vote


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE ticks (symbol TEXT NOT NULL, epoch INTEGER NOT NULL,"
        " quote REAL NOT NULL, pip_size REAL, received_ms INTEGER NOT NULL,"
        " PRIMARY KEY (symbol, epoch))")
    return conn


def _votes():
    return [
        Vote(agent_name="favor", approve=True, confidence=0.9, rationale="tendência"),
        Vote(agent_name="contra", approve=False, confidence=0.7, rationale="exaustão"),
    ]


def _record(cycle, sid="101", decided_ts=1_000, payout=1.9):
    return cycle.record_decision(
        signal_id=sid, symbol="R_100", direction="CALL", regime="trend",
        duration_s=60, payout=payout, votes=_votes(), decided_ts=decided_ts)


def _add_tick(conn, epoch, quote=100.5):
    conn.execute("INSERT INTO ticks (symbol, epoch, quote, received_ms)"
                 " VALUES ('R_100', ?, ?, ?)", (epoch, quote, epoch * 1000))


def test_record_creates_awaiting_entry_position_and_scoped_memory_rows():
    cycle = PaperCycle(_conn())
    assert _record(cycle) is True
    pos = cycle.conn.execute("SELECT status, entry_ts, payout, decided_ts"
                             " FROM paper_positions").fetchone()
    assert pos[0] == "awaiting_entry" and pos[1] is None
    assert pos[2] == 1.9 and pos[3] == 1_000
    rows = cycle.conn.execute(
        "SELECT signal_id, scope FROM agent_memory ORDER BY signal_id").fetchall()
    assert [r[0] for r in rows] == ["101#contra", "101#favor"]
    scope = json.loads(rows[0][1])
    assert scope["provenance_class"] == PROVENANCE
    assert scope["environment"] == "paper" and scope["duration_s"] == 60
    assert isinstance(scope["registered_ts"], int) and scope["registered_ts"] > 0


def test_record_is_idempotent():
    cycle = PaperCycle(_conn())
    assert _record(cycle) is True
    assert _record(cycle) is False
    assert cycle.conn.execute("SELECT COUNT(*) FROM agent_memory").fetchone()[0] == 2


def test_invalid_inputs_rejected():
    cycle = PaperCycle(_conn())
    with pytest.raises(ValueError):
        cycle.record_decision(signal_id="x", symbol="R_100", direction="UP",
                              regime="trend", duration_s=60, payout=1.9, votes=[])
    with pytest.raises(ValueError):
        cycle.record_decision(signal_id="x", symbol="R_100", direction="CALL",
                              regime="trend", duration_s=0, payout=0.9, votes=[])
    with pytest.raises(ValueError):
        cycle.record_decision(signal_id="x", symbol="R_100", direction="CALL",
                              regime="trend", duration_s=60, payout=0.0, votes=[])


def test_entry_is_first_tick_strictly_after_decision():
    # tick ANTES/NO instante da decisão nunca vira entrada (decisão não finge
    # existir antes de existir)
    conn = _conn()
    _add_tick(conn, 999, 50.0)
    _add_tick(conn, 1_000, 60.0)   # mesmo instante da decisão: ignorado
    _add_tick(conn, 1_005, 100.0)  # primeiro posterior: entrada
    cycle = PaperCycle(conn)
    _record(cycle)
    cycle.on_new_prices()
    row = conn.execute("SELECT entry_ts, entry_spot FROM paper_positions").fetchone()
    assert row == (1_005, 100.0)


def test_on_new_prices_resolves_and_marks_all_agent_rows():
    conn = _conn()
    _add_tick(conn, 1_005, 100.0)   # entrada
    _add_tick(conn, 1_065, 100.5)   # vencimento (1005+60), 0s de latência
    cycle = PaperCycle(conn)
    _record(cycle)
    outcomes = cycle.on_new_prices()
    assert len(outcomes) == 1 and outcomes[0].outcome == "win"
    assert outcomes[0].latency_s == 0
    assert outcomes[0].proxy is True and outcomes[0].calibrated is False
    assert conn.execute("SELECT status, outcome FROM paper_positions").fetchone() == ("resolved", "win")
    marked = conn.execute(
        "SELECT COUNT(*) FROM agent_memory WHERE outcome='win' AND resolved_ts=1065").fetchone()[0]
    assert marked == 2  # ambos os votos marcados


def test_on_new_prices_keeps_pending_without_price():
    cycle = PaperCycle(_conn())
    _record(cycle)
    assert cycle.on_new_prices() == []
    # sem tick algum: nem a entrada aconteceu
    assert cycle.conn.execute("SELECT status FROM paper_positions").fetchone()[0] == "awaiting_entry"
    # com entrada mas sem tick de vencimento: segue pendente
    _add_tick(cycle.conn, 1_005, 100.0)
    assert cycle.on_new_prices() == []
    assert cycle.conn.execute("SELECT status FROM paper_positions").fetchone()[0] == "pending"


def test_void_outcome_does_not_touch_memory():
    conn = _conn()
    _add_tick(conn, 1_005, 100.0)
    _add_tick(conn, 1_065, 100.0)   # empate exato
    cycle = PaperCycle(conn)
    _record(cycle)
    [out] = cycle.on_new_prices()
    assert out.outcome == "void"
    assert conn.execute("SELECT COUNT(*) FROM agent_memory WHERE outcome IS NOT NULL").fetchone()[0] == 0


def test_scorecard_uses_real_payout_and_registered_ts():
    conn = _conn()
    for i in range(22):
        _add_tick(conn, 1_000 + i * 120 + 5, 100.0)   # entrada
        _add_tick(conn, 1_000 + i * 120 + 65, 100.5)  # vencimento
    cycle = PaperCycle(conn)
    for i in range(22):
        _record(cycle, sid=str(200 + i), decided_ts=1_000 + i * 120, payout=1.95)
    cycle.on_new_prices()
    decisions = cycle.scored_decisions()
    assert decisions and all(d.duration_s == 60 for d in decisions)
    assert all(d.payout == 1.95 for d in decisions)          # payout real TOTAL, não 1.9 inventado
    assert all(d.generated_ts != d.resolved_ts for d in decisions)  # registro real
    assert all(d.environment == "paper" and d.provenance == PROVENANCE for d in decisions)
    scores = cycle.scorecard()
    favor = next(s for s in scores if s.agent == "favor")
    assert favor.n == 22 and favor.win_rate == 1.0
    assert favor.mean_return == pytest.approx(0.95)


def test_memory_rows_never_settle_verified_scope():
    # linhas proxy não passam no gate de liquidação verificada (escopo confere
    # com o que memory_runtime exige: confirmed_demo_contract)
    cycle = PaperCycle(_conn())
    _record(cycle)
    scope = json.loads(cycle.conn.execute("SELECT scope FROM agent_memory").fetchone()[0])
    assert scope["provenance_class"] != "confirmed_demo_contract"


def test_settings_paper_cycle_flag_default_off(monkeypatch):
    pytest.importorskip("pydantic_settings")  # disponível no ambiente real/Codespace
    monkeypatch.delenv("ENABLE_PAPER_CYCLE", raising=False)
    from engine.config import Settings
    assert Settings().enable_paper_cycle is False
    monkeypatch.setenv("ENABLE_PAPER_CYCLE", "true")
    assert Settings().enable_paper_cycle is True


def test_late_resolution_is_not_backdated_and_latency_persisted():
    conn = _conn()
    clock = [1000]
    cycle = PaperCycle(conn, clock=lambda: clock[0])
    _record(cycle)
    _add_tick(conn, 1005, 100.0)
    _add_tick(conn, 1067, 101.0)
    assert cycle.on_new_prices() == []  # cannot read future ticks
    clock[0] = 2000
    cycle.on_new_prices()
    assert conn.execute("SELECT latency_s,recorded_ts FROM paper_positions").fetchone() == (2,2000)
    assert cycle.scorecard(as_of_ts=1500) == []
    assert all(d.generated_ts == 2000 for d in cycle.scored_decisions())

def test_stale_entry_tick_does_not_fill_a_new_position():
    conn = _conn()
    cycle = PaperCycle(conn, clock=lambda: 2000)
    _record(cycle)
    _add_tick(conn, 1100, 100.0)
    cycle.on_new_prices()
    assert conn.execute("SELECT status FROM paper_positions").fetchone()[0] == "awaiting_entry"
