from test_10_orquestrador import CANDLE_NOW
import pytest

from engine.agents.analysts import (EntryTimerAgent, NewsAnalyst, TechnicalAnalyst,
                                    VolatilityAnalyst)
from engine.agents.timemachine import MonteCarloAgent
from engine.models import Candidate, Direction, EconEvent, Regime, SignalSet
from engine.orchestrator import Orchestrator
from engine.storage.db import connect


def make_candidate(direction=Direction.CALL, payout=0.9, duration_s=300):
    signal = SignalSet("R_100", 1_800_004_740, {}, Regime.TREND)
    return Candidate(signal, direction, payout, duration_s)


def make_context(**updates):
    context = {
        "indicators": {"rsi_14": 60, "macd_hist": 1, "ema_20": 101,
                       "ema_50": 100, "adx_14": 25, "atr_14": 0.03},
        "regime": "trend", "close": 102, "duration_s": 300,
        "granularity_s": 60, "payout": 0.9, "returns": [0.01] * 40,
        "news_summary": "",
    }
    context.update(updates)
    return context


@pytest.mark.asyncio
async def test_technical_analyst_approves_aligned_and_rejects_opposed():
    agent = TechnicalAnalyst()
    assert (await agent.analyze(make_candidate(), make_context())).approve
    opposed = make_context(indicators={"rsi_14": 40, "macd_hist": -1,
                                        "ema_20": 99, "ema_50": 100,
                                        "adx_14": 10, "atr_14": 0.1})
    assert not (await agent.analyze(make_candidate(), opposed)).approve


@pytest.mark.asyncio
async def test_volatility_analyst():
    agent = VolatilityAnalyst()
    assert not (await agent.analyze(make_candidate(), make_context(regime="volatile"))).approve
    assert (await agent.analyze(make_candidate(), make_context(regime="trend"))).approve
    # ATR/close acima do limiar calibrado M1 veta mesmo sem regime volatile.
    extremo = make_context(regime="trend", indicators={
        "rsi_14": 60, "macd_hist": 1, "ema_20": 101, "ema_50": 100,
        "adx_14": 25, "atr_14": 0.1})
    assert not (await agent.analyze(make_candidate(), extremo)).approve


@pytest.mark.asyncio
async def test_news_analyst():
    agent = NewsAnalyst()
    assert not (await agent.analyze(make_candidate(), make_context(news_summary="NFP hoje"))).approve
    vote = await agent.analyze(make_candidate(), make_context())
    assert vote.approve is False and vote.confidence == 0.0


@pytest.mark.asyncio
async def test_entry_timer_confirms_call_and_put():
    agent = EntryTimerAgent()
    assert (await agent.analyze(make_candidate(), make_context())).approve
    put_context = make_context(indicators={"rsi_14": 40, "macd_hist": -1,
                                           "ema_20": 101, "ema_50": 102,
                                           "adx_14": 25, "atr_14": 0.1}, close=100)
    assert (await agent.analyze(make_candidate(Direction.PUT), put_context)).approve
    assert not (await agent.analyze(make_candidate(), make_context(close=100))).approve


@pytest.mark.asyncio
async def test_monte_carlo_direction_data_and_seed():
    agent = MonteCarloAgent()
    context = make_context(returns=[0.01] * 36 + [-0.001] * 4)
    call = await agent.analyze(make_candidate(), context)
    assert call.approve
    assert not (await agent.analyze(make_candidate(Direction.PUT), context)).approve
    assert call == await MonteCarloAgent().analyze(make_candidate(), context)
    insufficient = await agent.analyze(make_candidate(), make_context(returns=[0.01] * 29))
    assert not insufficient.approve and insufficient.confidence == 0.0


class SpyAgent:
    name = "spy"
    shadow = True

    def __init__(self):
        self.context = None

    async def analyze(self, candidate, context):
        self.context = dict(context)
        from engine.models import Vote
        return Vote(self.name, True, 0.5, "contexto recebido")


@pytest.mark.asyncio
async def test_orchestrator_passes_numeric_and_calendar_context(tmp_path):
    conn = connect(str(tmp_path / "cycle.sqlite"))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute("INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
                     ("R_100", 60, 1_800_000_000 + index * 60, close - 0.05,
                      close + 0.15, close - 0.1, close))
    conn.execute("INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES('R_100','trend',0,100,75)")
    conn.commit()
    spy = SpyAgent()
    epoch = 1_800_000_000 + 79 * 60
    event = EconEvent(epoch + 30 * 60, "USD", "NFP", 5)
    orchestrator = Orchestrator(clock=CANDLE_NOW, conn=conn, symbols=["R_100"], agents=[spy],
                                payout_provider=lambda symbol: 0.9,
                                calendar=type("Calendar", (), {"events": [event]})())
    await orchestrator.run_cycle()
    assert spy.context["granularity_s"] == 60
    assert spy.context["close"] == pytest.approx(107.9)
    assert len(spy.context["returns"]) == 79
    assert spy.context["returns"][-1] == pytest.approx(0.1 / 107.8)
    assert spy.context["news_summary"] == ""
