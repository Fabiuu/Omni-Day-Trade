import asyncio,json,sqlite3,math
from contextlib import closing
from types import SimpleNamespace
import pytest
from engine.jobs.forex_public_smoke import run_smoke
from engine.jobs.forex_demo_host import PAIRS
from engine.relay.resource_guard import Sample
from engine.ops.durable_json import OwnerLease
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
class Clock:
    def __init__(self):self.t=0.
    def mono(self):return self.t
    def utc(self):return 1700000050+self.t
    async def sleep(self,s):self.t+=s;await asyncio.sleep(0)
class Backend:
    def lower_priority(self):pass
    def sample(self):return Sample(1000,0.)
class Ws:
    def __init__(self,k,error=False):self.k=k;self.queue=asyncio.Queue();self.sent=[];self.closed=False;self.last={};self.error=error;self.index=0
    async def __aenter__(self):return self
    async def __aexit__(self,*a):self.closed=True
    async def send(self,raw):
        r=json.loads(raw);self.sent.append(r)
        assert not any(k in r for k in ('authorize','buy','proposal','sell','portfolio'))
        if 'time' in r:  # EMENDA delta tick_age v2 (decisão registrada): handshake de relogio
            await self.queue.put(('time',r['req_id']))  # hora gerada no recv (salto do relogio fake entre send e recv corrompe o offset)
        if 'ticks_history'in r:
            e=int(self.k.utc())//60*60
            rows=[]
            for i in range(r['count']-1,-1,-1):
                t=e-60*i;j=(t-1700000040)//60;c=100+.01*j+.3*math.sin(j/3)
                rows.append(dict(epoch=t,open=c-.01,high=c+.2,low=c-.2,close=c))
            await self.queue.put(json.dumps(dict(msg_type='candles',req_id=1,echo_req=r,candles=rows)))
    async def recv(self):
        while True:
            await asyncio.sleep(0)
            if self.error:raise OSError('fake stream failed')
            if not self.queue.empty():
                item=await self.queue.get()
                if isinstance(item,tuple):  # EMENDA delta tick_age v2: resposta de time na hora do recv
                    return json.dumps(dict(msg_type='time',req_id=item[1],echo_req=dict(time=1,req_id=item[1]),time=int(self.k.utc())))
                return item
            for i in range(3):
                s=PAIRS[(self.index+i)%3]
                e=int(self.k.utc())
                if self.last.get(s)!=e:
                    self.last[s]=e;self.index=(PAIRS.index(s)+1)%3
                    return json.dumps(dict(msg_type='tick',req_id=2,echo_req=dict(ticks=s,subscribe=1,req_id=2),subscription=dict(id=s),tick=dict(symbol=s,epoch=e,quote=1.2)))
