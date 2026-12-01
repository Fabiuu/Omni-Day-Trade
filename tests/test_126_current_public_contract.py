from datetime import datetime, timezone
import copy
import pytest
from engine.data.current_public_contract import CurrentPublicConfig,candle_request,parse_candles
NOW=datetime(2026,11,7,19,40,30,tzinfo=timezone.utc)
EPOCH=int(NOW.timestamp())-30

def reply():
    return dict(msg_type='candles',req_id=1,echo_req=candle_request(CurrentPublicConfig()),candles=[dict(epoch=EPOCH-60,open=100.,high=102.,low=99.,close=101.),dict(epoch=EPOCH,open=101.,high=102.,low=100.,close=101.5)])
def parse(r):return parse_candles(r,config=CurrentPublicConfig(),req_id=1,received_at=NOW)

def test_minimal_request_has_no_rejected_flags_or_side_effect_keys():
    r=candle_request(CurrentPublicConfig())
    assert r==dict(ticks_history='R_100',count=3,end='latest',style='candles',granularity=60,req_id=1)
    assert not set(r)&{'subscribe','adjust_start_time','authorize','buy','token','app_id'}

def test_closed_and_open_are_distinct_no_settlement_claim():
    b=parse(reply());assert len(b.closed)==1 and b.excluded_open_count==1
    assert b.closed[0].epoch==EPOCH-60 and b.closed[0].symbol=='R_100'
    assert b.symbol_identity=='request_and_echo' and not b.broker_settlement_verified

def test_optional_echo_checked_when_present():
    r=reply();r['echo_req']=candle_request(CurrentPublicConfig())
    assert parse(r).symbol_identity=='request_and_echo'
    r['echo_req']['ticks_history']='1HZ100V'
    with pytest.raises(ValueError):parse(r)

@pytest.mark.parametrize('change',[
 {'req_id':True},{'req_id':2},{'msg_type':'tick'},{'error':{'code':'InputValidationFailed'}},
 {'subscription':{}},{'echo_req':{'ticks_history':'R_100','granularity':300}},
 {'candles':[]},{'candles':None}])
def test_response_identity_and_size(change):
    r=reply();r.update(change)
    with pytest.raises(ValueError):parse(r)

@pytest.mark.parametrize('field,value',[
 ('epoch',True),('epoch',EPOCH+60),('epoch',EPOCH-1),('epoch',-60),
 ('open',float('nan')),('high',float('inf')),('low',999),('close',True),('close','100'),('high',10**1000)])
def test_bad_row_never_partially_accepted(field,value):
    r=reply();r['candles'][1][field]=value
    with pytest.raises(ValueError):parse(r)

def test_duplicate_and_excess_rows():
    r=reply();r['candles'][1]=copy.deepcopy(r['candles'][0])
    with pytest.raises(ValueError):parse(r)
    r=reply();r['candles']*=2
    with pytest.raises(ValueError):parse(r)

@pytest.mark.parametrize('kwargs',[{'symbol':'EURUSD'},{'endpoint':'wss://ws.derivws.com/websockets/v3'},{'count':4},{'count':True},{'granularity_s':300}])
def test_initial_scope(kwargs):
    with pytest.raises(ValueError):CurrentPublicConfig(**kwargs)

def test_recorded_public_response_has_two_closed_and_one_open():
    import json
    from pathlib import Path
    record=json.loads((Path(__file__).parent/'fixtures/public_market/r100_current_public_20261107.json').read_text())
    batch=parse_candles(record['response'],config=CurrentPublicConfig(),req_id=1,
                       received_at=datetime.fromisoformat(record['received_at']))
    assert len(batch.closed)==2 and batch.excluded_open_count==1
    assert batch.symbol_identity=='request_and_echo'
    assert not batch.broker_settlement_verified
    assert batch.closed[-1].close==542.88

@pytest.mark.parametrize('key,value',[('count',True),('count',2),('end',123),('style','ticks'),('req_id',2),('granularity',True)])
def test_full_echo_must_match(key,value):
    r=reply();r['echo_req'][key]=value
    with pytest.raises(ValueError):parse(r)

def test_missing_echo_rejected_instead_of_attributing_symbol():
    r=reply();del r['echo_req']
    with pytest.raises(ValueError):parse(r)
