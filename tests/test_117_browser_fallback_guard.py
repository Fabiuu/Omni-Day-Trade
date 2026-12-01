from datetime import datetime, timezone, timedelta
import pytest
from engine.relay.browser_fallback_guard import BrowserFallbackGuard, BrowserFallbackPolicy
NOW=datetime(2026,11,7,19,0,30,tzinfo=timezone.utc)
def snap(**changes):
    s=dict(layout_version='fixture-v1',account_mode='demo',symbol='R_100',granularity_s=60,
           epoch=int(NOW.timestamp())-30,open=100.,high=101.,low=99.,close=100.5,
           source_time=NOW-timedelta(seconds=1),received_at=NOW)
    s.update(changes);return s

def guard(enabled=True):return BrowserFallbackGuard(BrowserFallbackPolicy('fixture-v1',3,2,enabled))

def test_disabled_and_not_browser_driver():
    g=guard(False);assert not g.accept(snap(),now=NOW);assert g.current(now=NOW) is None
    assert not hasattr(g,'buy') and not hasattr(g,'login') and not hasattr(g,'restart')

def test_live_is_not_closed_and_later_stale():
    g=guard();assert g.accept(snap(),now=NOW)
    r=g.current(now=NOW);assert r['read_only'] and not r['orders_enabled'] and not r['closed']
    assert g.current(now=NOW+timedelta(seconds=3)) is None
    assert g.reason=='stale_data'
    assert not g.accept(snap(),now=NOW)  # latched, no silent recovery

@pytest.mark.parametrize('changes',[
 {'layout_version':'changed'}, {'account_mode':'real'}, {'account_mode':'unknown'},
 {'symbol':'1HZ100V'}, {'symbol':'EURUSD'}, {'granularity_s':300}, {'granularity_s':True},
 {'epoch':True}, {'epoch':-60}, {'epoch':123}, {'source_time':NOW+timedelta(seconds=1)},
 {'received_at':NOW+timedelta(seconds=1)}, {'source_time':NOW-timedelta(seconds=4)},
 {'received_at':NOW-timedelta(seconds=4)}, {'source_time':NOW.replace(tzinfo=None)},
 {'close':float('nan')}, {'open':float('inf')}, {'low':200}, {'close':True},
 {'high':10**1000}, {'token':'must-not-retain'}])
def test_invalid_data_fails_closed_and_discards_prior(changes):
    g=guard();assert g.accept(snap(),now=NOW)
    assert not g.accept(snap(**changes),now=NOW)
    assert g.current(now=NOW) is None and g.state=='blocked'

def test_layout_missing_field():
    g=guard();s=snap();s.pop('high');assert not g.accept(s,now=NOW)
    assert g.reason=='layout_contract_mismatch'

def test_challenge_stop_and_clock_rollback():
    g=guard();g.challenge();assert not g.accept(snap(),now=NOW)
    g=guard();assert g.accept(snap(),now=NOW);g.stop();assert g.current(now=NOW) is None
    g=guard();assert g.accept(snap(),now=NOW)
    assert g.current(now=NOW-timedelta(seconds=1)) is None
    assert g.reason=='clock_rollback'

@pytest.mark.parametrize('age',[0,-1,float('inf'),float('nan'),True,'1'])
def test_policy_must_be_explicit(age):
    with pytest.raises(ValueError):BrowserFallbackPolicy('layout',age,1)

def test_source_and_candle_identity_and_order():
    g=guard();assert not g.accept(snap(epoch=int(NOW.timestamp())-90),now=NOW)
    assert g.reason=='source_candle_identity_mismatch'
    g=guard();assert g.accept(snap(),now=NOW)
    assert not g.accept(snap(source_time=NOW-timedelta(seconds=2)),now=NOW)
    assert g.reason=='out_of_order_source'


def test_invalid_clock_revokes_previously_accepted_sample():
    g=guard();assert g.accept(snap(),now=NOW)
    assert g.current(now=NOW.replace(tzinfo=None)) is None
    assert g.reason=='invalid_local_clock'
    assert g.current(now=NOW) is None


def test_freshness_exact_boundary_and_one_microsecond_after():
    g=guard();assert g.accept(snap(),now=NOW)
    assert g.current(now=NOW+timedelta(seconds=2)) is not None
    assert g.current(now=NOW+timedelta(seconds=2,microseconds=1)) is None
