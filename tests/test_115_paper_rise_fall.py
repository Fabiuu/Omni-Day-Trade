from dataclasses import replace
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest
from engine.backtest.paper_rise_fall import PaperConfig, MarketSpot, PaperEntry, settle_paper

NOW=datetime(2026,11,7,19,0,tzinfo=timezone.utc)
def entry(direction='rise',equals=False):
    return PaperEntry(PaperConfig(),direction,NOW-timedelta(microseconds=1),MarketSpot('R_100',NOW,100.,'tick:entry'),'agent:prior',equals)

@pytest.mark.parametrize('direction,price,equals,won',[
 ('rise',101,False,True),('rise',99,False,False),('fall',99,False,True),
 ('fall',101,False,False),('rise',100,False,False),('fall',100,False,False),
 ('rise',100,True,True),('fall',100,True,True)])
def test_direction_only_no_invented_money(direction,price,equals,won):
    e=entry(direction,equals);r=settle_paper(e,MarketSpot('R_100',e.expiry_at,price,'tick:exit'))
    assert r['won'] is won and r['status']=='evaluated_paper'
    assert r['environment']=='paper' and r['duration_s']==60
    assert r['payout'] is None and r['profit'] is None
    assert not r['calibrated'] and not r['broker_settlement_verified']
    assert not r['stake_minimum_verified'] and not r['contract_availability_verified']

@pytest.mark.parametrize('offset',[-1,1,60])
def test_no_candle_close_or_nearest_tick_substitution(offset):
    e=entry();r=settle_paper(e,MarketSpot('R_100',e.expiry_at+timedelta(seconds=offset),101,'tick:late'))
    assert r['status']=='unavailable' and r['won'] is None
    assert r['reason']=='exit_timestamp_mismatch'

def test_missing_exit_and_defaults():
    e=entry();assert e.config.nominal_stake_usd==Decimal('1.00')
    assert e.expiry_at==NOW+timedelta(seconds=60)
    assert settle_paper(e,None)['won'] is None

@pytest.mark.parametrize('price',[True,False,0,-1,float('nan'),float('inf'),'1',10**1000])
def test_invalid_spot(price):
    with pytest.raises(ValueError):MarketSpot('R_100',NOW,price,'source')

@pytest.mark.parametrize('field,value',[('symbol','EURUSD'),('symbol','1HZ100V'),('source_ref',''),('at',NOW.replace(tzinfo=None))])
def test_identity_and_time(field,value):
    with pytest.raises(ValueError):replace(entry().entry,**{field:value})

@pytest.mark.parametrize('field,value',[('direction','CALL'),('decision_ref',''),('decision_at',NOW+timedelta(seconds=1)),('decision_at',NOW),('allow_equals',1)])
def test_prior_decision_and_semantic_direction(field,value):
    with pytest.raises(ValueError):replace(entry(),**{field:value})

@pytest.mark.parametrize('kwargs',[{'duration_s':1},{'duration_s':True},{'symbol':'R_75'},{'nominal_stake_usd':Decimal('NaN')},{'nominal_stake_usd':0}])
def test_initial_scope(kwargs):
    with pytest.raises(ValueError):PaperConfig(**kwargs)


def test_subsecond_mismatch_not_rounded_into_contract_evidence():
    e=entry();spot=MarketSpot('R_100',e.expiry_at+timedelta(microseconds=1),101,'tick:later')
    assert settle_paper(e,spot)['status']=='unavailable'
