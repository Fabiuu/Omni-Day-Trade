import json,sqlite3
from datetime import datetime,timezone
from email.utils import format_datetime
from types import SimpleNamespace
import pytest
from engine.data.forex_prepared_context import ForexPreparedContext
from engine.data.official_calendar_runtime import OfficialCalendarRuntime
from engine.data.local_source_context import LocalSourceContext
from engine.jobs.news_runtime import NewsRuntime
from test_forex_run_cycle_gate import enabled

class Clock:
    utc=1700000000;mono=100.
    def advance(self,s):self.utc+=s;self.mono+=s
class Http:
    def __init__(self,k):self.k=k;self.calls=[];self.fail=False;self.invalid=False
    async def get(self,url):
        self.calls.append(url)
        if self.fail:raise OSError('fixture unavailable')
        return SimpleNamespace(raise_for_status=lambda:None,text='bad' if self.invalid else str(self.k.utc))
    def stream(self,method,url,**kwargs):
        self.calls.append(url);return Response(self)
class Response:
    def __init__(self,h):self.h=h;self.status_code=503 if h.fail else 200
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def aiter_bytes(self):
        date=format_datetime(datetime.fromtimestamp(self.h.k.utc,timezone.utc))
        yield (b'bad' if self.h.invalid else f'<rss><channel><item><title>fixture news</title><link>https://example.test/item</link><pubDate>{date}</pubDate></item></channel></rss>'.encode())

def fixture(tmp_path,monkeypatch,ttl=1000,pair='frxEURUSD'):
    import engine.data.official_calendar_runtime as m
    for source in ('ECB','FOMC','BEA'):
        monkeypatch.setitem(m._SOURCES,source,(f'https://example.test/{source}',lambda text:[] if text=='bad' else [dict(observed=int(text))]))
    k=Clock();h=Http(k);cal=OfficialCalendarRuntime(h,ttl_s=ttl,timeout_s=1,clock=lambda:k.mono)
    runtime=NewsRuntime(tmp_path/'news.db',tmp_path/'status.json',clock=lambda:k.utc,monotonic=lambda:k.mono,rss_kb=lambda:0,exclusive=False)
    for source in runtime.sources:
        runtime.conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',(source.id,'https://example.test/initial','fixture',k.utc-10,k.utc-10,source.attribution))
    runtime.conn.commit();o,c,f=enabled();o.clock=lambda:datetime.fromtimestamp(k.utc,timezone.utc);o.forex_monotonic=lambda:k.mono
    o.symbols=[pair];o.forex_cycle_input['candidate'].signal.symbol=pair;o.forex_cycle_input['trusted_scope']['symbol']=pair
    o.forex_cycle_input['eligible_symbols']=frozenset([pair]);o.allowed_symbols=frozenset([pair])
    base=o.forex_cycle_input;entry=k.utc*1000+900000
    def provider():
        return dict(base,timing=dict(next_entry_ms=entry,candle_asof_ms=k.utc*1000))
    async def refetch(source):await runtime.collect(h,next(s for s in runtime.sources if s.id==source))
    a=ForexPreparedContext(provider,news_context=LocalSourceContext(runtime.db,asset_class='forex'),calendar_runtime=cal,utc_clock=lambda:k.utc,news_refetch=refetch)
    o.forex_cycle_input=a
    return o,c,f,k,h,cal,runtime,a,base

@pytest.mark.asyncio
async def test_prep_final_hit_reuse_and_fresh_votes(tmp_path,monkeypatch):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch)
    try:
        p=await a();before=p['contexts']['analyst_news']['forex_news_packet']['agent_evidence']['accepted'];assert len(h.calls)==3
        await o.run_cycle();k.advance(180);await o.run_cycle();k.advance(660)
        c.response=json.dumps(dict(direction='PUT',confidence=.5,rationale='fresh final'))
        await o.run_cycle();assert len(c.calls)==18 and len(h.calls)==3
        p=await a();assert p['contexts']['analyst_news']['forex_news_packet']['agent_evidence']['accepted']==before
        assert base['contexts']['analyst_news']['forex_news_packet']==['fixture-source']
        votes=json.loads(o.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_decision' ORDER BY rowid DESC LIMIT 1").fetchone()[0])['votes']
        assert all(v['action']=='PUT' for v in votes if v['status']=='available')
        assert f.buy.call_count==0 and o.executor.execute.await_count==0
    finally:r.close()

@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['ok','failure','invalid'])
async def test_calendar_expiry_refetch_and_failclosed(tmp_path,monkeypatch,mode):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch,ttl=180)
    try:
        await a();assert len(h.calls)==3;k.advance(179);await a();assert len(h.calls)==3
        k.advance(1);h.fail=mode=='failure';h.invalid=mode=='invalid';p=await a();assert len(h.calls)==6
        data=p['contexts']['analyst_news'].get('official_calendar_context',{})
        assert bool(data)==(mode=='ok')
        if data:assert all(v[0]['observed']==k.utc for v in data.values())
        assert f.buy.call_count==0
    finally:r.close()

@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['ok','failure','invalid'])
async def test_news_expiry_real_collect_refetch(tmp_path,monkeypatch,mode):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch,ttl=10000,pair='frxGBPUSD')
    try:
        await a();initial=len(h.calls);k.advance(3590);await a();assert len(h.calls)==initial
        k.advance(1);h.fail=mode=='failure';h.invalid=mode=='invalid';p=await a()
        assert len(h.calls)==initial+1
        news=p['contexts']['analyst_news'].get('forex_news_packet')
        assert bool(news)==(mode=='ok')
        if news:
            assert news['agent_evidence']['accepted'][0]['fetched_at']==k.utc
        # Fresh horizon for isolated run; current provider entry already elapsed otherwise.
        packet=p;packet['timing']['next_entry_ms']=k.utc*1000+60000;o.forex_cycle_input=packet
        await o.run_cycle();assert len(c.calls)==(6 if mode=='ok' else 5)
        assert f.buy.call_count==0
    finally:r.close()

@pytest.mark.asyncio
async def test_publication_expiry_refetch_and_deepcopy(tmp_path,monkeypatch):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch)
    try:
        r.conn.execute('UPDATE source_items SET published_epoch=?,fetched_at=?',(k.utc-21600,k.utc));r.conn.commit()
        p=await a();assert len(h.calls)==5  # two RSS + three calendar
        packet=p['contexts']['analyst_news']['forex_news_packet'];assert packet['news_items']
        assert all(x['observed_at']==k.utc for x in packet['agent_evidence']['accepted'])
        p['contexts']['analyst_news']['official_calendar_context']['ECB'][0]['observed']=-1
        assert (await a())['contexts']['analyst_news']['official_calendar_context']['ECB'][0]['observed']==k.utc
    finally:r.close()

@pytest.mark.asyncio
async def test_slow_refresh_rechecks_other_source_expiry(tmp_path,monkeypatch):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch,ttl=1)
    try:
        old=h.get
        async def slow(url):
            response=await old(url);k.advance(2);return response
        h.get=slow
        p=await a();data=p['contexts']['analyst_news']['official_calendar_context']
        assert set(data)=={'BEA'}  # Earlier successes expired during later requests.
    finally:r.close()

@pytest.mark.asyncio
async def test_non_demo_rejected_before_any_source_call(tmp_path,monkeypatch):
    o,c,f,k,h,cal,r,a,base=fixture(tmp_path,monkeypatch)
    try:
        base['trusted_scope']['environment']='real'
        with pytest.raises(ValueError,match='demo forex'):await a()
        assert not h.calls and not c.calls
    finally:r.close()
