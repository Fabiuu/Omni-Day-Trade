"""Inert v2, no quorum/selection or trade execution policy."""
import copy
from dataclasses import FrozenInstanceError
import pytest
from engine.agents import directional_contract as d

def scope():
 return dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol='frxEURUSD',duration_s=900,decision_id='d1',signal_id='s1',horizon_id='h1',evidence_asof_ms=1800000000000,weight_version='w1',config_version='c1',memory_version='m1')
def record(action='BUY',status='available',reason=None):
 return dict(scope=scope(),status=status,action=action,confidence=.7 if action else None,reason_code=reason or action.lower())
def build(records=None,receipts=None,**changes):
 if records is None:records={'favor':record()}
 k=dict(trusted_scope=scope(),eligible_symbols=frozenset(('frxEURUSD','frxUSDJPY')),received_mono={n:99 for n in records} if receipts is None else receipts,now_mono=100);k.update(changes)
 return d.build_directional_vote(records,**k)

def test_all11_absence_not_wait():
 m=build();assert len(m.agents)==11 and len({x.id for x in m.agents})==11
 assert m.agents[0].action=='BUY' and m.agents[1].status=='unavailable' and m.agents[1].action is None
 assert m.version=='directional_vote_v2' and not m.execution_allowed and not d.execution_allowed(m)
 assert not hasattr(m.agents[0],'weight')

def test_buy_sell_wait_no_resolution():
 m=build({'favor':record('BUY'),'contra':record('SELL'),'synthesis':record('WAIT')})
 assert {a.action for a in m.agents if a.status=='available'}=={'BUY','SELL','WAIT'}
 assert not d.execution_allowed(m)

@pytest.mark.parametrize('code',sorted(d.ABSENCE))
def test_absence_codes(code):
 m=build({'favor':record(None,'unavailable',code)})
 assert m.agents[0].status=='unavailable' and m.agents[0].action is None

@pytest.mark.parametrize('age,status,action',[(30,'available','BUY'),(30.001,'stale',None)])
def test_fresh_boundary(age,status,action):
 m=build(receipts={'favor':100-age});assert(m.agents[0].status,m.agents[0].action)==(status,action)

@pytest.mark.parametrize('field,val',[('broker','other'),('asset_class','crypto'),('product','cfd'),('contract_family','touch'),('environment','real'),('symbol','frxUSDJPY'),('duration_s',120),('duration_s',True),('decision_id','d2'),('signal_id','s2'),('horizon_id','h2'),('evidence_asof_ms',1800000000001),('weight_version','w2'),('memory_version','m2'),('config_version','c2')])
def test_mismatched_binding(field,val):
 r=record();r['scope'][field]=val
 with pytest.raises(d.DirectionalContractError):build({'favor':r})

@pytest.mark.parametrize('field,val',[('confidence',True),('confidence',float('nan')),('confidence',float('inf')),('confidence',10**1000),('confidence',-1),('action',True),('action','approve'),('status','analyzing'),('reason_code','timeout'),('reason_code','raw thought')])
def test_strict_vote(field,val):
 r=record();r[field]=val
 with pytest.raises(d.DirectionalContractError):build({'favor':r})

@pytest.mark.parametrize('clock',[True,-1,101,float('inf'),float('nan'),10**1000])
def test_receipt_clock(clock):
 with pytest.raises(d.DirectionalContractError):build(receipts={'favor':clock})

def test_utc_never_compared_to_monotonic():
 assert build(now_mono=100).agents[0].status=='available'

def test_caller_scope_and_eligibility():
 s=scope();s['symbol']='frxUSDJPY'
 with pytest.raises(d.DirectionalContractError):build(trusted_scope=s)
 with pytest.raises(d.DirectionalContractError):build(eligible_symbols=frozenset(('frxUSDJPY',)))

def test_freeze_isolation():
 s=scope();r=record();m=build({'favor':r},trusted_scope=s);s['decision_id']='changed';r['scope']['decision_id']='changed'
 assert dict(m.scope)['decision_id']=='d1'
 with pytest.raises(FrozenInstanceError):m.agents[0].action='SELL'
 with pytest.raises(FrozenInstanceError):m.execution_allowed=True

def test_no_legacy_and_unknown_fields():
 for extra in ('approve','weight','rationale','observed_mono'):
  r=record();r[extra]=True
  with pytest.raises(d.DirectionalContractError):build({'favor':r})
 with pytest.raises(d.DirectionalContractError):build({'unknown':record()})
 with pytest.raises(d.DirectionalContractError):build(receipts={})

def test_bounds_cycles_subclasses():
 x={};x['scope']=x
 with pytest.raises(d.DirectionalContractError,match='input_cycle'):build({'favor':x})
 r=record();r['reason_code']='x'*32769
 with pytest.raises(d.DirectionalContractError,match='input_bounds'):build({'favor':r})
 class N(float):pass
 r=record();r['confidence']=N(.5)
 with pytest.raises(d.DirectionalContractError):build({'favor':r})
 class S(str):pass
 r=record();r['scope']['symbol']=S('frxEURUSD')
 with pytest.raises(d.DirectionalContractError):build({'favor':r})

def test_missing_all():
 assert all(x.status=='unavailable' for x in build({}).agents)

def test_validator_fixed_error():
 args=dict(trusted_scope=scope(),eligible_symbols=frozenset(('frxEURUSD',)),received_mono={'favor':99},now_mono=100)
 assert d.validate_directional_vote({'favor':record()},**args) is None
 r=record();r['reason_code']='SECRET'
 assert d.validate_directional_vote({'favor':r},**args)=='invalid_vote'
 assert not d.execution_allowed({'anything':'forged'})
