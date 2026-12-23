from dataclasses import FrozenInstanceError
from decimal import Decimal
import json
import pytest
from engine.application.forex_decision_evidence import bind_decision_evidence,SourceStamp,VOTERS
from test_forex_decision_quote import database
from test_directional_selection import S,record
from engine.data.ff_calendar import FF_CALENDAR_URL
NOW=1795089600000


def fixture():
    con=database()
    scope=dict(S,decision_id='1',signal_id='1',evidence_asof_ms=NOW)
    records={a:dict(record('CALL'),scope=dict(scope)) for a in VOTERS}
    sources=tuple(SourceStamp(a,'fixture:'+a,NOW-1000,NOW+1000) for a in VOTERS)
    roles=dict(events=[dict(title='fixture',currency='USD',impact='High',forecast='2',previous='1',
        sourceURL=FF_CALENDAR_URL,source='forex_factory',epoch=NOW/1000-1801)],
        broker_market_open=True,usd_context=dict(available=True,label='PROXY',**{'return':.01},
            as_of_epoch=NOW/1000,previous_epoch=NOW/1000-60),max_age_s=120)
    return dict(conn=con,decision_id=1,scope=scope,records=records,received_mono={a:100 for a in VOTERS},
        now_mono=100,source_stamps=sources,role_inputs=roles,now_ms=NOW,entry_ms=NOW+30000,candle_asof_ms=NOW,
        stake_usd=Decimal("1"))


def test_nine_votes_two_readings_and_exact_row_immutable_non_authority():
    args=fixture();con=args['conn'];before=con.total_changes
    bound=bind_decision_evidence(**args)
    assert bound.decision_id==bound.signal_id==1 and bound.direction=='CALL'
    assert bound.execution_allowed is bound.purchase_allowed is False
    payload=json.loads(bound.canonical_json)
    assert len(payload['records'])==11  # frente 1: os 11 votam
    assert set(payload['readings']['readings'])=={'entry_timer','analyst_context_score'}
    assert all(r['direction'] is None for r in payload['readings']['readings'].values())
    assert payload['atlas']['adjustment']==pytest.approx(-.05) and payload['atlas']['direction'] is None
    assert con.total_changes==before
    args['records']['favor']['action']='PUT'
    assert json.loads(bound.canonical_json)['records']['favor']['action']=='CALL'
    with pytest.raises(FrozenInstanceError): bound.direction='PUT'
    con.close()


@pytest.mark.parametrize('bad',['decision','signal','symbol','future','rolevote','sources_missing','sources_duplicate','expired','source_future','source_untyped','news','market_unknown','stale_cache','wrong_direction','quorum','receipt_stale','timing_prep','candle_stale','entry_elapsed','booltime'])
def test_binding_refuses_bad_or_stale_evidence_without_writes(bad):
    args=fixture();con=args['conn']
    if bad=='decision':args['scope']['decision_id']='2'
    elif bad=='signal':args['scope']['signal_id']='2'
    elif bad=='symbol':args['scope']['symbol']='frxGBPUSD'
    elif bad=='future':args['scope']['evidence_asof_ms']=NOW+1
    elif bad=='rolevote':args['records']['papel_desconhecido']=dict(record('CALL'),scope=args['scope'])
    elif bad=='sources_missing':args['source_stamps']=args['source_stamps'][:-1]
    elif bad=='sources_duplicate':args['source_stamps']+=args['source_stamps'][:1]
    elif bad=='expired':args['source_stamps']=tuple(SourceStamp(a,'fixture',NOW-2000,NOW-1) for a in VOTERS)
    elif bad=='source_future':args['source_stamps']=tuple(SourceStamp(a,'fixture',NOW+1,NOW+2000) for a in VOTERS)
    elif bad=='source_untyped':args['source_stamps']=tuple({} for a in VOTERS)
    elif bad=='news':args['role_inputs']['events'][0]['epoch']=NOW/1000
    elif bad=='market_unknown':args['role_inputs']['broker_market_open']=None
    # calendario stale: em DEMO vira aviso (bug 27); a recusa provada
    # aqui e a do REAL, onde o bloqueio se mantem.
    elif bad=='stale_cache':
        args['role_inputs']['events'][0]['source']='stale_cache'
        args['scope']['environment']='real'
    elif bad=='wrong_direction':con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    elif bad=='quorum':
        # Bug 32: 4 direcionais < quorum5 recusa o binding.
        args['records']={k:v for k,v in list(args['records'].items())[:4]}
        args['received_mono']={k:100 for k in args['records']}
        args['source_stamps']=tuple(s for s in args['source_stamps'] if s.role in args['records'])
    elif bad=='receipt_stale':args['now_mono']=131
    elif bad=='timing_prep':args['entry_ms']=NOW+60001
    elif bad=='candle_stale':args['candle_asof_ms']=NOW-60001
    elif bad=='entry_elapsed':args['entry_ms']=NOW
    elif bad=='booltime':args['now_ms']=True
    before=con.total_changes
    with pytest.raises(ValueError):bind_decision_evidence(**args)
    assert con.total_changes==before
    con.close()


def test_two_decisions_same_symbol_epoch_do_not_share_binding():
    args=fixture();con=args['conn']
    first=bind_decision_evidence(**args)
    con.execute("UPDATE decisions SET direction='CALL' WHERE id=2")
    args['decision_id']=2;args['scope']['decision_id']='2'
    for r in args['records'].values():r['scope']=dict(args['scope'])
    second=bind_decision_evidence(**args)
    assert first.evidence_digest!=second.evidence_digest and first.decision_digest!=second.decision_digest
    assert first.decision_id==1 and second.decision_id==2
    con.close()
