import json
from datetime import datetime,timezone
import pytest
from test_forex_run_cycle_gate import enabled

class Clock:
    utc=1000000
    mono=100.
    def advance(self,n):self.utc+=n*1000;self.mono+=n
    def now(self):return datetime.fromtimestamp(self.utc/1000,timezone.utc)

def fixture():
    o,c,f=enabled();k=Clock();o.clock=k.now;o.forex_monotonic=lambda:k.mono
    o.forex_cycle_input['timing']=dict(next_entry_ms=k.utc+900000,candle_asof_ms=k.utc)
    return o,c,f,k

def holds(o):return [json.loads(x[0]) for x in o.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]

@pytest.mark.asyncio
async def test_two_layers_real_wrappers_fresh_final_zero_buy():
    o,c,f,k=fixture();await o.run_cycle();assert len(c.calls)==6 and holds(o)[-1]['phase']=='prep'
    k.advance(179);o.forex_cycle_input['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==6
    k.advance(1);await o.run_cycle();assert len(c.calls)==12
    k.advance(660);o.forex_cycle_input['timing']['candle_asof_ms']=k.utc
    c.response=json.dumps(dict(direction='PUT',confidence=.5,rationale='fresh final fixture'))
    await o.run_cycle();assert len(c.calls)==18
    h=holds(o)[-1];assert h['phase']=='final' and len(h['missing'])==5
    votes=json.loads(o.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_decision' ORDER BY rowid DESC LIMIT 1").fetchone()[0])['votes']
    assert all(v['action']=='PUT' for v in votes if v['status']=='available')
    await o.run_cycle();assert len(c.calls)==18
    assert f.buy.call_count==0 and o.executor.execute.await_count==0
    assert len(o._forex_phase_state)==1

@pytest.mark.asyncio
@pytest.mark.parametrize('age',[60001,-1])
async def test_stale_or_future_candle_no_calls(age):
    o,c,f,k=fixture();o.forex_cycle_input['timing']['candle_asof_ms']=k.utc-age
    await o.run_cycle();assert len(c.calls)==0 and holds(o)[-1]['reason']=='candle_stale'
    assert f.buy.call_count==0

@pytest.mark.asyncio
async def test_exact_candle_boundary_and_monotonic_regression():
    o,c,f,k=fixture();o.forex_cycle_input['timing']['candle_asof_ms']=k.utc-60000
    await o.run_cycle();assert len(c.calls)==6
    k.mono-=1
    with pytest.raises(ValueError,match='clock_regressed'):await o.run_cycle()
    assert len(c.calls)==6

@pytest.mark.asyncio
async def test_latency_warning_after_actual_collect_and_no_retry():
    o,c,f,k=fixture();o.forex_cycle_input['timing']['next_entry_ms']=k.utc+60000
    actual=o.collect_forex_votes
    async def delayed(*a,**kw):
        result=await actual(*a,**kw);k.advance(61);return result
    o.collect_forex_votes=delayed
    await o.run_cycle();assert len(c.calls)==6
    assert holds(o)[-1]['reason']=='final_latency_exceeded'
    warning=json.loads(o.conn.execute("SELECT payload FROM journal WHERE kind='forex_final_latency_warning'").fetchone()[0])
    assert warning['latency_s']==61
    await o.run_cycle();assert len(c.calls)==6 and f.buy.call_count==0

@pytest.mark.asyncio
@pytest.mark.parametrize('bad',[None,{},dict(next_entry_ms=True,candle_asof_ms=1000000)])
async def test_bad_metadata_before_calls(bad):
    o,c,f,k=fixture();o.forex_cycle_input['timing']=bad
    with pytest.raises(ValueError):await o.run_cycle()
    assert not c.calls and f.buy.call_count==0

@pytest.mark.asyncio
async def test_pair_states_bounded_and_new_horizon_replaces():
    o,c,f,k=fixture();o.symbols=['frxEURUSD','frxGBPUSD','frxUSDJPY'];o.allowed_symbols=frozenset(o.symbols)
    for pair in o.symbols:
        o.forex_cycle_input['candidate'].signal.symbol=pair
        o.forex_cycle_input['trusted_scope']['symbol']=pair
        o.forex_cycle_input['eligible_symbols']=frozenset([pair])
        await o.run_cycle()
    assert len(c.calls)==18 and len(o._forex_phase_state)==3
    o.forex_cycle_input['timing']['next_entry_ms']+=900000
    await o.run_cycle();assert len(c.calls)==24 and len(o._forex_phase_state)==3
    assert f.buy.call_count==0

@pytest.mark.asyncio
async def test_after_analysis_stale_and_elapsed_before_calls():
    o,c,f,k=fixture();actual=o.collect_forex_votes
    async def delayed(*a,**kw):
        result=await actual(*a,**kw);k.advance(61);return result
    o.collect_forex_votes=delayed
    await o.run_cycle();assert holds(o)[-1]['reason']=='candle_stale_after_analysis'
    k.advance(900);await o.run_cycle()
    assert holds(o)[-1]['reason']=='entry_elapsed' and len(c.calls)==6

@pytest.mark.asyncio
@pytest.mark.parametrize('value',[True,float('inf'),float('nan')])
async def test_bad_monotonic_no_calls(value):
    o,c,f,k=fixture();o.forex_monotonic=lambda:value
    with pytest.raises(ValueError,match='invalid_forex_clock'):await o.run_cycle()
    assert not c.calls

@pytest.mark.asyncio
async def test_stale_prep_invalidates_throttle_without_losing_clock_or_entry_guard():
    o,c,f,k=fixture();await o.run_cycle();assert len(c.calls)==6
    old=o._forex_phase_state['frxEURUSD']
    k.advance(10);o.forex_cycle_input['timing']['candle_asof_ms']=k.utc-60001
    await o.run_cycle()
    h=holds(o)[-1]
    assert h['reason']=='candle_stale' and h['phase']=='prep' and h['candle_age_ms']==60001
    assert len(c.calls)==6 and o._forex_phase_state['frxEURUSD']==(*old[:3],True)
    k.mono=old[1]-1
    with pytest.raises(ValueError,match='clock_regressed'):await o.run_cycle()
    k.mono=old[1]+10
    entry=o.forex_cycle_input['timing']['next_entry_ms']
    o.forex_cycle_input['timing']['next_entry_ms']=entry-1
    with pytest.raises(ValueError,match='entry_regressed'):await o.run_cycle()
    o.forex_cycle_input['timing']['next_entry_ms']=entry
    o.forex_cycle_input['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==12
    assert not o._forex_phase_state['frxEURUSD'][3] and f.buy.call_count==0
    assert o.executor.execute.await_count==0

@pytest.mark.asyncio
async def test_stale_after_analysis_prep_can_be_rebuilt_immediately():
    o,c,f,k=fixture();actual=o.collect_forex_votes
    async def slow(*a,**kw):
        result=await actual(*a,**kw);k.advance(61);return result
    o.collect_forex_votes=slow
    await o.run_cycle();assert len(c.calls)==6
    assert holds(o)[-1]['reason']=='candle_stale_after_analysis'
    assert o._forex_phase_state['frxEURUSD'][3] is True
    o.collect_forex_votes=actual;o.forex_cycle_input['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==12 and f.buy.call_count==0

@pytest.mark.asyncio
async def test_prep_invalidation_pair_isolation_and_final_latch():
    o,c,f,k=fixture();await o.run_cycle()
    saved=o._forex_phase_state['frxEURUSD']
    o.symbols=['frxEURUSD','frxGBPUSD'];o.allowed_symbols=frozenset(o.symbols)
    p=o.forex_cycle_input;p['candidate'].signal.symbol='frxGBPUSD'
    p['trusted_scope']['symbol']='frxGBPUSD';p['eligible_symbols']=frozenset(['frxGBPUSD'])
    await o.run_cycle();assert len(c.calls)==12
    k.advance(10);p['timing']['candle_asof_ms']=k.utc-60001
    await o.run_cycle();assert o._forex_phase_state['frxEURUSD']==saved
    assert o._forex_phase_state['frxGBPUSD'][3]
    p['candidate'].signal.symbol='frxEURUSD';p['trusted_scope']['symbol']='frxEURUSD'
    p['eligible_symbols']=frozenset(['frxEURUSD']);p['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==12
    k.advance(830);p['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==18
    final=o._forex_phase_state['frxEURUSD'];assert final[2] is True
    p['timing']['candle_asof_ms']=k.utc-60001
    await o.run_cycle();assert o._forex_phase_state['frxEURUSD']==final
    p['timing']['candle_asof_ms']=k.utc
    await o.run_cycle();assert len(c.calls)==18 and f.buy.call_count==0
    assert o.executor.execute.await_count==0
