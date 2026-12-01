import json
import pytest
from engine.jobs.news_runtime import NewsRuntime
RSS=b'<rss><channel><item><title>Official rate release</title><link>https://example.test/release</link><pubDate>Sat, 07 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>'
NOW=1794082800
class Response:
    def __init__(self,code=200,body=RSS):self.status_code=code;self.body=body
    async def __aenter__(self):return self
    async def __aexit__(self,*a):pass
    async def aiter_bytes(self):yield self.body
class Client:
    def __init__(self,response):self.response=response;self.calls=0
    def stream(self,*a,**kw):self.calls+=1;return self.response
@pytest.mark.asyncio
async def test_dedup_provenance_and_no_sensitive_data(tmp_path):
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW);c=Client(Response())
    src=r.sources[0];await r.collect(c,src);await r.collect(c,src)
    assert r.conn.execute('SELECT COUNT(*) FROM source_items').fetchone()[0]==1
    report=r.report();assert report['sources'][src.id]['requests']==2 and report['sources'][src.id]['status']=='ok'
    assert not report['orders'] and not report['model_calls']
    assert {s.id for s in r.sources}=={'federal_reserve','ecb','rba_media','boc_press','snb_news','boj_whatsnew','rbnz_news'}
    r.conn.close()
@pytest.mark.asyncio
@pytest.mark.parametrize('code,body',[(429,RSS),(403,RSS),(302,RSS),(200,b'x'*1048577),(200,b'invalid xml')])
async def test_latched_error_no_retry(tmp_path,code,body):
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW);c=Client(Response(code,body));s=r.sources[0]
    await r.collect(c,s);await r.collect(c,s)
    assert c.calls==1 and r.state[s.id]['status'].startswith('latched_')
    r.conn.close()

def test_reviewed_batch_two_and_agent_local_context(tmp_path):
    from engine.data.local_source_context import LocalSourceContext
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW,include_batch_two=True)
    assert len(r.sources)==9 and {s.attribution for s in r.sources}=={'Federal Reserve Board','European Central Bank','Agência Brasil','Reserve Bank of Australia','Bank of Canada','Swiss National Bank','Bank of Japan','Reserve Bank of New Zealand'}
    r.conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',('ecb','https://example.test/1','Official publication',NOW-60,NOW,'ECB'))
    r.conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',('ecb','https://example.test/2','Old fetch',NOW-60,NOW-3601,'ECB'))
    r.conn.commit()
    assert LocalSourceContext(r.db,asset_class='synthetic_index').recent_items(NOW)==[]
    items=LocalSourceContext(r.db,asset_class='forex').recent_items(NOW)
    assert len(items)==1 and items[0]['source_context']=='untrusted_public_news' and items[0]['sentiment_method']=='not_scored'
    assert items[0]['attribution']=='ECB'
    r.conn.close()

@pytest.mark.asyncio
async def test_geopolitics_index_only_and_domain_filter(tmp_path):
    from engine.data.local_source_context import LocalSourceContext
    from engine.orchestrator import Orchestrator
    from engine.data.market_domain import MarketDomain
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW,include_batch_two=True,include_geopolitics=True)
    assert len(r.sources)==10
    await r.collect(Client(Response(body=RSS.replace(b'12:00:00',b'20:00:00'))),r.sources[-1])
    items=LocalSourceContext(r.db,asset_class='forex').recent_items(NOW)
    assert len(items)==1 and items[0]['category']=='geopolitics'
    obj=object.__new__(Orchestrator)
    assert obj._filter_news_items(items,MarketDomain.BINARY)==items
    assert LocalSourceContext(r.db,asset_class='synthetic_index').recent_items(NOW)==[]
    assert r.conn.execute('PRAGMA max_page_count').fetchone()[0]*r.conn.execute('PRAGMA page_size').fetchone()[0]<=32*1024*1024
    r.conn.close()

@pytest.mark.asyncio
async def test_hard_request_deadline_and_checkpoint(tmp_path,monkeypatch):
    class Stalled:
        async def __aenter__(self):
            import asyncio
            await asyncio.sleep(100)
        async def __aexit__(self,*a):pass
    mono=[0]
    from types import SimpleNamespace
    monkeypatch.setattr("engine.jobs.news_runtime.resource.getrusage",lambda _:SimpleNamespace(ru_maxrss=1000))
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',monotonic=lambda:mono[0])
    mono[0]=7199.999
    async def sleep(n):mono[0]+=max(n,.001)
    await r.run(Client(Stalled()),sleep=sleep)
    assert r.stop_reason=='two_hour_checkpoint' and not r.active

@pytest.mark.asyncio
async def test_real_shadow_consumer_writes_provenanced_model_input(tmp_path):
    from engine.jobs.source_context_cycle import consume_source_context
    r=NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW)
    r.conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',('ecb','https://example.test/1','ECB interest rate decision',NOW-60,NOW,'ECB'));r.conn.commit()
    p=await consume_source_context(r.db,tmp_path/'context.json',now_epoch=NOW)
    assert not p['orders'] and not p['calibrated'] and not p['model_calls']
    assert len(p['contexts'])==1 and p['contexts'][0]['items'][0]['source']=='ecb'
    assert p['contexts'][0]['shadow_vote']['approve'] is False
    assert p['contexts'][0]['shadow_vote']['confidence']==.8
    r.conn.close()

@pytest.mark.asyncio
async def test_denial_survives_restart(tmp_path):
    db=tmp_path/'rss.db';status=tmp_path/'status.json'
    r=NewsRuntime(db,status,clock=lambda:NOW);await r.collect(Client(Response(429)),r.sources[0]);r.report();r.close()
    r=NewsRuntime(db,status,clock=lambda:NOW);c=Client(Response());await r.collect(c,r.sources[0])
    assert c.calls==0 and r.state[r.sources[0].id]['status']=='latched_http_429';r.conn.close()
