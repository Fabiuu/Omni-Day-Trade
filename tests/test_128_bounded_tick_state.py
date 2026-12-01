import json
import pytest
from engine.data.current_public_stream import BoundedTickState,StreamStopped,tick_subscription_request
BASE=1794080400

def raw(epoch=BASE,quote=542.0,**changes):
    r=dict(msg_type='tick',req_id=2,echo_req=tick_subscription_request(),subscription={'id':'stream-1'},tick={'epoch':epoch,'quote':quote,'symbol':'R_100'})
    r.update(changes);return json.dumps(r)
def feed(s,epoch=BASE,quote=542.0):return s.ingest(raw(epoch,quote),received_epoch=epoch+0.5,monotonic_now=epoch-BASE)

def test_request_one_symbol_only():assert tick_subscription_request()=={'ticks':'R_100','subscribe':1,'req_id':2}

def test_partial_first_minute_excluded_and_closed_candles_only():
    s=BoundedTickState()
    for i in range(0,122,2):feed(s,BASE+i,500+i)
    assert len(s.closed)==1 and s.closed[0].epoch==BASE+60
    c=s.closed[0];assert (c.open,c.high,c.low,c.close)==(560,618,560,618)
    assert c.source=='current_public_tick_aggregate' and not c.broker_settlement_verified
    assert len(s.ticks)==61

@pytest.mark.parametrize('change',[
 {'req_id':True},{'req_id':1},{'msg_type':'candles'},{'error':{'code':'RateLimit'}},
 {'echo_req':{'ticks':'R_100','subscribe':True,'req_id':2}},
 {'subscription':{}},{'subscription':{'id':'x'*257}},
 {'tick':{'symbol':'EURUSD','epoch':BASE,'quote':1.0}},
 {'tick':{'symbol':'R_100','epoch':True,'quote':1.0}},
 {'tick':{'symbol':'R_100','epoch':BASE,'quote':float('nan')}},
 {'tick':{'symbol':'R_100','epoch':BASE,'quote':True}},
 {'tick':{'symbol':'R_100','epoch':BASE}},
])
def test_bad_response_latches(change):
    s=BoundedTickState()
    with pytest.raises(StreamStopped):s.ingest(raw(**change),received_epoch=BASE,monotonic_now=0)
    with pytest.raises(StreamStopped):feed(s)
    assert not s.closed and not s.ticks

@pytest.mark.parametrize('age',[-3,11])
def test_stale_future(age):
    with pytest.raises(StreamStopped):BoundedTickState().ingest(raw(),received_epoch=BASE+age,monotonic_now=0)

def test_missing_gap_order_and_identity():
    for second in (BASE,BASE-1,BASE+12):
        s=BoundedTickState();feed(s)
        with pytest.raises(StreamStopped):s.ingest(raw(second),received_epoch=second,monotonic_now=1)
    s=BoundedTickState();feed(s)
    with pytest.raises(StreamStopped):s.ingest(raw(BASE+2,subscription={'id':'stream-2'}),received_epoch=BASE+2,monotonic_now=2)

def test_idle_and_clock_limits():
    s=BoundedTickState();feed(s)
    with pytest.raises(StreamStopped):s.check_idle(monotonic_now=10)
    s=BoundedTickState();feed(s)
    with pytest.raises(StreamStopped):s.check_idle(monotonic_now=-1)

def test_size_and_count_caps():
    s=BoundedTickState()
    with pytest.raises(StreamStopped):s.ingest('x'*65537,received_epoch=BASE,monotonic_now=0)
    s=BoundedTickState();s.MAX_BYTES=1
    with pytest.raises(StreamStopped):feed(s)
    s=BoundedTickState();s.MAX_FRAMES=1;feed(s)
    with pytest.raises(StreamStopped):feed(s,BASE+2)

def test_duration_stop_no_open_candle_flushed():
    s=BoundedTickState()
    for i in range(0,600,2):feed(s,BASE+i)
    with pytest.raises(StreamStopped):feed(s,BASE+600)
    assert s.stopped_reason=='pilot_duration_limit'
    assert all(c.epoch+60 <= BASE+598 for c in s.closed)

def test_ring_bound_with_fast_synthetic_clock_is_still_bounded():
    s=BoundedTickState()
    for i in range(599):feed(s,BASE+i)
    assert len(s.ticks)==512 and len(s.closed)<=600
