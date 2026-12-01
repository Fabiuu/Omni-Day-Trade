import sqlite3

import pytest

from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.llm import FakeLlmClient, HttpLlmClient, QuotaExceeded
from engine.agents.scoreboard import Scoreboard
from engine.models import Candidate, Direction, Regime, SignalSet


def candidate():
    return Candidate(SignalSet("R_100", 1), Direction.CALL, 0.9, 120)


@pytest.mark.asyncio
async def test_debaters_return_valid_votes_and_invalid_json_is_neutral():
    context = {"symbol": "R_100", "direction": "CALL", "payout": 0.9,
               "duration_s": 120, "regime": "trend", "indicators": {}}
    yes = FakeLlmClient()
    favor = await FavorAgent(yes, "test").analyze(candidate(), context)
    contra = await ContraAgent(yes, "test").analyze(candidate(), context)
    assert favor.approve and contra.approve
    assert favor.agent_name == "favor" and contra.agent_name == "contra"
    invalid = await FavorAgent(FakeLlmClient("não é JSON"), "test").analyze(candidate(), context)
    assert (invalid.approve, invalid.confidence, invalid.rationale) == (False, 0.0, "resposta inválida da IA")


def test_scoreboard_tracks_wins_and_losses_per_regime():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE agent_scores (agent_name TEXT, regime TEXT, wins INTEGER DEFAULT 0, losses INTEGER DEFAULT 0, PRIMARY KEY(agent_name, regime))")
    board = Scoreboard(conn)
    # Tarefa 16: o peso vem somente de evidência comprovada (voto + ordem +
    # resultado no journal). Sem essa evidência, o peso é o neutro mínimo e
    # record_outcome (agent_scores, só diagnóstico) não altera o peso.
    assert board.weight("favor", Regime.TREND) == 0.1
    board.record_outcome("favor", Regime.TREND, True)
    assert board.weight("favor", Regime.TREND) == 0.1
    board.record_outcome("favor", Regime.TREND, False)
    assert board.weight("favor", Regime.TREND) == 0.1
    assert board.weight("favor", Regime.SIDEWAYS) == 0.1


@pytest.mark.asyncio
async def test_daily_quota_raises_without_calling_provider():
    client = HttpLlmClient(provider="openai", api_key="test", daily_call_limit=0)
    with pytest.raises(QuotaExceeded):
        await client.complete("system", "user", "model")
