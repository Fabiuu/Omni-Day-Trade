import copy
import pytest

from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from test_10_orquestrador import setup_db, CANDLE_NOW


class ShadowSpy:
    """Captures context passed to shadow agents."""
    def __init__(self):
        self.seen = []

    async def analyze(self, candidate, context):
        self.seen.append(copy.deepcopy(context))
        return Vote(self.name, False, 0.0, "shadow")


ShadowSpy.name = "shadow"
ShadowSpy.shadow = True


def _insert_candles(conn, symbol, granularity, base_epoch, count, price_fn):
    """Insert candles with given granularity and price function."""
    for i in range(count):
        epoch = base_epoch + i * granularity
        close = price_fn(i)
        conn.execute(
            "INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
            (symbol, granularity, epoch, close - 0.01, close + 0.02, close - 0.02, close)
        )
    conn.commit()


@pytest.mark.asyncio
async def test_300_candles_do_not_contaminate_60_context(tmp_path):
    """Same symbol with 300s candles (absurd prices) should not affect 60s agent context."""
    conn = setup_db(tmp_path / "gran60.sqlite")
    # Baseline: only 60s candles (80 rows from setup_db)
    o_base = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                          agents=[ShadowSpy()], payout_provider=lambda s: 0.9, clock=CANDLE_NOW)
    await o_base.run_cycle()
    base_ctx = o_base.agents[0].seen[0]

    # Now add 300s candles with absurd prices (1000x)
    _insert_candles(conn, "R_100", 300, 1_800_000_000, 50, lambda i: 100_000 + i * 1000)
    conn.commit()

    spy = ShadowSpy()
    o_mixed = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                           agents=[spy], payout_provider=lambda s: 0.9, clock=CANDLE_NOW)
    await o_mixed.run_cycle()
    mixed_ctx = spy.seen[0]

    # Context close/returns/indicators should match baseline (60s only)
    assert mixed_ctx["close"] == base_ctx["close"]
    assert mixed_ctx["returns"] == base_ctx["returns"]
    assert mixed_ctx["indicators"] == base_ctx["indicators"]
    assert mixed_ctx["granularity_s"] == 60
    conn.close()


@pytest.mark.asyncio
async def test_only_300_candles_skips_before_snapshot_agents(tmp_path):
    """Only 300s candles (80 rows) should skip signal/snapshot/agents entirely."""
    conn = setup_db(tmp_path / "only300.sqlite")
    # Remove the 60s candles from setup_db
    conn.execute("DELETE FROM candles WHERE symbol='R_100' AND granularity_s=60")
    # Insert only 300s candles (80 rows, enough to expose an unfiltered query)
    _insert_candles(conn, "R_100", 300, 1_800_000_000, 80, lambda i: 100 + i * 0.1)
    conn.commit()

    spy = ShadowSpy()
    o = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                     agents=[spy], payout_provider=lambda s: 0.9, clock=CANDLE_NOW)
    await o.run_cycle()

    # No signal, no votes, no decision, no agent context captured
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 0
    assert len(spy.seen) == 0
    conn.close()


@pytest.mark.asyncio
async def test_shared_epoch_no_duplicate_or_300_in_context(tmp_path):
    """Shared epochs between 60s and 300s: no duplicate epochs, no 300s data in context."""
    conn = setup_db(tmp_path / "shared.sqlite")
    # setup_db already has 60s candles at epochs 1_800_000_000 + i*60 for i=0..79
    # Add 300s candles at SAME epochs (every 5th 60s candle aligns)
    _insert_candles(conn, "R_100", 300, 1_800_000_000, 20, lambda i: 999 + i * 10)
    conn.commit()

    spy = ShadowSpy()
    o = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                     agents=[spy], payout_provider=lambda s: 0.9, clock=CANDLE_NOW)
    await o.run_cycle()

    ctx = spy.seen[0]
    # Context should be based on 60s candles only
    assert ctx["granularity_s"] == 60
    # Returns length should match 60s data (up to 120 returns from last 121 candles)
    # setup_db has 80 candles -> 79 returns max, but limited to 120
    assert len(ctx["returns"]) <= 79
    # Close should be from last 60s candle (not 300s)
    last_60_close = 100 + 79 * 0.01
    assert ctx["close"] == last_60_close
    # No 300s price contamination in indicators
    assert max(abs(x) for x in ctx["returns"]) < .01
    conn.close()
