import pytest
from engine.agents.analysts import ContextScoreAnalyst,NewsAnalyst
from engine.models import SignalSet,Regime,Candidate,Direction

def candidate(symbol):return Candidate(SignalSet(symbol,1000,{},Regime.TREND),Direction.CALL,.9,120)
@pytest.mark.asyncio
@pytest.mark.parametrize('symbol',['R_100','R_75','R_50'])
async def test_synthetic_no_crypto_or_news_influence(symbol):
    ctx={'symbol':symbol,'market_context':{'EURUSD':{'x':1}},'news_summary':'CPI crash FOMC'}
    for agent,reason in [(ContextScoreAnalyst(),'external_market_not_applicable'),(NewsAnalyst(),'external_news_not_applicable')]:
        vote=await agent.analyze(candidate(symbol),ctx)
        assert vote.approve is False;assert vote.confidence==0;assert vote.rationale==reason

@pytest.mark.asyncio
async def test_news_missing_is_not_positive_and_forex_high_impact_flagged():
    agent=NewsAnalyst()
    for summary in ['', 'generic market stable']:
        vote=await agent.analyze(candidate('frxEURUSD'),{'symbol':'frxEURUSD','news_summary':summary})
        assert not vote.approve;assert vote.confidence==0
    vote=await agent.analyze(candidate('frxEURUSD'),{'symbol':'frxEURUSD','news_summary':'CPI release'})
    assert not vote.approve;assert vote.confidence==.8;assert 'alto impacto' in vote.rationale