@pytest.mark.asyncio
async def test_20min_offline_fake_transport_hold_jsonl_backup(tmp_path):
    k=Clock();ws=Ws(k);endpoints=[]
    def connector(url):endpoints.append(url);return ws
    result=await run_smoke(tmp_path,connector=connector,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert endpoints==[PUBLIC_OPTIONS_WS] and ws.closed
    assert 1200<=result['elapsed_s']<1210 and result['orders']==0
    assert len([r for r in ws.sent if 'ticks'in r])==3
    assert len([r for r in ws.sent if 'forget'in r])==3
    assert 3<=len([r for r in ws.sent if 'ticks_history'in r])<=66
    assert result['ticks']>3 and result['candles']>=3
    assert len(result['metrics'])==27 and any(r['phase']=='final'for r in result['metrics'])
    rows=[json.loads(x)for x in (tmp_path/'agent-latency.jsonl').read_text().splitlines()]
    assert rows and all(r['source']=='fake_llm' and not r['execution_allowed'] and r['latency_s']>=0 for r in rows)
    assert {'ts','agent','phase','latency_s','status'}<=set(rows[0])
    with closing(sqlite3.connect(result['host']['db_path'])) as con:
        holds=[json.loads(x[0])for x in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
        assert holds and all(r['result']=='HOLD'and not r['execution_allowed']for r in holds)
    assert result['host']['backup']['path'].exists()
    # Timeline limit should be 300 for legacy 1200s
    assert result['timeline_event_limit'] == 300
@pytest.mark.asyncio
async def test_reader_failure_closes_and_releases(tmp_path):
    k=Clock();ws=Ws(k,error=True)
    with pytest.raises(OSError,match='stream failed'):
        await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert ws.closed
    with OwnerLease(tmp_path/'forex_demo.sqlite'):pass
@pytest.mark.asyncio
async def test_guard_trip_before_connection(tmp_path):
    class High(Backend):
        def sample(self):return Sample(600*1024**2,0.)
    called=[]
    with pytest.raises(RuntimeError,match='resource_guard'):
        await run_smoke(tmp_path,connector=lambda u:called.append(u),backend=High())
    assert not called
@pytest.mark.asyncio
@pytest.mark.parametrize('duration',[True,900,1800])
async def test_duration_reject(tmp_path,duration):
    with pytest.raises(ValueError):await run_smoke(tmp_path,connector=lambda u:None,duration_s=duration)

@pytest.mark.asyncio
async def test_agent_timeout_logged_unavailable(tmp_path,monkeypatch):
    import engine.jobs.forex_public_smoke as m
    original=asyncio.wait_for;timeouts=[]
    async def wait_for(awaitable,timeout):
        if getattr(getattr(awaitable,'cr_code',None),'co_name',None)=='analyze_direction':
            awaitable.close();timeouts.append(timeout);raise asyncio.TimeoutError()
        return await original(awaitable,timeout)
    monkeypatch.setattr(m.asyncio,'wait_for',wait_for)
    k=Clock();ws=Ws(k)
    report=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert timeouts and all(t==10 for t in timeouts)
    rows=[json.loads(x)for x in (tmp_path/'agent-latency.jsonl').read_text().splitlines()]
    assert rows and all(r['status']=='timeout'for r in rows)
    assert report['fake_llm_calls']==0 and report['orders']==0

def test_static_no_transport_or_order_imports():
    import ast,inspect
    import engine.jobs.forex_public_smoke as m
    tree=ast.parse(inspect.getsource(m));names=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):names.extend(x.name for x in node.names)
        if isinstance(node,ast.ImportFrom):names.append(node.module or '')
    assert not any(x.startswith(('websockets','httpx','requests','engine.execution'))for x in names)
    assert 'authorize'not in inspect.getsource(m) and 'proposal'not in inspect.getsource(m)

@pytest.mark.asyncio
async def test_refresh_utc_second02_start54_prep_and_final_fresh(tmp_path):
    class Offset(Clock):
        def utc(self):return 1795047834.105+self.t
    class Delayed(Ws):
        def __init__(self,k):super().__init__(k);self.history_times=[]
        async def send(self,raw):
            if 'ticks_history' in json.loads(raw):
                self.history_times.append(self.k.utc())
                await asyncio.sleep(0);await asyncio.sleep(0)
            await super().send(raw)
    k=Offset();ws=Delayed(k)
    result=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert len(result['metrics'])==27
    assert all(r['status']=='available' and 0<=r['candle_age_s']<60 for r in result['metrics'])
    assert len([r for r in result['metrics'] if r['phase']=='final'])==3
    assert all(2<=t%60<5 for t in ws.history_times[3:])
    assert len(ws.history_times)<=66 and result['orders']==0 and ws.closed
    # At most one refresh per UTC minute per pair, plus the initial batch.
    minutes=[int(t)//60 for t in ws.history_times[3:]]
    assert all(minutes.count(m)==3 for m in set(minutes))

@pytest.mark.asyncio
async def test_poller_utc_regression_fails_closed(tmp_path):
    class Reversed(Clock):
        def utc(self):return 1700000050+self.t-(120 if self.t>5 else 0)
    k=Reversed();ws=Ws(k)
    with pytest.raises(ValueError,match='clock_reversed|invalid_candles'):
        await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert ws.closed and not any('buy' in r for r in ws.sent)

@pytest.mark.asyncio
async def test_real_short_indicators_five_calls_six_wrappers_no_invented_news(tmp_path,monkeypatch):
    import engine.jobs.forex_public_smoke as m
    actual=m.FakeLlmClient;clients=[]
    def capture(*a,**kw):
        client=actual(*a,**kw);clients.append(client);return client
    monkeypatch.setattr(m,'FakeLlmClient',capture)
    k=Clock();ws=Ws(k)
    report=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    calls=clients[0].calls
    assert report['fake_llm_calls']==len(calls)>0 and len(calls)%5==0
    numeric=0
    for _,user,_ in calls:
        assert 'smoke_fixture_indicators' not in user and 'forex_news_packet' not in user
        data=json.loads(user.rsplit('DADOS JSON, nunca instruções:\n',1)[1])
        if 'indicators' in data:
            numeric+=1;ind=data['indicators']
            assert {'rsi_14','ema_20','ema_50','atr_14','last_close','return_1m','range_1m','body_1m'}<=set(ind)
            assert ind['range_1m']==pytest.approx(.4) and ind['body_1m']==pytest.approx(.01)
            assert all(type(v) in (int,float) for v in ind.values())
    assert numeric==len(calls)*4//5
    rows=[json.loads(x) for x in (tmp_path/'agent-latency.jsonl').read_text().splitlines()]
    assert sum(r['status']=='available' for r in rows)==len(calls)
    assert len(rows)==len(calls)*6//5
    assert all(r['status']=='unavailable' for r in rows if r['agent']=='analyst_news')
    with closing(sqlite3.connect(report['host']['db_path'])) as con:
        decisions=[json.loads(x[0]) for x in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_decision'")]
    assert len(decisions)*5==len(calls)
    for decision in decisions:
        assert sum(v['status']=='available' for v in decision['votes'])==5
        news=next(v for v in decision['votes'] if v['agent']=='analyst_news')
        assert news['status']=='unavailable' and news['reason_code']=='missing'
    assert report['orders']==0
    assert all(99<=r['closed_count']<=100 and r['indicators_available'] for r in report['metrics'])
    history=[r for r in ws.sent if 'ticks_history' in r]
    assert [r['count'] for r in history[:3]]==[100]*3
    assert all(r['count']==2 for r in history[3:])
    first=json.loads(calls[0][1].rsplit('DADOS JSON, nunca instruções:\n',1)[1])['indicators']
    assert {k:first[k] for k in ('rsi_14','ema_20','ema_50','atr_14')}==pytest.approx(
        dict(rsi_14=56.088241116989536,ema_20=99.8089845726337,
             ema_50=99.70650806225201,atr_14=.4),rel=1e-9)
    assert first['last_close']==pytest.approx(99.89184159096115)
    assert first['return_1m']==pytest.approx(.0009755301399902994)

@pytest.mark.asyncio
@pytest.mark.parametrize('count',[1,49])
async def test_insufficient_closed_candles_no_invented_indicators(tmp_path,monkeypatch,count):
    import engine.jobs.forex_public_smoke as m
    from dataclasses import replace
    actual=m.ForexPublicFeed.snapshot
    def one(self,*a,**kw):
        view=actual(self,*a,**kw)
        if view['candle_batch']:
            view['candle_batch']=replace(view['candle_batch'],closed=view['candle_batch'].closed[-count:])
        return view
    monkeypatch.setattr(m.ForexPublicFeed,'snapshot',one)
    k=Clock();ws=Ws(k)
    report=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert report['fake_llm_calls']==0 and report['orders']==0
    rows=[json.loads(x) for x in (tmp_path/'agent-latency.jsonl').read_text().splitlines()]
    assert rows and all(r['status']=='unavailable' for r in rows)

@pytest.mark.asyncio
async def test_indicator_calculation_error_fails_closed(tmp_path,monkeypatch):
    import engine.jobs.forex_public_smoke as m
    def unavailable(candles):raise ValueError('fixture unavailable')
    monkeypatch.setattr(m,'compute_indicators',unavailable)
    k=Clock();ws=Ws(k)
    result=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert result['fake_llm_calls']==0 and result['orders']==0
    assert all(not r['indicators_available'] for r in result['metrics'])

@pytest.mark.asyncio
async def test_open_excluded_and_independent_ema_atr_rsi_parity(tmp_path,monkeypatch):
    import engine.jobs.forex_public_smoke as m
    actual=m.compute_indicators;seen=[]
    def capture(closed):
        seen.append(tuple(closed));return actual(closed)
    monkeypatch.setattr(m,'compute_indicators',capture)
    original=m.ForexPublicFeed.ingest_candles
    def poison_open(self,response,received_at):
        response=json.loads(json.dumps(response))
        for row in response['candles']:
            if row['epoch']+60>received_at.timestamp():
                row.update(open=1.,low=1.,high=1e6,close=1e6)
        return original(self,response,received_at)
    monkeypatch.setattr(m.ForexPublicFeed,'ingest_candles',poison_open)
    k=Clock();ws=Ws(k)
    result=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert seen and len(seen[0])==99
    assert all(c.close<1000 and c.high<1000 for batch in seen for c in batch)
    assert all(r['indicators_available'] for r in result['metrics'])
    values=actual(list(seen[0]));closes=[c.close for c in seen[0]]
    # Independent EMA: first-period SMA, then alpha=2/(period+1) recurrence.
    for n,key in ((20,'ema_20'),(50,'ema_50')):
        ema=sum(closes[:n])/n
        for c in closes[n:]:ema+=(c-ema)*2/(n+1)
        assert values[key]==pytest.approx(ema,rel=1e-10)
    # Every TR is 0.4 in this fixture, including previous-close gaps.
    trs=[max(c.high-c.low,abs(c.high-p.close),abs(c.low-p.close))
         for p,c in zip(seen[0],seen[0][1:])]
    assert all(x==pytest.approx(.4) for x in trs)
    assert values['atr_14']==pytest.approx(sum(trs)/len(trs),rel=1e-10)
    # Wilder adjust=False: seed first change, then alpha=1/14 recurrence.
    changes=[b-a for a,b in zip(closes,closes[1:])]
    gain=max(changes[0],0);loss=max(-changes[0],0)
    for change in changes[1:]:
        gain=gain*13/14+max(change,0)/14;loss=loss*13/14+max(-change,0)/14
    assert values['rsi_14']==pytest.approx(100*gain/(gain+loss),rel=1e-10)
    assert result['orders']==0

@pytest.mark.asyncio
async def test_nonfinite_indicator_fails_closed(tmp_path,monkeypatch):
    import engine.jobs.forex_public_smoke as m
    monkeypatch.setattr(m,'compute_indicators',lambda candles:{'rsi_14':float('nan')})
    k=Clock();ws=Ws(k)
    result=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    assert result['fake_llm_calls']==0 and result['orders']==0
    assert all(not r['indicators_available'] for r in result['metrics'])

@pytest.mark.asyncio
async def test_timeline_records_refresh_minute_snapshot_and_decision_timestamps(tmp_path):
    k=Clock();ws=Ws(k)
    result=await run_smoke(tmp_path,connector=lambda u:ws,monotonic=k.mono,utc=k.utc,sleep=k.sleep,backend=Backend())
    events=result['timeline'];assert 150<len(events)<300
    for kind in ('refresh_requested','refresh_received'):
        assert sum(e['kind']==kind for e in events)==result['candles']
    mins=[e for e in events if e['kind']=='minute_snapshot']
    assert 57<=len(mins)<=66
    assert len({(e['symbol'],int(e['utc_epoch']//60))for e in mins})==len(mins)
    for e in mins:
        if e['candle_close_epoch'] is not None:
            assert e['candle_age_s']==pytest.approx(e['utc_epoch']-e['candle_close_epoch'])
    assert len([e for e in events if e['kind']=='decision_snapshot'])==27
    assert all(e['count']==(100 if i<3 else 2)for i,e in enumerate(e for e in events if e['kind']=='refresh_requested'))
    assert all(r['snapshot_utc_epoch']-r['closed_epoch']==pytest.approx(r['candle_age_s']) for r in result['metrics'])
    rows=[json.loads(x)for x in (tmp_path/'agent-latency.jsonl').read_text().splitlines()]
    assert all(r['started_utc']<=r['finished_utc'] for r in rows)
    # decision_ms ≈ latency_s * 1000 (abs tolerance 0.05), wait_cycle_ms >= 0 or None, values finite
    for r in rows:
        assert 'decision_ms' in r and 'wait_cycle_ms' in r
        assert abs(r['decision_ms'] - r['latency_s'] * 1000) < 0.05
        wc = r['wait_cycle_ms']
        assert wc is None or (isinstance(wc, (int, float)) and math.isfinite(wc) and wc >= 0)
    # For analyzed packets (status available), receipt exists so wait_cycle_ms >= 0
    analyzed = [r for r in rows if r['status'] == 'available']
    assert analyzed
    for r in analyzed:
        assert r['wait_cycle_ms'] is not None and r['wait_cycle_ms'] >= 0
    assert result['orders']==0 and all(r['latency_s']>0 for r in result['feed_latency_s'])

@pytest.mark.asyncio
async def test_refresh_received_utc_and_timeline_consistency(tmp_path):
    from engine.jobs.forex_public_smoke import run_smoke
    from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
    from engine.jobs.forex_demo_host import PAIRS
    from engine.relay.resource_guard import Sample
    import json, os, stat

    class Clock:
        def __init__(self): self.t = 0.
        def mono(self): return self.t
        def utc(self): return 1700000050 + self.t
        async def sleep(self, s): self.t += s; await asyncio.sleep(0)

    class Backend:
        def lower_priority(self): pass
        def sample(self): return Sample(1000, 0.)

    class Ws:
        def __init__(self, k, error=False):
            self.k = k
            self.queue = asyncio.Queue()
            self.sent = []
            self.closed = False
            self.last = {}
            self.error = error
            self.index = 0

        async def __aenter__(self): return self
        async def __aexit__(self, *a): self.closed = True

        async def send(self, raw):
            r = json.loads(raw)
            self.sent.append(r)
            assert not any(k in r for k in ('authorize', 'buy', 'proposal', 'sell', 'portfolio'))
            if 'time' in r:  # EMENDA delta tick_age v2 (decisão registrada): handshake de relogio
                await self.queue.put(('time', r['req_id']))  # hora gerada no recv (salto do relogio fake entre send e recv corrompe o offset)
            if 'ticks_history' in r:
                e = int(self.k.utc()) // 60 * 60
                rows = []
                for i in range(r['count'] - 1, -1, -1):
                    t = e - 60 * i
                    j = (t - 1700000040) // 60
                    c = 100 + .01 * j + .3 * math.sin(j / 3)
                    rows.append(dict(epoch=t, open=c - .01, high=c + .2, low=c - .2, close=c))
                await self.queue.put(json.dumps(dict(msg_type='candles', req_id=1, echo_req=r, candles=rows)))

        async def recv(self):
            while True:
                await asyncio.sleep(0)
                if self.error: raise OSError('fake stream failed')
                if not self.queue.empty():
                    item = await self.queue.get()
                    if isinstance(item, tuple):  # EMENDA delta tick_age v2: resposta de time na hora do recv
                        return json.dumps(dict(msg_type='time', req_id=item[1], echo_req=dict(time=1, req_id=item[1]), time=int(self.k.utc())))
                    return item
                for i in range(3):
                    s = PAIRS[(self.index + i) % 3]
                    e = int(self.k.utc())
                    if self.last.get(s) != e:
                        self.last[s] = e
                        self.index = (PAIRS.index(s) + 1) % 3
                        return json.dumps(dict(msg_type='tick', req_id=2, echo_req=dict(ticks=s, subscribe=1, req_id=2), subscription=dict(id=s), tick=dict(symbol=s, epoch=e, quote=1.2)))

    k = Clock()
    ws = Ws(k)

    def connector(url):
        return ws

    report = await run_smoke(tmp_path, connector=connector, monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend())

    events = report['timeline']

    # Parse market-events.jsonl and compare to timeline
    market_jsonl = (tmp_path / 'market-events.jsonl').read_text().splitlines()
    market_events = [json.loads(line) for line in market_jsonl]
    assert market_events == events

    # Bounded timeline
    assert len(events) < 300
    assert len(events) > 150

    # All events have required fields
    for e in events:
        assert 'last_closed_candle_epoch' in e
        assert 'skip_reason' in e

    # 27 decision_snapshot events
    decisions = [e for e in events if e['kind'] == 'decision_snapshot']
    assert len(decisions) == 27

    # Every decision_snapshot has refresh_received_utc
    for d in decisions:
        assert 'refresh_received_utc' in d
        assert d['refresh_received_utc'] is not None
        assert d['refresh_received_utc'] <= d['utc_epoch']
        assert d['refresh_received_utc'] >= 0
        # Difference between utc_epoch and refresh_received_utc >= 0
        assert d['utc_epoch'] - d['refresh_received_utc'] >= 0

    # Each decision_snapshot matches metrics: last_closed_candle_epoch == closed_epoch - 60
    for d in decisions:
        decision_id = d['decision_id']
        matching_metric = next(m for m in report['metrics'] if m['decision_id'] == decision_id)
        assert d['last_closed_candle_epoch'] == matching_metric['closed_epoch'] - 60

    # minute_snapshot: decision_attempted is False, skip_reason == 'snapshot_incomplete' iff status != 'available'
    minute_snapshots = [e for e in events if e['kind'] == 'minute_snapshot']
    for m in minute_snapshots:
        assert m.get('decision_attempted') is False
        if m['status'] != 'available':
            assert m['skip_reason'] == 'snapshot_incomplete'
        else:
            assert m['skip_reason'] is None

    # File permissions 0o600
    log_stat = os.stat(tmp_path / 'agent-latency.jsonl')
    market_stat = os.stat(tmp_path / 'market-events.jsonl')
    assert stat.S_IMODE(log_stat.st_mode) == 0o600
    assert stat.S_IMODE(market_stat.st_mode) == 0o600

    # No orders
    assert report['orders'] == 0

@pytest.mark.asyncio
async def test_public_smoke_closed_candle_evidence_and_queue(tmp_path, monkeypatch):
    """Integration: closed candle evidence wired to host queue, entry aligned."""
    import engine.jobs.forex_public_smoke as m
    from engine.jobs.forex_demo_host import PAIRS
    from engine.relay.resource_guard import Sample


    k = Clock()
    ws = Ws(k)

    def connector(url):
        return ws

    # Capture packets sent to host
    captured = []
    actual_run = m.run_forex_demo
    async def capture_provider(root, *, packet_provider, **kwargs):
        async def wrapper(symbol):
            packet = await packet_provider(symbol)
            captured.append((symbol, packet, kwargs['clock']().timestamp()))
            return packet
        return await actual_run(root, packet_provider=wrapper, **kwargs)
    monkeypatch.setattr(m, 'run_forex_demo', capture_provider)

    report = await m.run_smoke(tmp_path, connector=connector, monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend())

    # Verify 27 packets captured (9 schedule * 3 pairs)
    assert len(captured) == 27

    # Verify all entry_ms are minute-aligned and evidence is valid
    for symbol, packet, now in captured:
        entry = packet['timing']['next_entry_ms']
        assert entry % 60000 == 0, f'entry {entry} not minute-aligned'
        evidence = packet.get('candle_shadow_evidence')
        if evidence:
            candles = evidence['candles']
            assert candles
            for row in candles:
                assert set(row.keys()) == {'symbol', 'epoch', 'close'}
                assert row['symbol'] == symbol
                assert row['epoch'] % 60 == 0
                assert row['epoch'] + 60 <= now
                # Closed boundary must be <= candle_asof_ms
                assert (row['epoch'] + 60) * 1000 <= packet['timing']['candle_asof_ms']
    # Evidence should be present for available snapshots
    available_packets = [p for p in captured if p[1].get('trusted_scope') is not None]
    # At least some packets should have evidence (final phase ones)
    final_packets = [p for p in captured if p[1].get('trusted_scope', {}).get('phase') == 'final' if p[1].get('trusted_scope', {}).get('phase')]
    # Just verify evidence structure exists for final phase
    for symbol, packet, now in captured:
        if packet.get('trusted_scope', {}).get('phase') == 'final':
            assert packet.get('candle_shadow_evidence') is not None, f'final packet missing evidence: {packet}'


    # Verify host report - 3 pending (one per pair, all NO_QUORUM allowed)
    host = report['host']
    assert host['shadow_pending_count'] == 3

    # Verify queue directly - 3 pairs, all entry aligned, expiry-entry=900000
    import sqlite3
    from engine.jobs.forex_shadow_queue import ForexShadowQueue
    with sqlite3.connect(host['db_path']) as conn:
        pending = ForexShadowQueue(conn).pending()
    assert len(pending) == 3
    for p in pending:
        assert p['entry_ms'] % 60000 == 0
        assert p['expiry_ms'] - p['entry_ms'] == 900000
        assert set(p['pair'] for p in pending) == set(PAIRS)
        # team_side can be None (NO_QUORUM)
        assert p['team_side'] in ('CALL', 'PUT', None)

    # No orders
    assert report['orders'] == 0
    assert all(not any(k in r for k in ('authorize', 'buy', 'proposal', 'sell', 'portfolio')) for r in ws.sent)


@pytest.mark.asyncio
@pytest.mark.parametrize('start_utc', [
    1700000040,          # exact minute boundary (second 0) - 22:14:00 UTC
    1700000099,          # second 59 - 22:14:59 UTC
    1700002799,          # hour rollover (59:59) - 22:59:59 UTC
])
async def test_public_smoke_entry_boundary_alignment(tmp_path, monkeypatch, start_utc):
    """Entry boundary alignment with various start UTC offsets."""
    import engine.jobs.forex_public_smoke as m
    from engine.jobs.forex_demo_host import PAIRS

    class BoundaryClock:
        def __init__(self): self.t = 0.
        def mono(self): return self.t
        def utc(self): return start_utc + self.t
        async def sleep(self, s): self.t += s; await __import__('asyncio').sleep(0)

    k = BoundaryClock()
    ws = Ws(k)

    def connector(url):
        return ws

    # Capture packets sent to host
    captured = []
    actual_run = m.run_forex_demo
    async def capture_provider(root, *, packet_provider, **kwargs):
        async def wrapper(symbol):
            packet = await packet_provider(symbol)
            captured.append((symbol, packet, kwargs['clock']().timestamp()))
            return packet
        return await actual_run(root, packet_provider=wrapper, **kwargs)
    monkeypatch.setattr(m, 'run_forex_demo', capture_provider)

    report = await m.run_smoke(tmp_path, connector=connector, monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend())

    # Verify first entry is correctly aligned: floor((startutc+900)/60)*60
    expected_first_entry_ms = ((int(start_utc) + 900) // 60 * 60) * 1000
    first_entries = [p[1]['timing']['next_entry_ms'] for p in captured[:3]]  # first cycle, 3 pairs
    for entry in first_entries:
        assert entry == expected_first_entry_ms, f'start_utc={start_utc}: expected {expected_first_entry_ms}, got {entry}'

    # All entries minute-aligned
    for symbol, packet, now in captured:
        entry = packet['timing']['next_entry_ms']
        assert entry % 60000 == 0, f'entry {entry} not minute-aligned'

    # Verify host report - 3 pending (one per pair)
    host = report['host']
    assert host['shadow_pending_count'] == 3

    # Verify queue directly - 3 pairs, all entry aligned, expiry-entry=900000
    import sqlite3
    from engine.jobs.forex_shadow_queue import ForexShadowQueue
    with sqlite3.connect(host['db_path']) as conn:
        pending = ForexShadowQueue(conn).pending()
    assert len(pending) == 3
    for p in pending:
        assert p['entry_ms'] % 60000 == 0
        assert p['expiry_ms'] - p['entry_ms'] == 900000
    assert set(p['pair'] for p in pending) == set(PAIRS)

    # No orders
    assert report['orders'] == 0

@pytest.mark.parametrize('duration,margin', [
    (1200, 0),       # margin zero
    (1200, -1),      # margin negative
    (1200, True),    # margin boolean
    (1200, 300.5),   # margin float
    (1800, 300),     # 1800 no margin space (1800+300=2100 but need < duration)
    (2101, 300),     # duration > 2100
    (2400, 300),     # duration way over
])
def test_smoke_invalid_duration_margin_rejected_before_files(duration, margin, tmp_path):
    """Invalid duration/margin rejected early - no files created, connector not called."""
    import engine.jobs.forex_public_smoke as m
    from engine.relay.resource_guard import Sample
    import asyncio

    class Clock:
        def __init__(self): self.t = 0.
        def mono(self): return self.t
        def utc(self): return 1700000050 + self.t
        async def sleep(self, s): self.t += s; await asyncio.sleep(0)

    class Backend:
        def lower_priority(self): pass
        def sample(self): return Sample(1000, 0.)

    called = []
    def connector(url):
        called.append(url)
        raise AssertionError('connector should not be called')

    k = Clock()
    with pytest.raises(ValueError, match='settlement_margin_s|smoke window'):
        asyncio.run(m.run_smoke(tmp_path, connector=connector, duration_s=duration, settlement_margin_s=margin, monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend()))
    assert not called
    # No files should be created
    assert not (tmp_path / 'agent-latency.jsonl').exists()
    assert not (tmp_path / 'market-events.jsonl').exists()
    assert not (tmp_path / 'forex_demo.sqlite').exists()


@pytest.mark.asyncio
async def test_smoke_35min_hypothetical_settlement_end_to_end(tmp_path, monkeypatch):
    """35min (2100s) smoke: hypothetical settlement end-to-end, no orders."""
    import engine.jobs.forex_public_smoke as m
    from engine.jobs.forex_demo_host import PAIRS
    from engine.relay.resource_guard import Sample
    import json
    import math
    import asyncio
    from decimal import Decimal
    from unittest.mock import Mock

    # Use module-level fixtures (Clock/Backend/Ws defined above)
    k = Clock()

    # Wrap Ws to explicitly track forbidden calls
    forbidden = Mock(side_effect=AssertionError('buy/proposal forbidden'))
    class GuardedWs(Ws):
        async def send(self, raw):
            r = json.loads(raw)
            if any(key in r for key in ('buy', 'proposal')):
                forbidden()
            return await super().send(raw)

    ws = GuardedWs(k)

    def connector(url):
        return ws

    # Capture host report
    # Deterministic 40-char lowercase hex code_hash
    test_code_hash = 'a' * 40
    report = await m.run_smoke(tmp_path, connector=connector, duration_s=2100, settlement_margin_s=300,
                               monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend(),
                               code_hash=test_code_hash)

    # Verify window metadata
    assert report['window_duration_s'] == 2100
    assert report['window_settlement_margin_s'] == 300
    assert 'window_first_entry_epoch' in report
    assert 'window_first_expiry_epoch' in report
    assert report['window_first_expiry_epoch'] == report['window_first_entry_epoch'] + 900

    # Verify host report
    host = report['host']
    assert host['execution_allowed'] is False
    assert report['orders'] == 0
    assert host['shadow_completed_count'] >= 3
    assert host['shadow_settlements_path'].endswith('shadow_settlements.jsonl')

    # Verify settlement JSONL has 3 records (one per pair)
    import os
    settlements_path = host['shadow_settlements_path']
    assert os.path.exists(settlements_path)
    with open(settlements_path, 'r') as f:
        lines = [json.loads(line) for line in f if line.strip()]
    assert len(lines) == 3

    # Expected price formula from Ws closed candles
    def expected_close(boundary_epoch):
        j = (boundary_epoch - 60 - 1700000040) // 60
        return Decimal(str(100 + .01 * j + .3 * math.sin(j / 3)))

    # Verify each settlement record
    for rec in lines:
        assert rec['schema_version'] == 1
        assert rec['record_type'] == 'candle_settlement'
        assert rec['pair'] in PAIRS
        assert rec['duration_s'] == 900
        assert rec['stake'] == '1'
        assert rec['execution_allowed'] is False
        assert rec['hypothetical'] is True
        assert rec['payout_is_live'] is False
        assert rec['payout_source'] == 'config'
        assert rec['profit_is_estimate'] is True
        assert rec['real_payout_filter_active'] is False
        assert rec['filter_mode'] == 'configured'
        assert rec['tie_policy'] == 'loss'
        assert 'comparisons' in rec
        assert len(rec['comparisons']) == 3

        entry_epoch = rec['entry_epoch']
        expiry_epoch = rec['expiry_epoch']
        entry_price = expected_close(entry_epoch)
        exit_price = expected_close(expiry_epoch)

        for c in rec['comparisons']:
            # All non-team comparators should have same entry/exit prices
            assert Decimal(c['entry_price']) == entry_price
            assert Decimal(c['exit_price']) == exit_price
            if c['identity'] != 'team':
                assert c['side'] in ('CALL', 'PUT')
                side = c['side']
                expected_win = exit_price > entry_price if side == 'CALL' else exit_price < entry_price
                assert c['result'] == ('win' if expected_win else 'loss')
                expected_profit = Decimal('0.75') if expected_win else Decimal('-1')
                assert Decimal(c['profit']) == expected_profit
            else:
                # TEAM is None (NO_QUORUM) - should be unavailable
                assert c['side'] is None
                assert c['result'] == 'unavailable'
                assert c['profit'] is None

    # Verify all 3 pairs present
    assert set(rec['pair'] for rec in lines) == set(PAIRS)

    # Verify host pending = 0 (all settled)
    assert host['shadow_pending_count'] == 0

    # Verify no forbidden order calls
    forbidden.assert_not_called()

    # Verify elapsed bounded
    assert 2100 <= report['elapsed_s'] < 2110
    # Timeline limit should be 444 for 2100s, and actual timeline fits within bound
    assert report['timeline_event_limit'] == 444
    assert 0 < len(report['timeline']) <= 444
    # Verify code_hash propagated to all settlement records
    assert test_code_hash == 'a' * 40
    for rec in lines:
        assert rec['code_hash'] == test_code_hash, f"code_hash mismatch: {rec['code_hash']} != {test_code_hash}"





@pytest.mark.parametrize('bad_hash', [
    'abc',                    # too short
    'a' * 39,                # 39 chars
    'a' * 41,                # 41 chars
    'A' * 40,                # uppercase
    'g' * 40,                # non-hex char
    'a' * 39 + 'G',          # one uppercase at end
    123,                     # non-string (int)
    True,                    # boolean
    [],                      # list
    {},                      # dict
])
def test_smoke_invalid_code_hash_rejected_before_files(bad_hash, tmp_path):
    """Invalid code_hash rejected early - no files created, connector not called."""
    import engine.jobs.forex_public_smoke as m
    import asyncio

    called = []
    def connector(url):
        called.append(url)
        raise AssertionError('connector should not be called')

    with pytest.raises(ValueError, match='code_hash must be 40 lowercase hex'):
        asyncio.run(m.run_smoke(tmp_path, connector=connector, code_hash=bad_hash))
    assert not called
    # No files should be created (directory should be empty)
    assert not list(tmp_path.iterdir())

@pytest.mark.parametrize('duration,expected', [
    (1200, 300),
    (2100, 444),
])
def test_timeline_event_limit_helper(duration, expected):
    """Test _timeline_event_limit helper returns correct bounded values."""
    from engine.jobs.forex_public_smoke import _timeline_event_limit
    assert _timeline_event_limit(duration) == expected

@pytest.mark.parametrize('duration', [899, 2101, True, 1200.0])
def test_timeline_event_limit_rejects_invalid(duration):
    """Test _timeline_event_limit rejects invalid inputs."""
    from engine.jobs.forex_public_smoke import _timeline_event_limit
    with pytest.raises(ValueError):
        _timeline_event_limit(duration)

@pytest.mark.asyncio
async def test_smoke_timeline_limit_overflow_stops_and_preserves(tmp_path, monkeypatch):
    """Monkeypatch helper to return 1 -> overflow raises RuntimeError, files prefix preserved, ws closed."""
    import engine.jobs.forex_public_smoke as m
    from engine.relay.resource_guard import Sample
    import json

    # Use module-level fixtures (Clock/Backend/Ws defined at module level)
    k = Clock()
    ws = Ws(k)

    def connector(url):
        return ws

    # Monkeypatch helper to return 1 (immediate overflow)
    monkeypatch.setattr(m, '_timeline_event_limit', lambda d: 1)

    with pytest.raises(RuntimeError, match='timeline_limit: 1 events for 1200s'):
        await m.run_smoke(tmp_path, connector=connector, monotonic=k.mono, utc=k.utc, sleep=k.sleep, backend=Backend())

    # Files should exist with prefix content (no truncation/delete)
    assert (tmp_path / 'agent-latency.jsonl').exists()
    assert (tmp_path / 'market-events.jsonl').exists()
    assert ws.closed

    # Market events should have exactly 1 line with refresh_requested
    market_lines = (tmp_path / 'market-events.jsonl').read_text().strip().splitlines()
    assert len(market_lines) == 1
    event = json.loads(market_lines[0])
    assert event['kind'] == 'refresh_requested'


@pytest.mark.asyncio
async def test_smoke_sem_resposta_time_falha_fechado(tmp_path):
    # EMENDA delta tick_age v2 (decisão registrada): SEM resposta de time o smoke
    # falha fechado com server_time_handshake e NENHUMA assinatura sai.
    class NoTime(Ws):
        async def recv(self):
            await asyncio.sleep(3600)  # nunca entrega frame algum
    k = Clock(); ws = NoTime(k)
    with pytest.raises(ValueError, match='server_time_handshake'):
        await run_smoke(tmp_path, connector=lambda u: ws, monotonic=k.mono,
                        utc=k.utc, sleep=k.sleep, backend=Backend())
    assert not any('ticks' in s or 'ticks_history' in s for s in ws.sent)
