import importlib.util
import json
from pathlib import Path
import time
from types import SimpleNamespace
import pytest
from engine.data.current_public_stream import tick_subscription_request
SPEC=importlib.util.spec_from_file_location('pilot',Path(__file__).parents[1]/'scripts/pilot_current_public_stream.py')
pilot=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(pilot)

class FakeSocket:
    def __init__(self):self.sent=[];self.n=0
    async def send(self,raw):self.sent.append(json.loads(raw))
    async def recv(self):
        if self.sent[-1].get('forget'):return json.dumps({'req_id':900,'forget':1})
        self.n+=1
        if self.n>1:raise RuntimeError('simulated_disconnect')
        return json.dumps(dict(msg_type='tick',req_id=2,echo_req=tick_subscription_request(),subscription={'id':'test'},tick=dict(epoch=int(time.time()),quote=542.0,symbol='R_100')))
class Connector:
    def __init__(self):self.calls=[];self.ws=FakeSocket();self.closed=False
    def __call__(self,*args,**kwargs):self.calls.append((args,kwargs));return self
    async def __aenter__(self):return self.ws
    async def __aexit__(self,*args):self.closed=True

@pytest.fixture(autouse=True)
def bounded_resource_fixture(monkeypatch):
    # Transport tests must not depend on the peak RSS of earlier ML tests in
    # the same pytest process. Production resource guards stay unchanged.
    monkeypatch.setattr(pilot.resource,'getrusage',lambda _:SimpleNamespace(ru_maxrss=128*1024))
    monkeypatch.setattr(pilot.shutil,'disk_usage',lambda _:SimpleNamespace(free=1024**3))


@pytest.mark.asyncio
async def test_single_connection_subscription_and_cleanup_without_retry(tmp_path):
    c=Connector();out=tmp_path/'report.json'
    r=await pilot.run_pilot(out,connector=c)
    assert len(c.calls)==1 and c.closed
    assert c.calls[0][1]['proxy'] is None and c.calls[0][1]['ping_interval'] is None
    assert c.ws.sent==[tick_subscription_request(),{'forget':'test','req_id':900}]
    assert r['ticks']==1 and r['forget_ack'] and r['stop_reason']=='transport_failure'
    assert not r['active'] and not r['closed_candles'] and r['open_candle_not_flushed']
    assert json.loads(out.read_text())['connections_attempted']==1

@pytest.mark.asyncio
async def test_error_first_frame_does_not_retry_or_forget_unknown_id(tmp_path):
    c=Connector()
    async def error():return json.dumps({'error':{'code':'RateLimit'}})
    c.ws.recv=error
    r=await pilot.run_pilot(tmp_path/'report.json',connector=c)
    assert len(c.calls)==1 and c.ws.sent==[tick_subscription_request()]
    assert r['stop_reason']=='api_error_or_shape' and r['ticks']==0

def test_recorded_real_pilot_is_finite_and_not_contract_evidence():
    record=json.loads((Path(__file__).parent/'fixtures/public_market/r100_stream_pilot_20261107.json').read_text())
    assert record['connections_attempted']==record['subscription_requests']==record['forget_attempts']==1
    assert record['pings']==19 and record['ticks']==301 and record['frames']==320
    assert record['forget_ack'] and record['stop_reason']=='pilot_duration_complete' and not record['active']
    assert 600 <= record['elapsed_seconds'] < 603
    assert record['received_bytes']==88227
    candles=record['closed_candles']
    assert len(candles)==9
    for previous,current in zip(candles,candles[1:]):assert current['epoch']-previous['epoch']==60
    for c in candles:
        assert c['symbol']=='R_100' and c['source']=='current_public_tick_aggregate'
        assert not c['broker_settlement_verified']
        assert c['low'] <= min(c['open'],c['close']) <= max(c['open'],c['close']) <= c['high']
    assert record['open_candle_not_flushed'] and not record['broker_settlement_verified']


@pytest.mark.asyncio
@pytest.mark.parametrize('guard',['rss_limit','disk_free_guard'])
async def test_resource_guards_stop_before_read_without_retry(tmp_path,monkeypatch,guard):
    if guard=='rss_limit':
        monkeypatch.setattr(pilot.resource,'getrusage',lambda _:SimpleNamespace(ru_maxrss=300*1024))
    else:
        monkeypatch.setattr(pilot.shutil,'disk_usage',lambda _:SimpleNamespace(free=128*1024*1024))
    c=Connector()
    r=await pilot.run_pilot(tmp_path/'guard.json',connector=c)
    assert len(c.calls)==1 and c.closed
    assert r['stop_reason']==guard and r['frames']==r['ticks']==0
    assert c.ws.sent==[tick_subscription_request()]
    assert not r['active'] and r['forget_attempts']==0
