"""Voto real do debate multi-rodada: piso de rodadas, selecao e legado."""
import json

import pytest

from engine.agents import directional_selection as selection
from engine.agents.base import ShadowAgent
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from test_10_orquestrador import CANDLE_NOW, setup_db
from test_directional_selection import S, record


class ScriptedLlmClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def complete(self, system, user, model):
        self.calls.append((system, user, model))
        if not self.responses:
            raise AssertionError("chamada alem do roteiro")
        return self.responses.pop(0)


def _vote(approve, confidence, rationale):
    return json.dumps({"approve": approve, "confidence": confidence,
                       "rationale": rationale})


def test_forex_debate_rounds_floor_two_within_budget():
    for requested in (0, 1, 2):
        team = {a.name: a for a in build_team(
            FakeLlmClient(), "fake", profile="forex_v1",
            debate_rounds=requested)}
        debate = team["multiround_debate"]
        assert debate.rounds == 2
        assert debate.max_calls == 8
        assert debate.shadow is False
        # 2 rodadas (favor+contra) + sintese = 5 chamadas <= orcamento 8
        assert 2 * debate.rounds + 1 <= debate.max_calls
    directional = {a.name: a for a in build_team(
        FakeLlmClient(), "fake", profile="forex_v1",
        directional_enabled=True, debate_rounds=1)}
    assert directional["multiround_debate"].inner.rounds == 2


def test_forex_selection_flips_with_debate_vote_and_quorum():
    call = {"favor", "analyst_technical", "analyst_news", "timemachine",
            "synthesis"}
    weights = tuple((a, "2" if a == "multiround_debate" else "1")
                    for a in AGENT_IDS)

    def run(debate_record):
        records = {a: record("CALL" if a in call else "PUT")
                   for a in AGENT_IDS}
        records["multiround_debate"] = debate_record
        return selection.select(
            records, trusted_scope=dict(S),
            eligible_symbols=frozenset(("frxEURUSD",)),
            received_mono={a: 100 for a in records}, now_mono=100,
            policy_weights=weights, weight_version="w1",
            config_version="c1", memory_version="m1",
            profile="forex_v1", trusted_stake=1)

    without = run(dict(scope=dict(S), status="unavailable", action=None,
                       confidence=None, reason_code="timeout"))
    assert without.result == "NO_TRADE_TIE"
    assert without.quorum_count == 10
    assert "multiround_debate" not in without.effective_policy

    with_vote = run(record("CALL"))
    assert with_vote.result == "CALL"
    assert with_vote.quorum_count == 11
    assert "multiround_debate" in with_vote.effective_policy
    assert dict(with_vote.scores) == {"CALL": "7", "PUT": "5"}


async def _legacy_decision(tmp_path, name, responses, **team_kwargs):
    client = ScriptedLlmClient(responses)
    team = build_team(client, "fake", **team_kwargs)
    conn = setup_db(tmp_path / name)
    orchestrator = Orchestrator(
        Mode.OBSERVE, conn=conn, symbols=["R_100"], agents=team,
        payout_provider=lambda symbol: 0.9, clock=CANDLE_NOW)
    await orchestrator.run_cycle()
    approved = conn.execute("SELECT approved FROM decisions").fetchone()[0]
    votes = conn.execute(
        "SELECT agent_name, approve FROM votes ORDER BY id").fetchall()
    conn.close()
    return approved, votes, client


@pytest.mark.asyncio
async def test_legacy_debate_vote_flips_approval_and_round_two_rebuts(tmp_path):
    # Sem o debate: favor .5 contra .9 reprova.
    approved, votes, _ = await _legacy_decision(
        tmp_path, "sem.sqlite",
        [_vote(True, 0.5, "sintese sombra"), _vote(True, 0.5, "favor"),
         _vote(False, 0.9, "contra")])
    assert approved == 0
    assert "multiround_debate" not in {v[0] for v in votes}

    # Com o debate ativo: o voto final .9 vira a aprovacao e a rodada 2
    # recebe o argumento do oponente da rodada 1.
    approved, votes, client = await _legacy_decision(
        tmp_path, "com.sqlite",
        [_vote(True, 0.5, "sintese sombra"), _vote(True, 0.5, "favor"),
         _vote(False, 0.9, "contra"),
         _vote(True, 0.8, "abertura favor"),
         _vote(False, 0.7, "argumento-oponente-rodada-um"),
         _vote(True, 0.85, "treplica favor"),
         _vote(False, 0.6, "treplica contra"),
         _vote(True, 0.9, "veredito debate")],
        debate_rounds=2, debate_max_calls=8)
    assert approved == 1
    assert ("multiround_debate", 1) in {(v[0], v[1]) for v in votes}
    round_two_prompts = [user for _, user, _ in client.calls
                         if "Rodada do debate: 2" in user]
    assert len(round_two_prompts) == 2
    assert "argumento-oponente-rodada-um" in round_two_prompts[0]


class _FixedAgent:
    def __init__(self, name, approve, confidence):
        self.name, self.approve, self.confidence = name, approve, confidence
        self.shadow = False

    async def analyze(self, candidate, context):
        return Vote(self.name, self.approve, self.confidence, "fixo")


class _Board:
    def __init__(self, promoted):
        self.promoted = promoted

    def is_active(self, agent_name, regime):
        return self.promoted and agent_name == "analyst_extra"

    def weight(self, agent_name, regime):
        return 0.5

    def accuracy_stats(self, agent_name, regime):
        return (0, 0, 0.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("promoted,expected", [(True, 1), (False, 0)])
async def test_promoted_shadow_vote_counts_unpromoted_does_not(
        tmp_path, promoted, expected):
    conn = setup_db(tmp_path / "sombra.sqlite")
    agents = [_FixedAgent("favor", True, 0.5),
              _FixedAgent("contra", False, 0.9),
              ShadowAgent(_FixedAgent("analyst_extra", True, 0.9))]
    orchestrator = Orchestrator(
        Mode.OBSERVE, conn=conn, symbols=["R_100"], agents=agents,
        payout_provider=lambda symbol: 0.9, clock=CANDLE_NOW,
        scoreboard=_Board(promoted))
    await orchestrator.run_cycle()
    approved = conn.execute("SELECT approved FROM decisions").fetchone()[0]
    conn.close()
    assert approved == expected
