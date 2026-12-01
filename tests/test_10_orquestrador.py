import math
from datetime import datetime, timezone

CANDLE_BASE = 1_800_000_000
CANDLE_NOW = datetime.fromtimestamp(CANDLE_BASE + 80 * 60, timezone.utc)

import pytest

from engine.agents.llm import QuotaExceeded
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from engine.storage.db import connect


class FakeAgent:
    name = "analyst"

    def __init__(self, quota=False):
        self.quota = quota

    async def analyze(self, candidate, context):
        if self.quota:
            raise QuotaExceeded("limite diário")
        return Vote(self.name, True, 0.95, "sinal consistente")


def setup_db(path, *, base_epoch=CANDLE_BASE):
    conn = connect(str(path))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute("INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
                     ("R_100", 60, base_epoch + index * 60, close - 0.05, close + 0.15, close - 0.1, close))
    conn.execute("INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES('R_100','trend',0,100,75)")
    conn.commit()
    return conn


@pytest.mark.asyncio
async def test_observe_cycle_persists_signal_votes_and_decision(tmp_path):
    conn = setup_db(tmp_path / "cycle.sqlite")
    orchestrator = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                                agents=[FakeAgent()], payout_provider=lambda symbol: 0.9, clock=CANDLE_NOW)
    await orchestrator.run_cycle()
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0] == 1
    decision = conn.execute("SELECT approved FROM decisions").fetchone()
    assert decision[0] == 1
    kinds = {row[0] for row in conn.execute("SELECT kind FROM journal")}
    assert {"signal", "vote", "decision"} <= kinds


@pytest.mark.asyncio
async def test_quota_exceeded_continues_numeric_only(tmp_path):
    conn = setup_db(tmp_path / "quota.sqlite")
    orchestrator = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                                agents=[FakeAgent(quota=True)], payout_provider=lambda symbol: 0.9, clock=CANDLE_NOW)
    await orchestrator.run_cycle()
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1
    assert any("numeric_only" in row[0] for row in conn.execute("SELECT payload FROM journal WHERE kind='quota_exceeded'"))
