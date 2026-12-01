import json
import pytest

from engine.orchestrator import Orchestrator
from engine.models import Mode
from tests.test_10_orquestrador import setup_db, CANDLE_NOW, FakeAgent


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol,expected_asset_class", [
    ("R_100", "synthetic_index"),
    ("frxEURUSD", "forex"),
])
async def test_memory_scope_asset_class_persisted(tmp_path, monkeypatch, symbol, expected_asset_class):
    import engine.orchestrator as orch_module

    # Monkeypatch get_default_symbols ONLY for this test
    monkeypatch.setattr(
        orch_module, "get_default_symbols",
        lambda _: frozenset({"R_100", "frxEURUSD"})
    )

    conn = setup_db(tmp_path / "scope.sqlite")
    # Rewrite symbols in candles and stats_regime_hour to the test symbol
    conn.execute("UPDATE candles SET symbol=?", (symbol,))
    conn.execute("UPDATE stats_regime_hour SET symbol=?", (symbol,))
    conn.commit()

    orchestrator = Orchestrator(
        Mode.OBSERVE,
        conn=conn,
        symbols=[symbol],
        agents=[FakeAgent()],
        payout_provider=lambda s: 0.9,
        clock=CANDLE_NOW,
        memory_cross_account=True,
    )
    await orchestrator.run_cycle()
    assert orchestrator.scoreboard.scope.asset_class == expected_asset_class
    assert orchestrator.scoreboard.scope.symbol == symbol

    # Verify decision_snapshots persisted with correct scope asset_class
    rows = conn.execute("SELECT scope_key FROM decision_snapshots").fetchall()
    assert len(rows) >= 1, "at least one decision_snapshot persisted"
    for row in rows:
        scope = json.loads(row[0])
        assert scope["asset_class"] == expected_asset_class, f"expected {expected_asset_class}, got {scope['asset_class']}"
        assert scope["symbol"] == symbol

    # No orders should be placed in OBSERVE mode
    orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    assert orders == 0
