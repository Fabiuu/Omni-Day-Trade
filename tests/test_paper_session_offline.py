#!/usr/bin/env python3
"""Testes offline para o runner de sessão paper trading.

Usa dados sintéticos/gravados para testar a lógica completa sem rede.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.jobs.paper_cycle import PaperCycle
from engine.agents.paper_reconciler import reconcile_many, PaperPosition
from engine.models import Vote, Tick
from engine.storage import db
from engine.agents.memory import AgentMemoryStore


def create_test_db_with_ticks():
    """Cria banco de teste com ticks sintéticos para R_100."""
    conn = sqlite3.connect(":memory:")
    # Tabela ticks (do schema.sql)
    conn.execute(
        "CREATE TABLE ticks (symbol TEXT NOT NULL, epoch INTEGER NOT NULL,"
        " quote REAL NOT NULL, pip_size REAL, received_ms INTEGER NOT NULL,"
        " PRIMARY KEY (symbol, epoch))")
    # Tabela paper_positions (criada por PaperCycle)
    conn.execute(
        "CREATE TABLE paper_positions ("
        " position_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, direction TEXT NOT NULL,"
        " payout REAL NOT NULL, decided_ts INTEGER NOT NULL, entry_ts INTEGER,"
        " entry_spot REAL, duration_s INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'awaiting_entry',"
        " exit_ts INTEGER, exit_spot REAL, outcome TEXT, latency_s INTEGER, recorded_ts INTEGER)")
    # Tabela agent_memory (schema real do memory.py)
    conn.execute(
        "CREATE TABLE agent_memory ("
        " signal_id TEXT PRIMARY KEY,"
        " symbol TEXT NOT NULL,"
        " direction TEXT NOT NULL,"
        " regime TEXT NOT NULL,"
        " vote_agent TEXT NOT NULL,"
        " vote_approve INTEGER NOT NULL,"
        " vote_confidence REAL NOT NULL,"
        " vote_rationale TEXT NOT NULL,"
        " transcript TEXT NOT NULL DEFAULT '[]',"
        " model TEXT NOT NULL DEFAULT '',"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " decided_ts INTEGER NOT NULL,"
        " outcome TEXT,"
        " resolved_ts INTEGER,"
        " lesson TEXT,"
        " created_at TEXT NOT NULL"
        ")")
    conn.execute(
        "CREATE TABLE journal ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,"
        " kind TEXT NOT NULL, payload TEXT NOT NULL)")
    return conn


def add_synthetic_ticks(conn, base_epoch: int, count: int, base_price: float = 100.0):
    """Adiciona ticks sintéticos ao banco com padrão que garante variação."""
    ticks = []
    for i in range(count):
        epoch = base_epoch + i
        # Padrão de preço que varia a cada tick (não periódicidade de 10)
        price = base_price + i * 0.001 + (i % 7) * 0.003
        ticks.append(Tick(
            symbol="R_100",
            epoch=epoch,
            quote=price,
            pip_size=0.01,
            received_ms=epoch * 1000,
        ))
    db.insert_ticks(conn, ticks)
    return ticks


def generate_session_report(summary: dict, symbol: str = "R_100", cycle_interval_s: int = 60) -> str:
    """Gera relatório textual da sessão (versão standalone para testes)."""
    from datetime import datetime, timezone
    
    start_dt = datetime.fromtimestamp(summary["start_ts"], tz=timezone.utc)
    end_dt = datetime.fromtimestamp(summary["end_ts"], tz=timezone.utc)
    duration_s = summary["end_ts"] - summary["start_ts"]

    lines = []
    lines.append("=" * 60)
    lines.append("RELATÓRIO DE SESSÃO PAPER TRADING — R_100 (PAPER/synthetic_proxy)")
    lines.append("=" * 60)
    lines.append("")
    lines.append(f"Período: {start_dt.strftime('%d/%m/%Y %H:%M:%S')} – "
                 f"{end_dt.strftime('%H:%M:%S')} UTC")
    lines.append(f"Duração: {duration_s}s ({duration_s/60:.1f} min)")
    lines.append(f"Símbolo: {symbol}")
    lines.append(f"Intervalo de ciclo: {cycle_interval_s}s")
    lines.append(f"Duração por operação: 60s")
    lines.append("")
    lines.append("-" * 60)
    lines.append("RESUMO AGREGADO")
    lines.append("-" * 60)
    lines.append(f"Ticks recebidos:     {summary['ticks_received']}")
    lines.append(f"Decisões registradas: {summary.get('decisions_made', 0)}")
    lines.append(f"Operações resolvidas: {summary['total_trades']}")
    lines.append(f"  Vitórias (WIN):     {summary['wins']}")
    lines.append(f"  Derrotas (LOSS):    {summary['losses']}")
    lines.append(f"  Empates (VOID):     {summary['voids']}")
    lines.append("")
    
    if summary['total_trades'] > 0:
        win_rate = summary['wins'] / summary['total_trades'] * 100
        lines.append(f"Taxa de acerto:      {win_rate:.1f}%")
    
    lines.append(f"P&L Paper (payout pts): {summary['total_pnl']:+.2f}")
    lines.append("")
    
    lines.append("-" * 60)
    lines.append("DETALHE DAS OPERAÇÕES")
    lines.append("-" * 60)
    
    if not summary["trades"]:
        lines.append("Nenhuma operação resolvida no período.")
    else:
        for i, t in enumerate(summary["trades"], 1):
            entry_dt = datetime.fromtimestamp(t["entry_ts"], tz=timezone.utc)
            exit_dt = datetime.fromtimestamp(t["exit_ts"], tz=timezone.utc)
            pnl_str = f"{t['payout']:+.2f}"
            lines.append(
                f"{i:2d}. {t['signal_id']} | "
                f"Entrada: {entry_dt.strftime('%H:%M:%S')} | "
                f"Saída: {exit_dt.strftime('%H:%M:%S')} | "
                f"{t['outcome'].upper():5s} | "
                f"Lat: {t['latency_s']}s | "
                f"P&L: {pnl_str}"
            )
    
    lines.append("")
    lines.append("-" * 60)
    lines.append("NOTAS")
    lines.append("-" * 60)
    lines.append("• Sessão em modo PAPER/synthetic_proxy (simulação por preço, proxy=True, calibrated=False)")
    lines.append("• Stream público da Deriv (wss://ws.derivws.com), sem token, sem authorize (conta virtual)")
    lines.append("• Ciclo paper: engine.jobs.paper_cycle.PaperCycle + paper_reconciler")
    lines.append("• Payout assumido: 0.95 (95%) para R_100 rise/fall")
    lines.append("• Decisões simuladas alternadas CALL/PUT para demonstração (synthetic_proxy)")
    lines.append("• Em produção, decisões viriam do orquestrador com agentes de IA (não synthetic_proxy)")
    lines.append("")
    lines.append("=" * 60)
    lines.append(f"Gerado em: {datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M:%S')} UTC")
    lines.append("=" * 60)
    
    return "\n".join(lines)


def test_paper_session_full_cycle():
    """Testa ciclo completo de sessão paper com dados sintéticos."""
    conn = create_test_db_with_ticks()
    memory_store = AgentMemoryStore(conn)
    clock_value = [1_700_000_400]
    cycle = PaperCycle(conn, clock=lambda: clock_value[0])
    
    base_ts = 1_700_000_000
    
    add_synthetic_ticks(conn, base_ts, 500, 100.0)
    
    decisions = [
        ("sig_001", "CALL", base_ts + 10),
        ("sig_002", "PUT", base_ts + 30),
        ("sig_003", "CALL", base_ts + 50),
    ]
    
    for signal_id, direction, decided_ts in decisions:
        votes = [
            Vote(agent_name="favor", approve=True, confidence=0.8, rationale="trend"),
            Vote(agent_name="contra", approve=False, confidence=0.6, rationale="exhaustion"),
        ]
        recorded = cycle.record_decision(
            signal_id=signal_id,
            symbol="R_100",
            direction=direction,
            regime="trend",
            duration_s=60,
            payout=0.95,
            votes=votes,
            decided_ts=decided_ts,
        )
        assert recorded is True
    
    outcomes1 = cycle.on_new_prices()
    assert isinstance(outcomes1, list)
    
    statuses = conn.execute("SELECT position_id, status FROM paper_positions").fetchall()
    print(f"Status após on_new_prices: {statuses}")
    
    for pos_id, status in statuses:
        assert status in ("resolved", "pending"), f"Status inesperado: {status}"
    
    mem_count = conn.execute("SELECT COUNT(*) FROM agent_memory").fetchone()[0]
    assert mem_count == 6
    
    print("✓ Test paper session full cycle passed")


def test_paper_reconciler_with_synthetic_data():
    """Testa o reconciliador com dados sintéticos controlados."""
    positions = [
        PaperPosition("pos1", "R_100", "CALL", 1000, 100.0, 60),
        PaperPosition("pos2", "R_100", "PUT", 1000, 100.0, 60),
    ]
    
    def spot_at(symbol: str, earliest: int, latest: int):
        if earliest <= 1060 <= latest:
            return (1060, 100.5)
        return None
    
    outcomes, pending = reconcile_many(positions, spot_at, tolerance_s=5)
    
    assert len(outcomes) == 2
    assert len(pending) == 0
    assert outcomes[0].outcome == "win"
    assert outcomes[1].outcome == "loss"
    assert outcomes[0].latency_s == 0
    assert outcomes[1].latency_s == 0
    
    print("✓ Test paper reconciler with synthetic data passed")


def test_session_report_generation():
    """Testa geração de relatório de sessão (standalone)."""
    summary = {
        "trades": [
            {
                "signal_id": "sig_001",
                "direction": "CALL",
                "entry_ts": 1005,
                "exit_ts": 1065,
                "outcome": "win",
                "latency_s": 0,
                "payout": 0.95,
            },
            {
                "signal_id": "sig_002",
                "direction": "PUT",
                "entry_ts": 1025,
                "exit_ts": 1085,
                "outcome": "loss",
                "latency_s": 1,
                "payout": -1.0,
            },
            {
                "signal_id": "sig_003",
                "direction": "CALL",
                "entry_ts": 1045,
                "exit_ts": 1105,
                "outcome": "void",
                "latency_s": 0,
                "payout": 0.0,
            },
        ],
        "total_trades": 3,
        "wins": 1,
        "losses": 1,
        "voids": 1,
        "total_pnl": -0.05,
        "start_ts": 1000,
        "end_ts": 1600,
        "ticks_received": 600,
        "decisions_made": 3,
    }
    
    report = generate_session_report(summary)
    
    assert "RELATÓRIO DE SESSÃO PAPER TRADING" in report
    assert "R_100" in report
    assert "WIN" in report
    assert "LOSS" in report
    assert "VOID" in report
    assert "P&L Paper" in report
    assert "símbolo" in report.lower() or "Símbolo" in report
    
    print("✓ Test session report generation passed")
    print("\n--- Sample Report ---")
    print(report[:500])
    print("...")


def test_paper_cycle_entry_timing():
    """Testa que entrada é o primeiro tick ESTRITAMENTE posterior à decisão."""
    conn = create_test_db_with_ticks()
    memory_store = AgentMemoryStore(conn)
    cycle = PaperCycle(conn)
    
    base_ts = 1_700_000_000
    
    add_synthetic_ticks(conn, base_ts - 1, 5, 100.0)
    
    votes = [Vote(agent_name="test", approve=True, confidence=0.8, rationale="test")]
    cycle.record_decision(
        signal_id="timing_test",
        symbol="R_100",
        direction="CALL",
        regime="trend",
        duration_s=60,
        payout=0.95,
        votes=votes,
        decided_ts=base_ts,
    )
    
    cycle.on_new_prices()
    
    row = conn.execute("SELECT entry_ts, entry_spot FROM paper_positions").fetchone()
    assert row[0] == base_ts + 1
    assert row[1] > 100.0
    
    print("✓ Test paper cycle entry timing passed")


def test_multiple_sessions_isolation():
    """Testa que múltiplas sessões não interferem (banco isolado)."""
    conn1 = create_test_db_with_ticks()
    memory_store1 = AgentMemoryStore(conn1)
    cycle1 = PaperCycle(conn1)
    add_synthetic_ticks(conn1, 1_000_000_000, 100, 100.0)
    
    votes = [Vote(agent_name="a", approve=True, confidence=0.8, rationale="x")]
    cycle1.record_decision(
        signal_id="s1", symbol="R_100", direction="CALL", regime="trend",
        duration_s=60, payout=0.95, votes=votes, decided_ts=1_000_000_010
    )
    
    conn2 = create_test_db_with_ticks()
    memory_store2 = AgentMemoryStore(conn2)
    cycle2 = PaperCycle(conn2)
    add_synthetic_ticks(conn2, 2_000_000_000, 100, 200.0)
    cycle2.record_decision(
        signal_id="s2", symbol="R_100", direction="PUT", regime="trend",
        duration_s=60, payout=0.90, votes=votes, decided_ts=2_000_000_010
    )
    
    count1 = conn1.execute("SELECT COUNT(*) FROM paper_positions").fetchone()[0]
    count2 = conn2.execute("SELECT COUNT(*) FROM paper_positions").fetchone()[0]
    assert count1 == 1
    assert count2 == 1
    
    pos1 = conn1.execute("SELECT symbol, direction FROM paper_positions").fetchone()
    pos2 = conn2.execute("SELECT symbol, direction FROM paper_positions").fetchone()
    assert pos1 == ("R_100", "CALL")
    assert pos2 == ("R_100", "PUT")
    
    print("✓ Test multiple sessions isolation passed")


def test_paper_cycle_scorecard():
    """Testa scorecard do paper cycle com dados sintéticos."""
    conn = create_test_db_with_ticks()
    memory_store = AgentMemoryStore(conn)
    clock_value = [1_700_000_400]
    cycle = PaperCycle(conn, clock=lambda: clock_value[0])
    
    base_ts = 1_700_000_000
    add_synthetic_ticks(conn, base_ts, 500, 100.0)
    
    for i in range(5):
        signal_id = f"score_{i}"
        decided_ts = base_ts + 10 + i * 20
        votes = [
            Vote(agent_name="favor", approve=True, confidence=0.8, rationale="trend"),
            Vote(agent_name="contra", approve=False, confidence=0.6, rationale="exhaustion"),
        ]
        cycle.record_decision(
            signal_id=signal_id,
            symbol="R_100",
            direction="CALL",
            regime="trend",
            duration_s=60,
            payout=0.95,
            votes=votes,
            decided_ts=decided_ts,
        )
    
    cycle.on_new_prices()
    
    pos_outcomes = conn.execute("SELECT position_id, outcome FROM paper_positions").fetchall()
    print(f"Position outcomes: {pos_outcomes}")
    
    scored = cycle.scored_decisions()
    print(f"Scored decisions: {len(scored)}")
    
    scores = cycle.scorecard()
    favor_score = next((s for s in scores if s.agent == "favor"), None)
    contra_score = next((s for s in scores if s.agent == "contra"), None)
    
    assert favor_score is not None
    print(f"Favor: n={favor_score.n}, win_rate={favor_score.win_rate}")
    print(f"Contra: n={contra_score.n if contra_score else 0}")
    
    print("✓ Test paper cycle scorecard passed")


if __name__ == "__main__":
    print("Running offline paper session tests...\n")
    
    test_paper_reconciler_with_synthetic_data()
    test_paper_cycle_entry_timing()
    test_paper_session_full_cycle()
    test_multiple_sessions_isolation()
    test_paper_cycle_scorecard()
    test_session_report_generation()
    
    print("\n✅ All offline tests passed!")
