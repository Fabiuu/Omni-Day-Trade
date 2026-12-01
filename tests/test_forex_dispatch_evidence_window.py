import json
import pytest
from engine.application.forex_decision_evidence import bind_decision_evidence,bind_dispatch_evidence,SourceStamp,VOTERS
from test_forex_decision_evidence import fixture,NOW


@pytest.mark.parametrize('delta',[0,1,1000,59999])
def test_dispatch_gate_is_not_pre_entry_gate(delta):
    args=fixture();con=args['conn'];args['entry_ms']=NOW-delta
    bound=bind_dispatch_evidence(**args)
    assert bound.checked_ms==NOW and bound.entry_ms==NOW-delta
    assert not bound.execution_allowed and not bound.purchase_allowed
    assert json.loads(bound.canonical_json)['phase']=='dispatch'
    with pytest.raises(ValueError,match='final_timing_invalid'):bind_decision_evidence(**args)
    con.close()


@pytest.mark.parametrize('delta',[-1,-30000,60000,60001])
def test_no_early_or_late_dispatch(delta):
    args=fixture();con=args['conn'];args['entry_ms']=NOW-delta
    with pytest.raises(ValueError,match='final_timing_invalid'):bind_dispatch_evidence(**args)
    con.close()


@pytest.mark.parametrize('mode',['expired','stale_mono','news','market','decision','candle','bool','string'])
def test_dispatch_revalidates_current_evidence_not_frozen_preparation(mode):
    args=fixture();con=args['conn'];prepared=bind_decision_evidence(**args)
    args['entry_ms']=NOW
    if mode=='expired':args['source_stamps']=tuple(SourceStamp(a,'fixture',NOW-2000,NOW-1) for a in VOTERS)
    elif mode=='stale_mono':args['now_mono']=131
    elif mode=='news':args['role_inputs']['events'][0]['epoch']=NOW/1000
    elif mode=='market':args['role_inputs']['broker_market_open']=None
    elif mode=='decision':con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    elif mode=='candle':args['candle_asof_ms']=NOW-60001
    elif mode=='bool':args['now_ms']=True
    else:args['entry_ms']='invalid'
    assert not prepared.purchase_allowed
    with pytest.raises(ValueError):bind_dispatch_evidence(**args)
    con.close()
