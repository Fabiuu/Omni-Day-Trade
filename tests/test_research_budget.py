"""Offline single-ledger policy regressions. No provider or runtime activation."""
from concurrent.futures import ThreadPoolExecutor
import math
import pytest
from engine.agents.research_budget import ResearchBudget, Role, ReservationError

class Clock:
    def __init__(self, now=1_700_000_000.25): self.now=now
    def __call__(self): return self.now
    def advance(self, seconds=61): self.now += seconds

@pytest.fixture
def pair():
    c=Clock(); return ResearchBudget(clock=c), c

def spend(b,c,role,n):
    for i in range(n):
        c.advance(2)
        assert b.reserve(role,str(i)).allowed

@pytest.mark.parametrize('bad',[True,False,0,-1,40.0,'40',None,float('nan'),float('inf'),41])
def test_bad_rpm_config(bad):
    with pytest.raises(ReservationError): ResearchBudget(rpm_ceiling=bad)

@pytest.mark.parametrize('bad',[True,False,-1,None,'clock',float('nan'),float('inf'),2**54])
def test_bad_initial_clock(bad):
    with pytest.raises(ReservationError): ResearchBudget(clock=lambda: bad)

def test_observer_first_21st_denied_preserves_180(pair):
    b,c=pair
    spend(b,c,Role.OBSERVER,20)
    assert not b.reserve(Role.OBSERVER,'21').allowed
    spend(b,c,Role.BASELINE,180)
    assert b.get_status()['daily_used']==200
    assert b.get_status()['observer_daily_used']==20
    assert not b.reserve(Role.BASELINE,'201').allowed

def test_mixed_baseline_floor_not_total_inference(pair):
    b,c=pair
    spend(b,c,Role.BASELINE,100)
    spend(b,c,Role.OBSERVER,20)
    assert not b.reserve(Role.OBSERVER,'21').allowed
    spend(b,c,Role.BASELINE,80)
    assert b.get_status()['daily_used']==200

def test_baseline_borrows_unused_slack(pair):
    b,c=pair
    spend(b,c,Role.BASELINE,190)
    spend(b,c,Role.OBSERVER,10)
    assert not b.reserve(Role.OBSERVER,'extra').allowed

def test_rpm_protects_two_free_slots(pair):
    b,c=pair
    for i in range(38): assert b.reserve(Role.BASELINE,str(i)).allowed
    assert not b.reserve(Role.OBSERVER,'denied').allowed
    assert b.reserve(Role.BASELINE,'39').allowed
    assert b.reserve(Role.BASELINE,'40').allowed
    assert not b.reserve(Role.BASELINE,'41').allowed
    c.advance(60)
    assert b.reserve(Role.BASELINE,'new-window').allowed

def test_small_ceiling_observer_closed_baseline_works():
    b=ResearchBudget(daily_ceiling=100,clock=Clock())
    assert not b.reserve(Role.OBSERVER,'o').allowed
    assert b.reserve(Role.BASELINE,'b').allowed

def test_day_reset_keeps_rpm_window():
    c=Clock(86400-1); b=ResearchBudget(clock=c)
    for i in range(40): assert b.reserve(Role.BASELINE,str(i)).allowed
    c.advance(1)
    assert not b.reserve(Role.BASELINE,'midnight').allowed
    assert b.get_status()['daily_used']==0
    c.advance(60)
    assert b.reserve(Role.OBSERVER,'new').allowed
    assert b.get_status()['observer_daily_used']==1

@pytest.mark.parametrize('action',['reserve','get_status','check_observer_admission'])
def test_fractional_regression_all_reads_fail(pair,action):
    b,c=pair; c.now-=0.01
    with pytest.raises(ReservationError):
        if action=='reserve': b.reserve(Role.BASELINE,'x')
        elif action=='get_status': b.get_status()
        else: b.check_observer_admission(True,20,14)

@pytest.mark.parametrize('bad',[True,None,'x',float('nan'),float('inf'),-1])
def test_bad_later_clock(pair,bad):
    b,c=pair; c.now=bad
    with pytest.raises(ReservationError): b.reserve(Role.BASELINE,'x')

