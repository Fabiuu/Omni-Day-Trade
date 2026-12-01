"""Testes para o ContextScoreAnalyst (tarefa 36)."""
import pytest

from engine.agents.analysts import ContextScoreAnalyst
from engine.agents.team import build_team
from engine.models import Candidate, Direction, SignalSet, Vote, Regime


def make_candidate(direction=Direction.CALL):
    signal = SignalSet("EURUSD", 1_800_004_740, {}, Regime.TREND)
    return Candidate(signal, direction, 0.9, 300)


@pytest.fixture
def agent():
    return ContextScoreAnalyst()


@pytest.mark.asyncio
async def test_determinism_same_input_same_vote(agent):
    """Caso 1: Determinismo - mesma entrada produz mesmo Vote."""
    context = {
        "market_context": {
            "EURUSD": {}
        },
        "news_summary": "market is stable",
        "symbol": "EURUSD",
    }
    vote1 = await agent.analyze(make_candidate(), context)
    vote2 = await agent.analyze(make_candidate(), context)
    assert vote1.approve == vote2.approve
    assert vote1.confidence == vote2.confidence
    assert vote1.rationale == vote2.rationale
    assert vote1.agent_name == vote2.agent_name == "analyst_context_score"


@pytest.mark.asyncio
async def test_sentiment_scoring(agent):
    """Caso 4: Sentimento - verifica termos negativos."""
    # news_summary contém "crash" -> -1 ponto
    context = {
        "market_context": {"EURUSD": {}},
        "news_summary": "market crash expected",
        "symbol": "EURUSD",
    }
    vote = await agent.analyze(make_candidate(), context)
    assert "sentimento=-1" in vote.rationale

    # news_summary contém "bearish outlook" -> -1 ponto
    context["news_summary"] = "bearish outlook for markets"
    vote = await agent.analyze(make_candidate(), context)
    assert "sentimento=-1" in vote.rationale

    # news_summary vazio -> 0 pontos
    context["news_summary"] = ""
    vote = await agent.analyze(make_candidate(), context)
    assert "sentimento=+0" in vote.rationale

    # news_summary neutro -> 0 pontos (não premia positivo)
    context["news_summary"] = "market is bullish and growing"
    vote = await agent.analyze(make_candidate(), context)
    assert "sentimento=+0" in vote.rationale


@pytest.mark.asyncio
async def test_combination_and_vote(agent):
    """Caso 5: decisao de voto so com sentimento (funding/long-short saíram)."""
    # score -1 -> approve=False, confidence≈0.65
    context = {"market_context": {}, "news_summary": "market crash expected", "symbol": "EURUSD"}
    vote = await agent.analyze(make_candidate(), context)
    assert vote.approve is False
    assert abs(vote.confidence - 0.65) < 0.01
    assert "score -1" in vote.rationale

    # score 0 -> approve=False, confidence=0.5
    context = {"market_context": {}, "news_summary": "market is stable", "symbol": "EURUSD"}
    vote = await agent.analyze(make_candidate(), context)
    assert vote.approve is False
    assert vote.confidence == 0.5
    assert "score 0" in vote.rationale


@pytest.mark.asyncio
async def test_no_context_data(agent):
    """Caso 7: Sem dados de contexto -> score 0, rationale específico."""
    context = {
        "market_context": {},
        "news_summary": "",
        "symbol": "EURUSD",
    }
    vote = await agent.analyze(make_candidate(), context)
    assert vote.approve is False
    assert vote.confidence == 0.5
    assert "sem dados de contexto" in vote.rationale


@pytest.mark.asyncio
async def test_team_integration():
    """Caso 8: Integração no time - posição correta no build_team()."""
    from engine.agents.llm import FakeLlmClient
    client = FakeLlmClient()
    team = build_team(client, "test-model")
    # Ordem esperada: FavorAgent, ContraAgent,
    # ShadowAgent(TechnicalAnalyst), ShadowAgent(VolatilityAnalyst),
    # ShadowAgent(NewsAnalyst), ShadowAgent(EntryTimerAgent),
    # ShadowAgent(MonteCarloAgent), ShadowAgent(ContextScoreAnalyst),
    # ShadowAgent(SynthesisAgent)
    assert len(team) == 9
    # Índice 7 deve ser o ContextScoreAnalyst (0-indexed)
    ctx_agent = team[7]
    assert hasattr(ctx_agent, 'inner')  # ShadowAgent wrapper
    assert ctx_agent.inner.name == "analyst_context_score"
    assert ctx_agent.inner.shadow is True


@pytest.mark.asyncio
async def test_vote_contract(agent):
    """Caso 9: Contrato do Vote - campos corretos."""
    context = {
        "market_context": {},
        "news_summary": "",
        "symbol": "EURUSD",
    }
    vote = await agent.analyze(make_candidate(), context)
    assert isinstance(vote, Vote)
    assert vote.agent_name == "analyst_context_score"
    assert isinstance(vote.approve, bool)
    assert isinstance(vote.confidence, float)
    assert 0.5 <= vote.confidence <= 0.95
    assert isinstance(vote.rationale, str)
    assert len(vote.rationale) > 0
