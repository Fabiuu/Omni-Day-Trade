"""Tarefa 134: debate multi-rodada (adaptação do TradingAgents) com orçamento finito."""
import json
import sqlite3

import pytest

from engine.agents.base import ShadowAgent
from engine.agents.debate_rounds import MultiRoundDebateAgent, run_multi_round_debate
from engine.agents.llm import BudgetedLlmClient, BudgetExceeded, FakeLlmClient
from engine.agents.memory import AgentMemoryStore
from engine.agents.team import build_team
from engine.models import Candidate, Direction, SignalSet


class ScriptedLlmClient:
    """Devolve respostas em sequência e registra as chamadas."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def complete(self, system, user, model):
        self.calls.append((system, user, model))
        if not self.responses:
            raise AssertionError("chamada de IA além do roteiro")
        return self.responses.pop(0)


def _vote_json(approve, confidence, rationale):
    return json.dumps({"approve": approve, "confidence": confidence, "rationale": rationale})


def _candidate():
    signal = SignalSet(symbol="R_100", epoch=1_700_000_000)
    return Candidate(signal=signal, direction=Direction.CALL, payout=0.9, duration_s=120)


def _context():
    return {"symbol": "R_100", "direction": "CALL", "payout": 0.9, "duration_s": 120,
            "regime": "trend", "indicators": {"rsi": 55.0}, "signal_id": "sig-1"}


@pytest.mark.asyncio
async def test_two_rounds_call_each_side_twice_plus_synthesis():
    responses = [
        _vote_json(True, 0.8, "tendência alinhada"),
        _vote_json(False, 0.7, "rsi esticado"),
        _vote_json(True, 0.85, "contra não invalidou momentum"),
        _vote_json(False, 0.6, "mantenho risco de reversão"),
        _vote_json(True, 0.75, "veredito: evidência favorável mais forte"),
    ]
    client = ScriptedLlmClient(responses)
    result = await run_multi_round_debate(client, "fake", _candidate(), _context(), rounds=2)
    assert result.calls_used == 5
    assert len(result.transcript) == 4
    assert not result.truncated
    assert result.vote.agent_name == "multiround_debate"
    assert result.vote.approve is True
    assert result.vote.confidence == 0.75
    assert result.vote.rationale == "veredito: evidência favorável mais forte"


@pytest.mark.asyncio
async def test_round_two_sees_opponent_last_argument():
    responses = [
        _vote_json(True, 0.8, "abertura do favor"),
        _vote_json(False, 0.7, "réplica do contra"),
        _vote_json(True, 0.9, "tréplica do favor"),
        _vote_json(False, 0.6, "tréplica do contra"),
        _vote_json(True, 0.7, "síntese"),
    ]
    client = ScriptedLlmClient(responses)
    await run_multi_round_debate(client, "fake", _candidate(), _context(), rounds=2)
    # chamada 3 (índice 2) = favor na rodada 2: precisa ver a réplica do contra
    user_prompt_round2 = client.calls[2][1]
    assert "réplica do contra" in user_prompt_round2
    assert "Rodada do debate: 2" in user_prompt_round2
    assert "abertura do favor" in user_prompt_round2  # histórico completo


@pytest.mark.asyncio
async def test_first_round_has_no_opponent_argument():
    responses = [_vote_json(True, 0.8, "abertura")] * 5
    client = ScriptedLlmClient(responses)
    await run_multi_round_debate(client, "fake", _candidate(), _context(), rounds=1)
    assert "(nenhum ainda)" in client.calls[0][1]


@pytest.mark.asyncio
async def test_budget_exhaustion_degrades_to_completed_rounds():
    responses = [
        _vote_json(True, 0.9, "favor forte"),
        _vote_json(False, 0.4, "contra fraco"),
        # síntese estouraria o orçamento
    ]
    client = ScriptedLlmClient(responses)
    result = await run_multi_round_debate(
        client, "fake", _candidate(), _context(), rounds=3, max_calls=2
    )
    assert result.truncated
    assert len(result.transcript) == 2
    assert result.vote.agent_name == "multiround_debate"
    assert result.vote.approve is True  # 0.9 a favor > 0.4 contra
    assert "orçamento" in result.vote.rationale


@pytest.mark.asyncio
async def test_budget_exhaustion_before_first_round_abstains():
    client = ScriptedLlmClient([_vote_json(True, 0.8, "nunca usado")])
    budgeted = BudgetedLlmClient(client, 1)
    await budgeted.complete("s", "u", "m")  # consome a única chamada
    result = await run_multi_round_debate(
        budgeted, "fake", _candidate(), _context(), rounds=2, max_calls=1
    )
    assert result.truncated
    assert result.transcript == []
    assert (result.vote.approve, result.vote.confidence) == (False, 0.0)


@pytest.mark.asyncio
async def test_invalid_json_round_counts_but_votes_reject():
    responses = ["não é json", "também não", _vote_json(False, 0.5, "síntese abstém")]
    client = ScriptedLlmClient(responses)
    result = await run_multi_round_debate(client, "fake", _candidate(), _context(), rounds=1)
    assert all(not e.approve for e in result.transcript)  # resposta inválida vira rejeição
    assert result.vote.rationale == "síntese abstém"


def test_budgeted_client_enforces_limit_and_validates():
    client = FakeLlmClient()
    with pytest.raises(ValueError):
        BudgetedLlmClient(client, 0)
    budgeted = BudgetedLlmClient(client, 1)
    assert budgeted.remaining == 1


@pytest.mark.asyncio
async def test_budgeted_client_raises_when_empty():
    budgeted = BudgetedLlmClient(FakeLlmClient(), 1)
    await budgeted.complete("s", "u", "m")
    with pytest.raises(BudgetExceeded):
        await budgeted.complete("s", "u", "m")


def test_build_team_default_unchanged_without_debate():
    team = build_team(FakeLlmClient(), "fake")
    assert [a.name for a in team] == [
        "favor", "contra", "shadow:analyst_technical", "shadow:analyst_volatility",
        "shadow:analyst_news", "shadow:entry_timer", "shadow:timemachine",
        "shadow:analyst_context_score", "shadow:synthesis",
    ]


def test_build_team_with_debate_adds_active_agent_before_synthesis():
    team = build_team(FakeLlmClient(), "fake", debate_rounds=1)
    names = [a.name for a in team]
    assert "multiround_debate" in names
    assert names.index("multiround_debate") == names.index("shadow:synthesis") - 1
    debate = team[names.index("multiround_debate")]
    assert not isinstance(debate, ShadowAgent)
    assert isinstance(debate, MultiRoundDebateAgent)
    assert debate.shadow is False
    assert debate.rounds == 2  # piso de 2 rodadas, sem fachada de 1
    assert debate.max_calls == 8
    assert debate.role_knowledge.role == "multiround_debate"


@pytest.mark.asyncio
async def test_agent_records_decision_in_memory_store(tmp_path):
    conn = sqlite3.connect(tmp_path / "mem.sqlite")
    store = AgentMemoryStore(conn)
    responses = [
        _vote_json(True, 0.8, "favor"), _vote_json(False, 0.6, "contra"),
        _vote_json(True, 0.7, "síntese final"),
    ]
    agent = MultiRoundDebateAgent(
        ScriptedLlmClient(responses), "modelo-x", rounds=1, memory_store=store
    )
    vote = await agent.analyze(_candidate(), _context())
    assert vote.approve is True
    entry = store.get("sig-1")
    assert entry is not None
    assert entry.status == "pending"
    assert entry.symbol == "R_100"
    assert entry.model == "modelo-x"
    assert entry.decided_ts == 1_700_000_000
    transcript = json.loads(
        conn.execute("SELECT transcript FROM agent_memory WHERE signal_id='sig-1'").fetchone()[0]
    )
    assert [t["speaker"] for t in transcript] == ["favor", "contra"]