@pytest.mark.parametrize('role,id',[('baseline','x'),(Role.BASELINE,''),(Role.BASELINE,None),(Role.BASELINE,'x'*129)])
def test_bad_request(pair,role,id):
    b,c=pair
    with pytest.raises(ReservationError): b.reserve(role,id)
    assert b.get_status()['daily_used']==0

def test_parallel_atomic_observer_cap(pair):
    b,c=pair
    with ThreadPoolExecutor(max_workers=16) as ex:
        results=list(ex.map(lambda i:b.reserve(Role.OBSERVER,str(i)).allowed,range(100)))
    assert sum(results)==20
    assert b.get_status()['daily_used']==20
    with ThreadPoolExecutor(max_workers=16) as ex:
        results=list(ex.map(lambda i:b.reserve(Role.BASELINE,str(i)).allowed,range(100)))
    assert sum(results)==20
    assert b.get_status()['daily_used']==40

def test_failed_provider_call_not_refunded(pair):
    b,c=pair
    assert b.reserve(Role.BASELINE,'failed-call').allowed
    assert b.get_status()['daily_used']==1  # no refund API
    assert b.reserve(Role.BASELINE,'failed-call').allowed  # repeated IDs consume again, never dedupe/replay
    assert b.get_status()['daily_used']==2

def test_admission_closed_without_total_deadline(pair):
    b,c=pair
    assert b.check_observer_admission(True,100,14).reason=='total_deadline_unverified'
    assert not b.check_observer_admission(True,100,14,hard_deadline_verified=True).allowed
    assert not b.check_observer_admission(False,100,14,hard_deadline_verified=True,observer_total_bound_s=10).allowed
    assert not b.check_observer_admission(True,10,14,hard_deadline_verified=True,observer_total_bound_s=10).allowed
    assert b.check_observer_admission(True,11,14,hard_deadline_verified=True,observer_total_bound_s=10).allowed
    assert b.get_status()['daily_used']==0  # advisory, not reservation

def test_admission_insufficient_full_batch(pair):
    b,c=pair
    spend(b,c,Role.OBSERVER,7)
    check=b.check_observer_admission(True,100,14,hard_deadline_verified=True,observer_total_bound_s=10)
    assert not check.allowed and check.slack_after_baseline_reserve==13

@pytest.mark.parametrize('done,slack,calls,bound,verified',[(1,100,14,10,True),(True,float('nan'),14,10,True),(True,100,0,10,True),(True,100,15,10,True),(True,100,14.0,10,True),(True,100,14,float('inf'),True),(True,100,14,True,True),(True,100,14,10,1),(True,None,14,10,True)])
def test_invalid_admission(pair,done,slack,calls,bound,verified):
    b,c=pair
    with pytest.raises(ReservationError): b.check_observer_admission(done,slack,calls,hard_deadline_verified=verified,observer_total_bound_s=bound)


def test_day_rollover_resets_observer_counter(pair):
    b,c=pair
    spend(b,c,Role.OBSERVER,20)
    c.advance(86400)
    assert b.get_status()['observer_daily_used']==0
    spend(b,c,Role.OBSERVER,20)
    assert not b.reserve(Role.OBSERVER,'21').allowed


def test_status_does_not_drain_admission_slack(pair):
    b,c=pair
    for i in range(5):
        assert b.get_status()['observer_daily_slack']==20
        assert b.check_observer_admission(True,100,14).allowed is False
    assert b.get_status()['daily_used']==0


@pytest.mark.parametrize('field,value',[('rpm_ceiling',1000),('daily_ceiling',1000),('rpm_ceiling',True),('daily_ceiling',None)])
def test_public_config_cannot_be_reassigned(pair,field,value):
    b,c=pair
    with pytest.raises(AttributeError): setattr(b,field,value)
    assert b.rpm_ceiling==40 and b.daily_ceiling==200
    results=[b.reserve(Role.BASELINE,str(i)).allowed for i in range(201)]
    assert sum(results)==40
    assert b.get_status()['daily_used']==40


def test_ceiling_canary_daily_after_failed_mutation(pair):
    b,c=pair
    for field in ('rpm_ceiling','daily_ceiling'):
        with pytest.raises(AttributeError): setattr(b,field,1000)
    spend(b,c,Role.BASELINE,200)
    assert not b.reserve(Role.BASELINE,'201').allowed
    assert b.get_status()['daily_used']==200
