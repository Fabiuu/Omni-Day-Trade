from copy import deepcopy
from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext, ROUND_DOWN
import pytest
from engine.agents import directional_selection as d
from engine.agents.directional_contract import AGENT_IDS

S=dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol='frxEURUSD',duration_s=900,decision_id='d1',signal_id='s1',horizon_id='h1',evidence_asof_ms=1000,weight_version='w1',config_version='c1',memory_version='m1')
W=tuple((a,'1') for a in AGENT_IDS)

def record(action='BUY',confidence=1):
    return dict(scope=dict(S),status='available',action=action,confidence=confidence,reason_code=action.lower())

def run(records=None,weights=W,**kw):
    if records is None:records={a:record() for a in AGENT_IDS[:9]}
    args=dict(trusted_scope=dict(S),eligible_symbols=frozenset(['frxEURUSD']),received_mono={a:100 for a in records},now_mono=100,policy_weights=weights,weight_version='w1',config_version='c1',memory_version='m1');args.update(kw)
    return d.select(records,**args)

def test_inert_and_original_builder_interop():
    r=run();assert r.result=='BUY' and r.quorum_count==9
    assert len(r.effective_policy)==9 and r.removed_extras==AGENT_IDS[9:]
    assert not r.execution_allowed and not r.purchase_gate and not r.calibrated
    with pytest.raises(FrozenInstanceError):r.result='SELL'

def test_zero_confidence_quorum_and_extra_fallback():
    records={a:record(confidence=1 if i<5 else 0) for i,a in enumerate(AGENT_IDS)}
    assert run(records).result=='NO_TRADE_QUORUM'
    records={a:record() for a in AGENT_IDS};assert len(run(records).effective_policy)==11
    records[AGENT_IDS[9]]=record(confidence=0)
    r=run(records);assert len(r.effective_policy)==9 and r.removed_extras==AGENT_IDS[9:]
    assert (AGENT_IDS[9],d.EXTRA_ZERO_CONFIDENCE) in r.fallback_reasons

@pytest.mark.parametrize('status',['timeout','quota_exceeded','model_unavailable','invalid_response','analyzing'])
def test_typed_extra_absence(status):
    records={a:record() for a in AGENT_IDS}
    records[AGENT_IDS[10]]=dict(scope=dict(S),status='unavailable',action=None,confidence=None,reason_code=status)
    assert len(run(records).effective_policy)==9

def test_stale_extra_and_original_quorum():
    records={a:record() for a in AGENT_IDS};receipts={a:100 for a in records};receipts[AGENT_IDS[9]]=69
    assert len(run(records,received_mono=receipts).effective_policy)==9
    for a in AGENT_IDS[:6]:receipts[a]=69
    assert run(records,received_mono=receipts).result=='NO_TRADE_QUORUM'
    receipts={a:70 for a in records};assert run(records,received_mono=receipts).result=='BUY'

@pytest.mark.parametrize('value',[True,False,float('nan'),float('inf'),-1,2,1e-7,.30000000000000004,10**5000],ids=['true','false','nan','inf','negative','above','precision','artifact','giant'])
def test_invalid_confidence(value):
    records={a:record() for a in AGENT_IDS[:9]};records[AGENT_IDS[0]]=record(confidence=value)
    with pytest.raises(d.SelectionError):run(records)

class I(int):pass

def test_subclass_and_stale_bad_confidence_not_hidden():
    records={a:record() for a in AGENT_IDS};records[AGENT_IDS[9]]=record(confidence=I(1))
    with pytest.raises(d.SelectionError):run(records)
    records[AGENT_IDS[9]]=record(confidence=1e-7)
    with pytest.raises(d.SelectionError):run(records,received_mono={a:0 for a in records})

@pytest.mark.parametrize('value',['NaN','Infinity','1e-2','0.01','1.1','0.1234567890123',1,True,Decimal('1')])
def test_bad_weights(value):
    with pytest.raises(d.SelectionError):run(weights=((AGENT_IDS[0],value),)+W[1:])

@pytest.mark.parametrize('key,value',[('decision_id','other'),('weight_version','other'),('symbol','frxUSDJPY'),('duration_s',120),('environment','real')])
def test_extra_scope_mismatch_rejects_whole(key,value):
    records={a:record() for a in AGENT_IDS};records[AGENT_IDS[9]]['scope'][key]=value
    with pytest.raises(d.SelectionError):run(records)

def test_policy_version_and_legacy_false():
    with pytest.raises(d.SelectionError):run(weight_version='other')
    with pytest.raises(d.SelectionError):run({AGENT_IDS[0]:dict(approve=False)})
    with pytest.raises(d.SelectionError):run({AGENT_IDS[0]:record(action='WAIT',confidence=False)})
    with pytest.raises(d.SelectionError):run(tuple())

def test_exact_margin_and_weighted_denominator():
    weights=tuple((a,'0.5') for a in AGENT_IDS)
    # BUY1.5 SELL1.05, margin.45 against denominator4.5 => accepted exact.
    records={a:record('BUY' if i<3 else 'SELL',1 if i<3 else .7) for i,a in enumerate(AGENT_IDS[:6])}
    r=run(records,weights);assert r.result=='BUY' and Decimal(r.margin)==Decimal('.45')
    records[AGENT_IDS[5]]=record('SELL',.700001)
    assert run(records,weights).result=='NO_TRADE_MARGIN'
    assert Decimal(r.configured_weight_sum)==Decimal('4.5')

def test_ties_wait_and_priority():
    records={a:record('BUY' if i<3 else 'SELL') for i,a in enumerate(AGENT_IDS[:6])}
    assert run(records).result=='NO_TRADE_TIE'
    records.pop(AGENT_IDS[5]);assert run(records).result=='NO_TRADE_QUORUM'
    records={a:record('BUY' if i<4 else 'SELL' if i<6 else 'WAIT') for i,a in enumerate(AGENT_IDS[:8])}
    assert run(records).result=='BUY' # runner tie not TOP tie
    records={a:record('WAIT' if i<4 else 'BUY') for i,a in enumerate(AGENT_IDS[:7])}
    assert run(records).result=='CONSENSUS_WAIT'
    records[AGENT_IDS[3]]=record('WAIT',.1)
    assert run(records).result=='NO_TRADE_MARGIN'
    records={a:record(('BUY','SELL','WAIT')[i%3]) for i,a in enumerate(AGENT_IDS[:9])}
    assert run(records).result=='NO_TRADE_TIE'

def test_exact_18_place_product_and_no_context_leak():
    weights=tuple((a,'0.500000000001') for a in AGENT_IDS)
    records={a:record(confidence=.000001) for a in AGENT_IDS[:9]}
    with localcontext() as ctx:
        ctx.prec=5;ctx.rounding=ROUND_DOWN
        r=run(records,weights)
        assert dict(r.scores)['BUY']=='0.000004500000000009'
        assert ctx.prec==5 and ctx.rounding==ROUND_DOWN

def test_input_isolation_unknown_ids_and_weights_order():
    records={a:record() for a in AGENT_IDS[:9]};old=deepcopy(records);r=run(records)
    records[AGENT_IDS[0]]['scope']['decision_id']='changed'
    assert dict(r.scope)['decision_id']=='d1' and old!=records
    with pytest.raises(d.SelectionError):run({'unknown':record()})
    with pytest.raises(d.SelectionError):run(weights=W[::-1])
    with pytest.raises(d.SelectionError):run(weights=W+W[:1])
