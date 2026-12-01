import pytest

from engine.agents.base import ShadowAgent
from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.llm import FakeLlmClient
from engine.agents.synthesis import SynthesisAgent
from engine.agents.team import build_team
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from engine.storage.db import connect
from tests.test_10_orquestrador import setup_db


@pytest.mark.asyncio
async def test_synthesis_agent_parses_valid_and_invalid_json():
    candidate = object()
    context = {"symbol": "R_100", "direction": "CALL", "payout": .9,
               "duration_s": 120, "regime": "trend", "indicators": {},
               "votes": [{"agent": "favor", "approve": True,
                          "confidence": .8, "rationale": "bom"}]}
    client = FakeLlmClient()
    vote = await SynthesisAgent(client, "fake").analyze(candidate, context)
    assert vote == Vote("synthesis", True, .7, "dados favoráveis")
    assert "favor: sim (confiança 0.80): bom" in client.calls[0][1]

    invalid = await SynthesisAgent(FakeLlmClient("not json"), "fake").analyze(candidate, context)
    assert (invalid.approve, invalid.confidence) == (False, 0.0)


def test_build_team_order_and_shadow_agents():
    team = build_team(FakeLlmClient(), "fake")
    assert isinstance(team[0], FavorAgent)
    assert isinstance(team[1], ContraAgent)
    # Nova ordem com ContextScoreAnalyst (tarefa 36)
    assert [agent.name for agent in team] == [
        "favor", "contra", "shadow:analyst_technical", "shadow:analyst_volatility",
        "shadow:analyst_news", "shadow:entry_timer", "shadow:timemachine",
        "shadow:analyst_context_score", "shadow:synthesis",
    ]
    assert all(agent.shadow and agent.name.startswith("shadow:") for agent in team[2:])


@pytest.mark.asyncio
async def test_orchestrator_passes_previous_votes_to_next_agent(tmp_path):
    conn = setup_db(tmp_path / "synthesis.sqlite")

    class SpyAgent:
        name = "spy"

        async def analyze(self, candidate, context):
            assert context["votes"] == [{"agent": "first", "approve": True,
                                          "confidence": .8, "rationale": "ok"}]
            return Vote(self.name, True, .7, "viu voto anterior")

    class FirstAgent:
        name = "first"

        async def analyze(self, candidate, context):
            return Vote(self.name, True, .8, "ok")

    orchestrator = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                                agents=[FirstAgent(), SpyAgent()],
                                payout_provider=lambda symbol: .9)
    await orchestrator.run_cycle()
    conn.close()
