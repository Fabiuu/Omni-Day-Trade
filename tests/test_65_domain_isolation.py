import copy
from types import SimpleNamespace
import pytest
from engine.orchestrator import Orchestrator
from engine.data.market_domain import MarketDomain
from engine.data.context_runtime import start_context_collectors
from engine.models import Mode, Vote
from test_10_orquestrador import setup_db, CANDLE_NOW

@pytest.mark.parametrize('domain,symbol', [('binary','XYZ1')])
def test_injected_allowlist_cannot_cross_domain(domain,symbol):
    with pytest.raises(ValueError):Orchestrator(market_domain=domain,allowed_symbols={symbol})

@pytest.mark.parametrize('domain,expected',[('binary',{'macro','binary'})])
def test_news_categories_and_aliases_fail_closed(domain,expected):
    o=Orchestrator(market_domain=domain)
    items=[dict(source='Fed',title='macro'),dict(source='OtherNews',title='crypto'),dict(source='test',category='binary',title='binary'),dict(source='unknown',title='secret'),dict(source='Fed',category='crypto',title='cross')]
    assert {v['title'] for v in o._filter_news_items(items,MarketDomain(domain))}==expected

@pytest.mark.asyncio
async def test_wrong_explicit_list_does_not_discover_other_asset(tmp_path):
    conn=setup_db(tmp_path/'d');o=Orchestrator(conn=conn,symbols=['XYZ1'],clock=CANDLE_NOW)
    await o.run_cycle();assert conn.execute('SELECT count(*) FROM signals').fetchone()[0]==0
    conn.close()

@pytest.mark.asyncio
@pytest.mark.parametrize('domain,expected',[('binary','R_100')])
async def test_mixed_db_filters_before_snapshot_and_agents(tmp_path,domain,expected):
    conn=setup_db(tmp_path/'mixed')
    conn.execute("INSERT INTO candles SELECT 'XYZ1',granularity_s,epoch,open,high,low,close FROM candles")
    conn.commit();seen=[];reads=[]
    class Agent:
        name='shadow';shadow=True
        async def analyze(self,candidate,context):seen.append(copy.deepcopy(context));return Vote(self.name,False,.0,'test')
    o=Orchestrator(conn=conn,market_domain=domain,agents=[Agent()],clock=CANDLE_NOW)
    class News:
        async def refresh(self):pass
        def recent_summary(self,*args):raise AssertionError('unfiltered summary used')
        def recent_items(self,*args,**kwargs):return [dict(source='Fed',title='macro'),dict(source='OtherNews',title='crypto')]
    class Market:
        def latest(self,*args,**kwargs):raise AssertionError('binary accessed external market context')
    o.news_sentiment=News();o.market_context_collector=Market()
    await o.run_cycle()
    assert len(seen)==1;assert seen[0]['symbol']==expected
    assert seen[0]['market_domain']==domain
    assert seen[0]['market_context']=={};assert 'crypto' not in seen[0]['news_summary']
    conn.close()

@pytest.mark.asyncio
async def test_binary_runtime_ignores_enable_market():
    o=SimpleNamespace(market_domain=MarketDomain.BINARY)
    async with start_context_collectors(None,None,o,enable_market=True) as collectors:assert collectors=={}
