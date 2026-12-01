import copy
import sqlite3
import pytest
from engine.orchestrator import Orchestrator
from engine.models import Vote
from engine.agents.llm import QuotaExceeded
from test_10_orquestrador import setup_db, CANDLE_NOW

@pytest.mark.parametrize('drop_table',[False,True])
def test_missing_running_fails_closed(tmp_path,drop_table):
    conn=setup_db(tmp_path/'state.db')
    conn.execute('DELETE FROM engine_state')
    if drop_table:conn.execute('DROP TABLE engine_state')
    conn.commit()
    assert Orchestrator(conn=conn,clock=CANDLE_NOW)._read_running() is False
    conn.close()

class Spy:
    def __init__(self,name,shadow=False,quota=False):
        self.name=name;self.shadow=shadow;self.quota=quota;self.contexts=[]
    async def analyze(self,candidate,context):
        self.contexts.append(copy.deepcopy(context))
        if self.quota:raise QuotaExceeded('quota')
        return Vote(self.name,True,.8,'ok')

@pytest.mark.asyncio
@pytest.mark.parametrize('stopped',[False,True])
async def test_shared_context_and_prior_shadows(tmp_path,stopped):
    conn=setup_db(tmp_path/'context.db')
    if stopped:conn.execute("UPDATE engine_state SET value='0' WHERE key='running'");conn.commit()
    a,b,c=Spy('shadow:first',True),Spy('shadow:synthesis',True),Spy('active')
    class News:
        calls=0
        async def refresh(self):self.calls+=1
        def recent_summary(self,epoch):return 'UNFILTERED other'
        def recent_items(self,*args,**kwargs):return [dict(source='Fed',title='macro sample')]
    class Market:
        def latest(self,*args,**kwargs):return {'XYZ':{'price':10}}
    orch=Orchestrator(conn=conn,symbols=['R_100'],agents=[a,b,c],payout_provider=lambda symbol:.9,clock=CANDLE_NOW)
    orch.news_sentiment=News();orch.market_context_collector=Market()
    await orch.run_cycle()
    assert len(a.contexts)==len(b.contexts)==1
    assert len(c.contexts)==(0 if stopped else 1)
    assert orch.news_sentiment.calls==0
    assert b.contexts[0]['votes'][0]['agent']=='shadow:first'
    for ctx in [a.contexts[0],b.contexts[0]]+c.contexts:
        assert ctx['news_summary']==''
        assert ctx['market_context']=={}  # binary must not inherit injected symbol
        assert len(ctx['returns'])==79
    assert conn.execute('SELECT COUNT(*) FROM votes').fetchone()[0]==(2 if stopped else 3)
    conn.close()

@pytest.mark.asyncio
async def test_quota_preserves_shadow_evidence(tmp_path):
    conn=setup_db(tmp_path/'quota.db')
    a,b=Spy('shadow:first',True),Spy('active',quota=True)
    orch=Orchestrator(conn=conn,symbols=['R_100'],agents=[a,b],payout_provider=lambda symbol:.9,clock=CANDLE_NOW)
    await orch.run_cycle()
    assert [r[0] for r in conn.execute('SELECT agent_name FROM votes')]==['shadow:first']
    conn.close()
