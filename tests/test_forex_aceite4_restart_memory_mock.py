"""Ensaio mock do aceite 4: processo para e reinicia; memoria recarrega identica pelo CAMINHO REAL do engine - trades JSON (conta=DEMO), fila shadow sqlite, recusas e stats do supervisor persistidos em snapshot JSON atomico (opt-in). Offline, sem rede."""

import sqlite3
from pathlib import Path
import pytest
from engine.storage.forex_operation_json import save_operation, load_operation, normalize_operation
from engine.jobs.forex_shadow_queue import ForexShadowQueue
from engine.storage.forex_shadow_json_export import export_shadow_operations
from test_forex_shadow_queue import ENTRY_MS, EXPIRY_MS, OPEN_ASOF_MS, _candles_for
from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.data.stream.core import TickValidator
from engine.data.stream.supervisor import StreamSupervisor, TransientDisconnect
from test_stream_supervisor import FakeClock, FakeConn, make_sup, tick, NOW as SNOW


def test_restart_trades_json_recarregam_identicos(tmp_path):
    destino = tmp_path / "json"
    op_win = dict(schema_version=1, operation_id="a4-win-1", conta="DEMO", symbol="frxEURUSD", direction="CALL", decided_at=ENTRY_MS, result="win", profit=0.85, confidence=None, provenance="hypothetical", code_hash="a"*40)
    op_pending = dict(schema_version=1, operation_id="a4-pend-1", conta="DEMO", symbol="frxEURUSD", direction="CALL", decided_at=ENTRY_MS, result="pending", profit=None, confidence=None, provenance="hypothetical", code_hash="a"*40)
    save_operation(destino, op_win)
    save_operation(destino, op_pending)
    win = load_operation(destino, conta="DEMO", operation_id="a4-win-1")
    pend = load_operation(destino, conta="DEMO", operation_id="a4-pend-1")
    assert win == normalize_operation(op_win) and pend == normalize_operation(op_pending)
    assert win["conta"] == "DEMO" and win["provenance"] == "hypothetical"
    assert not (destino / "REAL").exists()
    alterado = dict(op_win)
    alterado["profit"] = 1.0
    with pytest.raises(ValueError, match="operation_conflict"):
        save_operation(destino, alterado)


def test_restart_fila_shadow_sobrevive_ao_fechamento(tmp_path):
    db = tmp_path / "queue.sqlite"
    conn = sqlite3.connect(db)
    queue = ForexShadowQueue(conn)
    assert queue.enqueue(signal_id="a4-restart", pair="frxEURUSD", entry_ms=ENTRY_MS, team_side="CALL", team_reason=None, payout_total_config="1.85", code_hash="a"*40, open_asof_ms=OPEN_ASOF_MS) is True
    conn.close()
    conn = sqlite3.connect(db)
    queue = ForexShadowQueue(conn)  # RESTART 1
    assert len(queue.pending()) == 1
    queue.advance("frxEURUSD", EXPIRY_MS, _candles_for("frxEURUSD", "1.0", "1.1"))
    assert len(queue.outbox()) == 1
    destino = tmp_path / "json"
    primeiro = export_shadow_operations(queue, destino)
    bytes_antes = Path(primeiro["paths"][0]).read_bytes()
    conn.close()
    conn = sqlite3.connect(db)
    queue = ForexShadowQueue(conn)  # RESTART 2
    segundo = export_shadow_operations(queue, destino)
    assert segundo["paths"] == primeiro["paths"]
    assert Path(segundo["paths"][0]).read_bytes() == bytes_antes
    valor = load_operation(destino, conta="DEMO", operation_id=queue.outbox()[0]["event_id"] + ":team")
    assert valor["conta"] == "DEMO" and valor["result"] == "win" and valor["profit"] == pytest.approx(0.85) and valor["provenance"] == "hypothetical"
    conn.close()


def test_restart_recusas_recarregam_identicas(tmp_path):
    log = create_demo_refusal_log(enabled=True, persist_directory=str(tmp_path))
    log.record(reason="high_impact_news")
    log.record(reason="high_impact_news")
    assert (tmp_path / "DEMO" / "refusals.memory.json").is_file()
    reaberto = create_demo_refusal_log(enabled=True, persist_directory=str(tmp_path))
    assert reaberto.total() == 2 and reaberto.summary() == log.summary() and reaberto.authority == "none"
    assert create_demo_refusal_log(enabled=True).total() == 0


@pytest.mark.asyncio
async def test_restart_stats_supervisor_recarregam_identicos(tmp_path):
    clock = FakeClock()
    conn1 = FakeConn([tick(symbol="frxEURUSD", epoch=SNOW-1, req_id=1, sub="sub-1"), TransientDisconnect("rede_caiu")], clock=clock, auto_pong=True)
    conn2 = FakeConn([tick(symbol="frxEURUSD", epoch=SNOW-1, req_id=2, sub="sub-2")], clock=clock, auto_pong=True)
    sup, sleeps = make_sup([conn1, conn2], clock, heartbeat_s=30, first_data_timeout_s=5, stale_after_s=60, memory_directory=str(tmp_path))
    await sup.run(["frxEURUSD"], validator=TickValidator({"frxEURUSD"}), should_stop=lambda: sup.stats.get("went_live") is True)
    assert sup.stats["reconnects"] == 1 and sup.stats["frames"] >= 2 and sleeps == [5.0]
    assert (tmp_path / "DEMO" / "stream_stats.memory.json").is_file()
    esperado = {k: sup.stats[k] for k in ("frames", "rejected", "reconnects")}
    sup2 = StreamSupervisor(None, clock=lambda: 0, monotonic=lambda: 0, memory_directory=str(tmp_path))
    assert {k: sup2.stats[k] for k in ("frames", "rejected", "reconnects")} == esperado
    assert StreamSupervisor(None, clock=lambda: 0, monotonic=lambda: 0).stats == {"frames": 0, "rejected": 0, "reconnects": 0}
