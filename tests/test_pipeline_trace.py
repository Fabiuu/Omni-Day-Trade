from copy import deepcopy
from dataclasses import replace, FrozenInstanceError
import pytest
from engine.agents import pipeline_trace as p, directional_adapter as ad
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.directional_scoreboard import FAMILY

ACCOUNT='demo1';EPOCH='fixtureboot1'; START=1000000; READY=901000000; PHASE_DURATION=900000000; END=910000000
SERIAL_STEP=PHASE_DURATION+30; SECOND_READY=READY+SERIAL_STEP; SERIAL_END=READY+2*SERIAL_STEP+10000000
W=tuple((n,'1.000000000000') for n in AGENT_IDS)
S=dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol='frxEURUSD',duration_s=900,decision_id='d1',signal_id='s1',horizon_id='h1',evidence_asof_ms=1000,weight_version='w1',config_version='c1',memory_version='m1')
def receipt(phase=ad.INITIAL,**kw):
    raw={n:dict(scope=dict(S),status='available',action='BUY',confidence=1,reason_code='buy') for n in AGENT_IDS}
    t=dict(scope=dict(S),eligible_symbols=['frxEURUSD'],weights=[list(x) for x in W],clock_epoch=EPOCH,received_us={n:READY for n in AGENT_IDS},checked_us=READY,produced_us=READY,validated_utc_ms=1000,receipt_ttl_us=30000000,phase=phase,phase_id='phase1',parent_phase_id=None,knowledge_snapshot_id='snap1',parent_knowledge_snapshot_id=None,lineage=dict(provisional_digest=None,previous_contract=None,settlement_pin=None,initial_empty_pin='empty'),expected=dict(account=ACCOUNT,environment='demo',profile=FAMILY,currency='USD'),source_fixture=True,dependencies=[dict(id='candles',version='v1',cutoff_utc_ms=1000,pin='fixture',publication_utc_ms=None,revision=None,source_ttl_verified=False)])
    if phase==ad.PENDING:t['lineage']=dict(provisional_digest=None,previous_contract='previous',settlement_pin=None,initial_empty_pin=None)
    t.update(kw)
    return ad.freeze(raw,trusted=t)
def execution(r):
    return dict(version=ad.VERSION,account=ACCOUNT,environment='demo',profile=FAMILY,currency='USD',contract='contract1',direction='BUY',symbol='frxEURUSD',duration_s=900,receipt_digest=r.digest,confirmation='CONFIRMED_FIXTURE',buy_price='1',total_payout='1.8',clock_epoch=EPOCH,executed_us=READY+4,executed_utc_ms=1001,execution_pin='execution',**ad.FLAGS)
def terminal():
    return dict(version=ad.VERSION,account=ACCOUNT,contract='contract1',original_terminal_utc_ms=2000,clock_epoch='unix_utc_ms_v1',ordering_pin='ordering',evidence_pin='e1',endpoint_pin='ep1',parser_version='parser1',fixture_finality=True,**ad.FLAGS)
def outcome(**kw):
    d=dict(account=ACCOUNT,contract='contract1',revision_id='v1',parent_revision_id=None,status='won',realized_profit='0.8',fixture_finality=True,provider_event_utc_ms=2000,applied_utc_ms=2001,external_id='external',kind='fixture',fixture_correction=False);d.update(kw);return d
def eco(r,rows=None,key='eco1'):
    return p.EconomicFixture(key,(ad.bundle(r,execution=execution(r),terminal=terminal()),),(r,),(terminal(),),(outcome(),) if rows is None else rows,W)
def inventory(key='inv1',positions=None,us=START):
    return dict(fixture_id=key,account=ACCOUNT,positions=[] if positions is None else positions,us=us,clock_epoch=EPOCH)
def context(r=None,**kw):
    r=r or receipt();attempt=p.attempt_identity(ACCOUNT,'d1',r.digest,1)
    d=dict(account=ACCOUNT,gates=(dict(fixture_id='gate1',account=ACCOUNT,receipt_digest=r.digest,generation=1),),inventories=(inventory(),),rearms=(dict(fixture_id='arm1',account=ACCOUNT,generation=1),dict(fixture_id='arm2',account=ACCOUNT,generation=2)),acceptances=(dict(fixture_id='accepted1',account=ACCOUNT,contract='contract1',receipt_digest=r.digest,direction='BUY',attempt_id=attempt),),receipts=(r,));d.update(kw);return p.Expected(**d)
def event(kind,us=None,**payload):
    return dict(seq=0,us=READY+10 if us is None else us,utc_ms=3000+(us-START)//1000 if us is not None else 3000+(READY+10-START)//1000,clock_epoch=EPOCH,kind=kind,payload=payload)
def base(r=None):
    r=r or receipt()
    return [event('inventory',START,fixture_id='inv1'),event('rearm',START,fixture_id='arm1',generation=1),event('analysis_start',START,phase_id='phase1',snapshot_id='snap1',parent_snapshot_id=None),event('analysis_complete',READY),event('final',READY+1,receipt_digest=r.digest)]
def reserved(r=None):
    r=r or receipt();return base(r)+[event('reserve',READY+2,receipt_digest=r.digest,generation=1,gate_fixture='gate1')]
def attempted(r=None):return reserved(r)+[event('attempt',READY+3,generation=1)]
def opened(r=None):return attempted(r)+[event('accepted',READY+4,fixture_id='accepted1')]
def run(events=None,expected=None,manifest=None,cutoff_us=END):
    events=deepcopy(base() if events is None else events)
    events.append(event('boundary',cutoff_us,trace_id='trace1'))
    for i,e in enumerate(events):e['seq']=i
    events=tuple(events)
    manifest=manifest or p.seal(events,trace_id='trace1',account=ACCOUNT,start_us=START,cutoff_us=cutoff_us,clock_epoch=EPOCH)
    return p.run_trace(events,manifest=manifest,expected=expected or context())
def last_before_boundary(result):return result.history[-2][2]

def test_initial_unknown_explicit_expected_inventory_only():
    x=run([event('analysis_start',START,phase_id='phase1',snapshot_id='snap1',parent_snapshot_id=None)],context(inventories=()))
    assert x.history[0][2]==p.State(start_us=START,phase_start_us=START,cutoff_us=END,clock_epoch=EPOCH,preparation='INITIAL_ANALYSIS',phase_id='phase1',snapshot_id='snap1',reason='OBSERVED')
    x=run([event('inventory',START,fixture_id='inv1')]);assert x.history[0][2].exposure=='NONE_FIXTURE'
    x=run([event('inventory',START,fixture_id='forged')]);assert x.history[0][2].exposure=='INITIAL_UNKNOWN';assert x.history[0][2].reason=='INVENTORY_UNVERIFIED'

def test_complete_baseline_deterministic_and_immutable():
    r=receipt();e=attempted(r);old=deepcopy(e);c=context(r);x=run(e,c);y=run(e,c)
    assert x==y and e==old and x.state.start_us==START and x.state.cutoff_us==END and x.state.clock_epoch==EPOCH
    assert x.state.exposure=='ATTEMPT_UNKNOWN' and x.state.preparation=='FINAL'
    assert x.state.decisions==((ACCOUNT,'d1'),) and len(x.state.intents)==1
    assert x.state.attempts==(x.state.active_attempt,) and x.state.ledger==()
    for obj in (x,x.state,x.state.intents[0]):
        assert obj.execution_allowed is False and obj.purchase_gate is False and obj.calibrated is False
    with pytest.raises(FrozenInstanceError):x.state.exposure='NONE_FIXTURE'

@pytest.mark.parametrize('elapsed,prep,reason',[(899999999,'INITIAL_ANALYSIS','WARMUP_INCOMPLETE'),(900000000,'PREPARING_NEXT','OBSERVED')])
def test_warmup_exact_and_replay_not_restart(elapsed,prep,reason):
    es=base()[:3]+[event('analysis_complete',START+elapsed)]
    x=run(es);s=x.history[-2][2];assert s.preparation==prep and s.reason==reason and s.start_us==START
    assert x==run(es)

@pytest.mark.parametrize('field,value',[('seq',True),('seq',4),('us',True),('us',START-1),('us',END+1),('clock_epoch','reboot'),('utc_ms',True),('kind','unrecognized'),('payload',{'extra':1})])
def test_malformed_events_atomic_fixed(field,value):
    es=[event('timeout',START),event('boundary',END,trace_id='trace1')];es[1]['seq']=1;es[0][field]=value
    with pytest.raises(p.TraceError):p.seal(tuple(es),trace_id='trace1',account=ACCOUNT,start_us=START,cutoff_us=END,clock_epoch=EPOCH)

@pytest.mark.parametrize('mode',['truncated','digest','final_us','checkpoint','start','bool_count'])
def test_manifest_completeness(mode):
    x=run();es=tuple(ad.load_json(e) for e in x.events);m=ad.load_json(x.manifest)
    if mode=='truncated':es=es[:-1]
    elif mode=='digest':m['events_digest']='0'*64
    elif mode=='final_us':m['final_us']-=1
    elif mode=='checkpoint':m['checkpoint']='NONE_FIXTURE'
    elif mode=='start':m['start_us']+=1
    else:m['event_count']=True
    with pytest.raises(p.TraceError):p.run_trace(es,manifest=ad._bound(m),expected=context())

class D(dict):pass
class I(int):pass
@pytest.mark.parametrize('bad',[D(x=1),{'seq':I(0)}, {'confidence':float('nan')}, {'deep':[[[[[[[[[1]]]]]]]]]}])
def test_noncanonical_malformed(bad):
    with pytest.raises(p.TraceError):run([bad])

def test_cycle_and_bound():
    d={};d['x']=d
    with pytest.raises(p.TraceError):run([d])
    with pytest.raises(p.TraceError):run([event('timeout',START) for _ in range(101)])

@pytest.mark.parametrize('mode',['missing','manual'])
def test_inventory_blocks_reserve(mode):
    r=receipt();c=context(r,inventories=() if mode=='missing' else (inventory(positions=['manual']),))
    x=run(reserved(r),c);s=x.history[-2][2];assert s.reason==('EXPOSURE_BLOCKED' if mode=='missing' else 'INVENTORY_BLOCKED');assert s.exposure==('INITIAL_UNKNOWN' if mode=='missing' else 'EXTERNAL_OPEN');assert s.intents==() and s.decisions==()

def test_pending_buy_cannot_final_or_reserve():
    r=receipt(ad.PENDING);es=base(r);es[-1]=event('provisional',READY+1,receipt_digest=r.digest);es+=[event('reserve',READY+2,receipt_digest=r.digest,generation=1,gate_fixture='gate1')]
    x=run(es,context(r));s=x.history[-2][2];assert s.preparation=='PROVISIONAL' and s.exposure=='NONE_FIXTURE' and s.reason=='FINAL_REQUIRED'

@pytest.mark.parametrize('gate,gen,reason',[('missing',1,'FIXTURE_GATE_BLOCKED'),('gate1',0,'STOP_FENCE'),('gate1',2,'STOP_FENCE')])
def test_reserve_fixture_gate_generation(gate,gen,reason):
    r=receipt();x=run(base(r)+[event('reserve',READY+2,receipt_digest=r.digest,generation=gen,gate_fixture=gate)],context(r));assert x.history[-2][2].reason==reason;assert not x.state.intents

def test_duplicate_attempt_and_empty_inventory_never_release():
    r=receipt();es=attempted(r)+[event('attempt',READY+5,generation=1),event('inventory',READY+6,fixture_id='inv1'),event('timeout',READY+7),event('lease_expired',READY+8),event('crash',READY+9)]
    x=run(es,context(r));assert all(h[2].exposure=='ATTEMPT_UNKNOWN' for h in x.history[6:]);assert len(x.state.intents)==1 and x.state.attempts==x.history[6][2].attempts

@pytest.mark.parametrize('before', [True,False])
def test_stop_before_after_attempt(before):
    r=receipt();es=reserved(r)
    if before:es+=[event('stop',READY+3,generation=1),event('attempt',READY+4,generation=1)]
    else:es+=[event('attempt',READY+3,generation=1),event('stop',READY+4,generation=2)]
    x=run(es,context(r));assert x.state.stopped and len(x.state.intents)==(0 if before else 1);assert x.state.exposure==('RESERVED_FIXTURE' if before else 'ATTEMPT_UNKNOWN')

@pytest.mark.parametrize('gen',[0,1])
def test_rearm_same_lower_sticky(gen):
    r=receipt();es=attempted(r)+[event('stop',READY+4,generation=1),event('rearm',READY+5,fixture_id='arm1',generation=gen)]
    s=last_before_boundary(run(es,context(r)));assert s.reason=='REARM_NOT_NEWER' and s.stopped and s.generation==1 and s.exposure=='ATTEMPT_UNKNOWN' and len(s.intents)==1

def test_higher_rearm_does_not_erase_open_or_unknown():
    r=receipt()
    for es,exposure in ((attempted(r),'ATTEMPT_UNKNOWN'),(opened(r),'OPEN_FIXTURE')):
        x=run(es+[event('stop',READY+5,generation=1),event('rearm',READY+6,fixture_id='arm2',generation=2),event('reserve',READY+7,receipt_digest=r.digest,generation=2,gate_fixture='gate1')],context(r));assert x.state.exposure==exposure and x.state.generation==2 and not x.state.stopped and len(x.state.intents)==1

@pytest.mark.parametrize('field,value',[('direction','SELL'),('receipt_digest','bad'),('attempt_id','bad')])
def test_acceptance_expected_binding(field,value):
    r=receipt();c=context(r);accept=dict(c.acceptances[0]);accept[field]=value;c=replace(c,acceptances=(accept,));s=last_before_boundary(run(opened(r),c));assert s.exposure=='ATTEMPT_UNKNOWN';assert s.reason.startswith('ACCEPTANCE_')

def test_preparing_next_final_not_release_exposure():
    r=receipt();es=opened(r)+[event('analysis_start',READY+5,phase_id='nextphase',snapshot_id='nextsnap',parent_snapshot_id='snap1')]
    s=last_before_boundary(run(es,context(r)));assert s.exposure=='OPEN_FIXTURE' and s.preparation=='PREPARING_NEXT' and s.start_us==START and len(s.intents)==1

def test_expiry_mtm_not_terminal_and_no_balance_delta():
    r=receipt();s=last_before_boundary(run(opened(r)+[event('expiry_or_mtm',READY+5)],context(r)));assert s.exposure=='OPEN_FIXTURE' and s.ledger==() and s.reason=='NOT_TERMINAL_PROOF'
    bad=event('reconcile',READY+5,fixture_id='recon',balance_before='1',balance_after='2')
    with pytest.raises(p.TraceError):run(opened(r)+[bad],context(r))

def test_terminal_application_and_reconciliation_distinct():
    r=receipt();f=eco(r);rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=f.initial_weights)
    inv=inventory('after',us=READY+6);recon=dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after')
    c=context(r,economics=(f,),inventories=(inventory(),inv),reconciliations=(recon,));es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1')]
    x=run(es,c);assert x.state.exposure=='SETTLING_FIXTURE' and len(x.state.ledger)==1 and x.state.reconciliation_id is None
    y=run(es+[event('reconcile',READY+6,fixture_id='recon')],c);assert y.state.exposure=='NONE_FIXTURE' and y.state.previous_contract=='contract1' and y.state.reconciliation_id=='recon' and y.state.economic_replay==rep
    assert y.state.attempts==x.state.attempts and y.state.ledger==x.state.ledger

@pytest.mark.parametrize('bad',['missing','balance_unknown','old_inventory','position_open'])
def test_reconciliation_fail_closed(bad):
    r=receipt();f=eco(r);rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    inv=inventory('after',positions=['manual'] if bad=='position_open' else [],us=START if bad=='old_inventory' else READY+6)
    recon=dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash='wrong' if bad=='balance_unknown' else rep.replay.version_hash,inventory_id='after')
    c=context(r,economics=(f,),inventories=(inventory(),inv),reconciliations=() if bad=='missing' else (recon,))
    s=last_before_boundary(run(opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('reconcile',READY+6,fixture_id='recon')],c));assert s.exposure=='SETTLING_FIXTURE' and s.reason=='RECONCILIATION_UNVERIFIED'

def test_stop_allows_settlement_not_new_intent():
    r=receipt();c=context(r,economics=(eco(r),));es=opened(r)+[event('stop',READY+5,generation=2),event('terminal_apply',READY+6,fixture_id='eco1',contract='contract1')]
    s=last_before_boundary(run(es,c));assert s.stopped and s.exposure=='SETTLING_FIXTURE' and len(s.intents)==1 and len(s.ledger)==1

def test_correction_preserves_bundles_replays_outcomes_only():
    r=receipt();win=outcome();loss=outcome(revision_id='v2',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True)
    f=eco(r);corrected=eco(r,(win,loss),'eco2');es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('correction',READY+6,fixture_id='eco2',contract='contract1')]
    x=run(es,context(r,economics=(f,corrected)));assert len(x.state.ledger)==2 and x.state.exposure=='SETTLING_FIXTURE';assert x.state.economic_replay.bundles==f.bundles;assert x.state.economic_replay.replay.canonical==((ACCOUNT,'contract1','lost'),);assert len(x.state.economic_replay.replay.samples)==11

@pytest.mark.parametrize('bad',['unverified','fork','lost_history','open','mtm'])
def test_economic_conflict_blocks_preserves_history(bad):
    r=receipt();f=eco(r);loss=outcome(revision_id='v2',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True)
    rows=(outcome(),loss)
    if bad=='unverified':loss['fixture_correction']=False
    elif bad=='fork':rows+=(outcome(revision_id='v3',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True),)
    elif bad=='lost_history':rows=(outcome(status='lost',realized_profit='-1'),)
    elif bad=='open':rows=(outcome(status='open',realized_profit='-1'),)
    else:rows=(outcome(status='expired',realized_profit='-1',fixture_finality=False),)
    new=eco(r,rows,'bad');es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('correction',READY+6,fixture_id='bad',contract='contract1')]
    x=run(es,context(r,economics=(f,new)));s=x.history[-2][2];assert s.reason=='ECONOMIC_CONFLICT' and s.exposure=='SETTLEMENT_UNKNOWN' and len(s.ledger)==1 and s.economic_replay==x.history[-3][2].economic_replay

def test_missing_application_never_release():
    r=receipt();s=last_before_boundary(run(opened(r)+[event('terminal_apply',READY+5,fixture_id='missing',contract='contract1'),event('reconcile',READY+6,fixture_id='missing')],context(r)));assert s.exposure=='OPEN_FIXTURE' and s.ledger==()

@pytest.mark.parametrize('entry',[lambda:p.run_trace(None,manifest='{}',expected=None),lambda:p.seal(None,trace_id='t',account='a',start_us=0,cutoff_us=1,clock_epoch='e'),lambda:p.attempt_identity('x',[],{},True)])
def test_public_errors(entry):
    with pytest.raises(p.TraceError):entry()


def test_delayed_initial_analysis_does_not_fake900seconds():
    x=run([event('analysis_start',READY-1,phase_id='phase1',snapshot_id='snap1',parent_snapshot_id=None),event('analysis_complete',READY)])
    assert x.history[0][2].reason=='ANALYSIS_START_MISMATCH' and x.state.preparation=='NOT_STARTED'

def test_receipt_expired_between_reserve_and_attempt():
    r=receipt();es=reserved(r)+[event('attempt',READY+30000001,generation=1)]
    # Build larger declared boundary but retain original warmup start.
    es.append(event('boundary',READY+40000000,trace_id='late'))
    for i,e in enumerate(es):e['seq']=i
    spec=p.seal(tuple(es),trace_id='late',account=ACCOUNT,start_us=START,cutoff_us=READY+40000000,clock_epoch=EPOCH)
    x=p.run_trace(tuple(es),manifest=spec,expected=context(r));assert x.state.exposure=='RESERVED_FIXTURE' and x.state.intents==() and x.history[-2][2].reason=='RECEIPT_EXPIRED'

@pytest.mark.parametrize('mutation',['signal_id','horizon_id','memory_version','config_version','weight_version'])
def test_primary_decision_reuse_blocked_after_reconciliation(mutation):
    r=receipt();f=eco(r);rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    payload=ad.revalidate(r)['inputs'];raw=deepcopy(payload['records']);t=deepcopy(payload['trusted'])
    for record in raw.values():
        record['scope'][mutation]='new'
        if record['confidence'] is not None:record['confidence']=float(record['confidence'])
    # Update t with P2 info AND correct timestamps
    P2_START = READY + 100
    P2_FINAL = P2_START + PHASE_DURATION
    P2_CUTOFF = P2_FINAL + 100
    t['scope'][mutation]='new'
    t.update(phase=ad.FINAL,phase_id='phase2',parent_phase_id='phase1',knowledge_snapshot_id='snap2',parent_knowledge_snapshot_id='snap1')
    t['lineage']=dict(provisional_digest=r.digest,previous_contract='contract1',settlement_pin='settledfixture',initial_empty_pin=None)
    t['weights']=[list(x) for x in rep.replay.weights]
    t['checked_us']=P2_FINAL
    t['produced_us']=P2_FINAL
    t['received_us']={n:P2_FINAL for n in AGENT_IDS}
    r2=ad.freeze(raw,trusted=t)
    
    # Reconciliation uses an already observed empty inventory, not a future P2 photo.
    c=context(r,gates=(dict(fixture_id='gate1',account=ACCOUNT,receipt_digest=r.digest,generation=1),dict(fixture_id='gate2',account=ACCOUNT,receipt_digest=r2.digest,generation=1)),receipts=(r,r2),economics=(f,),inventories=(inventory(),inventory('after',us=READY+6)),reconciliations=(dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after'),))
    es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('reconcile',READY+6,fixture_id='recon'),event('analysis_start',P2_START,phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1'),event('analysis_complete',P2_FINAL),event('final',P2_FINAL+1,receipt_digest=r2.digest),event('reserve',P2_FINAL+2,receipt_digest=r2.digest,generation=1,gate_fixture='gate2')]
    # Use custom seal with larger cutoff
    events=deepcopy(es)
    events.append(event('boundary',P2_CUTOFF,trace_id='trace1'))
    for i,e in enumerate(events):e['seq']=i
    events=tuple(events)
    manifest=p.seal(events,trace_id='trace1',account=ACCOUNT,start_us=START,cutoff_us=P2_CUTOFF,clock_epoch=EPOCH)
    x=p.run_trace(events,manifest=manifest,expected=c)
    s=x.history[-2][2];assert s.reason=='DECISION_ALREADY_ADMITTED' and s.exposure=='NONE_FIXTURE' and len(s.intents)==1 and len(s.decisions)==1 and s.ledger==x.history[-3][2].ledger

def test_future_cutoff_not_clamped_and_duplicate_fixture_invalid():
    r=receipt();t=ad.revalidate(r)['inputs']['trusted'];t=deepcopy(t);t['dependencies'][0]['cutoff_utc_ms']=1001
    raw={n:dict(scope=dict(S),status='available',action='BUY',confidence=1,reason_code='buy') for n in AGENT_IDS}
    with pytest.raises(ad.AdapterError):ad.freeze(raw,trusted=t)
    with pytest.raises(p.TraceError):run(expected=context(inventories=(inventory(),inventory())))


def test_gate_cannot_be_chosen_by_event_boolean_or_selfasserted_string():
    r=receipt()
    with pytest.raises(p.TraceError):run(base(r)+[event('reserve',READY+2,receipt_digest=r.digest,generation=1,gate_fixture=True)],context(r))
    x=run(reserved(r),context(r,gates=()));assert x.state.reason=='FIXTURE_GATE_BLOCKED' and x.state.exposure=='NONE_FIXTURE' and x.state.intents==()

def test_one_contract_two_receipts_guard_after_next_decision():
    r=receipt();f=eco(r);rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    raw={n:dict(scope=dict(S,decision_id='d2'),status='available',action='BUY',confidence=1,reason_code='buy') for n in AGENT_IDS};t=deepcopy(ad.revalidate(r)['inputs']['trusted']);t['scope']['decision_id']='d2';t.update(phase=ad.FINAL,phase_id='phase2',parent_phase_id='phase1',knowledge_snapshot_id='snap2',parent_knowledge_snapshot_id='snap1');t['lineage']=dict(provisional_digest=r.digest,previous_contract='contract1',settlement_pin='settled',initial_empty_pin=None)
    t['checked_us']=SECOND_READY;t['produced_us']=SECOND_READY;t['received_us']={n:SECOND_READY for n in AGENT_IDS};t['weights']=[list(x) for x in rep.replay.weights];r2=ad.freeze(raw,trusted=t);c=context(r,receipts=(r,r2),economics=(f,),inventories=(inventory(),inventory('after',us=READY+6)),reconciliations=(dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after'),),gates=(dict(fixture_id='gate1',account=ACCOUNT,receipt_digest=r.digest,generation=1),dict(fixture_id='gate2',account=ACCOUNT,receipt_digest=r2.digest,generation=1)))
    accept2=dict(fixture_id='accept2',account=ACCOUNT,contract='contract1',receipt_digest=r2.digest,direction='BUY',attempt_id=p.attempt_identity(ACCOUNT,'d2',r2.digest,1));c=replace(c,acceptances=c.acceptances+(accept2,))
    es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('reconcile',READY+6,fixture_id='recon'),event('analysis_start',READY+7,phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1'),event('final',SECOND_READY+0,receipt_digest=r2.digest),event('reserve',SECOND_READY+1,receipt_digest=r2.digest,generation=1,gate_fixture='gate2'),event('attempt',SECOND_READY+2,generation=1),event('accepted',SECOND_READY+3,fixture_id='accept2')]
    x=run(es,c,cutoff_us=SERIAL_END);assert x.state.reason=='CONTRACT_ALREADY_BOUND' and x.state.exposure=='ATTEMPT_UNKNOWN' and len(x.state.contracts)==1 and len(x.state.intents)==2


def test_new_manual_inventory_after_preparation_blocks_reserve():
    r=receipt();manual=inventory('manual',positions=['manual'],us=READY+2);es=base(r)+[event('inventory',READY+2,fixture_id='manual'),event('reserve',READY+3,receipt_digest=r.digest,generation=1,gate_fixture='gate1')]
    x=run(es,context(r,inventories=(inventory(),manual)));assert x.state.exposure=='EXTERNAL_OPEN' and x.state.intents==() and x.state.reason=='INVENTORY_BLOCKED'

def test_new_manual_inventory_between_reserve_attempt_blocks_intent():
    r=receipt();manual=inventory('manual',positions=['manual'],us=READY+3);es=reserved(r)+[event('inventory',READY+3,fixture_id='manual'),event('attempt',READY+4,generation=1)]
    x=run(es,context(r,inventories=(inventory(),manual)));assert x.state.exposure=='EXTERNAL_OPEN' and x.state.intents==() and x.state.reason=='INVENTORY_BLOCKED'


@pytest.mark.parametrize('status',['sold','cancelled','refund','void','zero'])
@pytest.mark.parametrize('finality',[False,True])
def test_unreviewed_terminal_status_cannot_open_barrier(status,finality):
    r=receipt();row=outcome(status=status,realized_profit=None,fixture_finality=finality);f=eco(r,(row,));rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    recon=dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after')
    c=context(r,economics=(f,),inventories=(inventory(),inventory('after',us=READY+6)),reconciliations=(recon,))
    es=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('reconcile',READY+6,fixture_id='recon')]
    x=run(es,c);assert x.history[-3][2].reason=='ECONOMIC_CONFLICT' and x.history[-3][2].exposure=='SETTLEMENT_UNKNOWN';assert x.state.exposure=='SETTLEMENT_UNKNOWN' and x.state.reason=='RECONCILIATION_UNVERIFIED' and x.state.ledger==() and x.state.reconciliation_id is None and len(x.state.intents)==1

def serial_fixture(count=2, corrected_first=False):
    rep=None
    rs=[];bundles=[];terms=[];rows=[];accepts=[];gates=[];invs=[inventory()];recons=[];economics=[];es=[];last_hash=None
    for i in range(count):
        number=i+1;contract='contract'+str(number);decision='d'+str(number);phase='phase'+str(number);snap='snap'+str(number);offset=i*SERIAL_STEP
        if i==0:r=receipt()
        else:
            raw={n:dict(scope=dict(S,decision_id=decision),status='available',action='BUY',confidence=1,reason_code='buy') for n in AGENT_IDS}
            t=deepcopy(ad.revalidate(rs[-1])['inputs']['trusted']);t['scope']['decision_id']=decision;t['weights']=[list(x) for x in rep.replay.weights];t['scope']['weight_version']='w'+str(number)
            for record in raw.values():record['scope']['weight_version']='w'+str(number)
            t.update(phase=ad.FINAL,phase_id=phase,parent_phase_id='phase'+str(i),knowledge_snapshot_id=snap,parent_knowledge_snapshot_id='snap'+str(i));t['lineage']=dict(provisional_digest=rs[-1].digest,previous_contract='contract'+str(i),settlement_pin='settled'+str(i),initial_empty_pin=None)
            t['checked_us']=READY+offset;t['produced_us']=READY+offset;t['received_us']={n:READY+offset for n in AGENT_IDS};t['validated_utc_ms']=1000+i*900000
            r=ad.freeze(raw,trusted=t)
        rs.append(r);gate='gate'+str(number);accept='accept'+str(number);ek='eco'+str(number)
        gates.append(dict(fixture_id=gate,account=ACCOUNT,receipt_digest=r.digest,generation=1))
        accepts.append(dict(fixture_id=accept,account=ACCOUNT,contract=contract,receipt_digest=r.digest,direction='BUY',attempt_id=p.attempt_identity(ACCOUNT,decision,r.digest,1)))
        ex=execution(r);ex['contract']=contract;ex['executed_us']=READY+offset+4;ex['executed_utc_ms']=1001+i*900000;term=terminal();term['contract']=contract;term['original_terminal_utc_ms']=2000+i*900000
        bundles.append(ad.bundle(r,execution=ex,terminal=term));terms.append(term)
        row=outcome(contract=contract,status='won' if i%2==0 else 'lost',realized_profit='0.8' if i%2==0 else '-1',revision_id='c'+str(number)+'v1',provider_event_utc_ms=2000+i*900000,applied_utc_ms=2001+i*900000);rows.append(row)
        f=p.EconomicFixture(ek,tuple(bundles),tuple(rs),tuple(terms),tuple(rows),W);economics.append(f)
        rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W);last_hash=rep.replay.version_hash
        invkey='inv'+str(number+1);invs.append(inventory(invkey,us=READY+offset+6));rk='recon'+str(number);recons.append(dict(fixture_id=rk,account=ACCOUNT,contract=contract,economic_hash=last_hash,inventory_id=invkey))
        if i==0:es+=base(r)
        else:es+=[event('analysis_start',READY+offset-PHASE_DURATION,phase_id=phase,snapshot_id=snap,parent_snapshot_id='snap'+str(i)),event('final',READY+offset+1,receipt_digest=r.digest)]
        es += [event('reserve',READY+offset+2,receipt_digest=r.digest,generation=1,gate_fixture=gate),event('attempt',READY+offset+3,generation=1),event('accepted',READY+offset+4,fixture_id=accept),event('terminal_apply',READY+offset+5,fixture_id=ek,contract=contract),event('reconcile',READY+offset+6,fixture_id=rk)]
    c=context(rs[0],receipts=tuple(rs),gates=tuple(gates),acceptances=tuple(accepts),inventories=tuple(invs),reconciliations=tuple(recons),economics=tuple(economics))
    return es,c,rs,rows,bundles,terms

@pytest.mark.parametrize('count',[2,3])
def test_multiple_serial_contracts_cumulative_ema(count):
    es,c,rs,rows,bundles,terms=serial_fixture(count)
    x=run(es,c,cutoff_us=SERIAL_END);assert x.state.exposure=='NONE_FIXTURE' and not x.state.pending_materialization and len(x.state.ledger)==count and len(x.state.intents)==count and len(x.state.contracts)==count
    assert x.state.economic_replay.replay.canonical==tuple((ACCOUNT,'contract'+str(i+1),'won' if i%2==0 else 'lost') for i in range(count))
    assert x.state.economic_replay.replay.weights[0][1]=={2:'0.973000000000',3:'0.973810000000'}[count]
    assert x==run(es,c,cutoff_us=SERIAL_END)


def test_late_first_correction_after_second_and_duplicate_first():
    es,c,rs,rows,bundles,terms=serial_fixture(2);before=run(es,c,cutoff_us=SERIAL_END)
    revised=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=True)
    f=p.EconomicFixture('late',tuple(bundles),tuple(rs),tuple(terms),tuple(rows+[revised]),W)
    rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    c=replace(c,economics=c.economics+(f,),inventories=c.inventories+(inventory('lateempty',us=SECOND_READY+80),),reconciliations=c.reconciliations+(dict(fixture_id='laterecon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='lateempty'),))
    corrected=es+[event('correction',SECOND_READY+70,fixture_id='late',contract='contract1')]
    x=run(corrected,c,cutoff_us=SERIAL_END);assert x.state.exposure=='NONE_FIXTURE' and x.state.pending_materialization==('contract1',) and len(x.state.ledger)==3 and x.state.active_contract is None
    assert x.state.economic_replay.bundles==before.state.economic_replay.bundles
    assert x.state.economic_replay.replay.weights[0][1]=='0.946810000000'
    final=run(corrected+[event('reconcile',SECOND_READY+80,fixture_id='laterecon'),event('terminal_apply',SECOND_READY+81,fixture_id='late',contract='contract1')],c,cutoff_us=SERIAL_END)
    assert final.state.reason=='ECONOMIC_DUPLICATE' and not final.state.pending_materialization and len(final.state.ledger)==3 and len(final.state.intents)==2


def test_late_correction_while_second_open_preserves_exposure_and_blocks_admission():
    es,c,rs,rows,bundles,terms=serial_fixture(2)
    # Cut second cycle before its terminal/apply; retain its OPEN exposure.
    es=es[:-2]
    revised=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=True)
    first=c.economics[0]
    f=replace(first,fixture_id='late',outcomes=first.outcomes+(revised,))
    c=replace(c,economics=c.economics+(f,))
    x=run(es+[event('correction',SECOND_READY+70,fixture_id='late',contract='contract1')],c,cutoff_us=SERIAL_END)
    assert x.state.exposure=='OPEN_FIXTURE' and x.state.active_contract=='contract2' and x.state.pending_materialization==('contract1',) and len(x.state.intents)==2 and len(x.state.ledger)==2


def test_failed_late_correction_cannot_use_old_reconcile_hash_to_clear_conflict():
    es,c,rs,rows,bundles,terms=serial_fixture(2);before=run(es,c,cutoff_us=SERIAL_END)
    bad=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=False)
    f=p.EconomicFixture('badlate',tuple(bundles),tuple(rs),tuple(terms),tuple(rows+[bad]),W)
    recon=dict(fixture_id='fakeclear',account=ACCOUNT,contract='contract1',economic_hash=before.state.ledger[-1][2],inventory_id='lateempty')
    c=replace(c,economics=c.economics+(f,),inventories=c.inventories+(inventory('lateempty',us=SECOND_READY+80),),reconciliations=c.reconciliations+(recon,))
    x=run(es+[event('correction',SECOND_READY+70,fixture_id='badlate',contract='contract1'),event('reconcile',SECOND_READY+80,fixture_id='fakeclear')],c,cutoff_us=SERIAL_END)
    assert x.state.exposure=='NONE_FIXTURE' and x.state.pending_materialization==('contract1',) and x.state.materialization_conflicts==('contract1',) and x.state.reason=='RECONCILIATION_UNVERIFIED' and x.state.ledger==before.state.ledger


@pytest.mark.parametrize('conflict',[False,True])
def test_correction_between_reserve_and_attempt_blocks_boundary(conflict):
    es,c,rs,rows,bundles,terms=serial_fixture(2);es=es[:-4] # retain reserve2, no attempt2/accept2/application2/recon2
    first=c.economics[0];rev=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=not conflict)
    f=replace(first,fixture_id='late',outcomes=first.outcomes+(rev,));c=replace(c,economics=c.economics+(f,))
    es += [event('correction',SECOND_READY+40,fixture_id='late',contract='contract1'),event('stop',SECOND_READY+41,generation=1),event('rearm',SECOND_READY+42,fixture_id='arm2',generation=2),event('timeout',SECOND_READY+43),event('lease_expired',SECOND_READY+44),event('attempt',SECOND_READY+45,generation=2)]
    x=run(es,c,cutoff_us=SERIAL_END);assert x.state.exposure=='RESERVED_FIXTURE' and x.state.pending_materialization==('contract1',) and len(x.state.intents)==1 and x.state.reason=='MATERIALIZATION_PENDING' and x.state.final_receipt is None

def test_reconcile_after_correction_still_requires_new_final_for_reserved_attempt():
    es,c,rs,rows,bundles,terms=serial_fixture(2);es=es[:-4];first=c.economics[0];rev=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=True);f=replace(first,fixture_id='late',outcomes=first.outcomes+(rev,));rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W)
    c=replace(c,economics=c.economics+(f,),inventories=c.inventories+(inventory('lateempty',us=SECOND_READY+42),),reconciliations=c.reconciliations+(dict(fixture_id='clear',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='lateempty'),))
    es += [event('correction',SECOND_READY+40,fixture_id='late',contract='contract1'),event('reconcile',SECOND_READY+42,fixture_id='clear'),event('attempt',SECOND_READY+43,generation=1)]
    x=run(es,c,cutoff_us=SERIAL_END);assert not x.state.pending_materialization and x.state.exposure=='RESERVED_FIXTURE' and len(x.state.intents)==1 and x.state.reason=='RESERVATION_REQUIRES_NEW_FINAL'

def test_correction_after_attempt_preserves_effect_unknown():
    es,c,rs,rows,bundles,terms=serial_fixture(2);es=es[:-3];first=c.economics[0];rev=outcome(contract='contract1',revision_id='c1v2',parent_revision_id='c1v1',status='lost',realized_profit='-1',fixture_correction=True);f=replace(first,fixture_id='late',outcomes=first.outcomes+(rev,));c=replace(c,economics=c.economics+(f,))
    x=run(es+[event('correction',SECOND_READY+40,fixture_id='late',contract='contract1')],c,cutoff_us=SERIAL_END);assert x.state.exposure=='ATTEMPT_UNKNOWN' and x.state.active_attempt is not None and len(x.state.intents)==2 and x.state.pending_materialization==('contract1',)


@pytest.mark.parametrize('observe_before_terminal',[False,True])
def test_new_manual_inventory_cannot_be_erased_by_old_empty_reconcile(observe_before_terminal):
    r=receipt();f=eco(r);rep=ad.replay_set(f.bundles,expected_receipts=f.expected_receipts,expected_terminals=f.expected_terminals,outcomes=f.outcomes,initial_weights=W);empty=inventory('empty',us=READY+6);manual=inventory('manual',positions=['manual'],us=READY+7);recon=dict(fixture_id='clear',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='empty');c=context(r,economics=(f,),inventories=(inventory(),empty,manual),reconciliations=(recon,));es=opened(r)
    if observe_before_terminal:es+=[event('inventory',READY+7,fixture_id='manual'),event('terminal_apply',READY+8,fixture_id='eco1',contract='contract1')]
    else:es+=[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('inventory',READY+7,fixture_id='manual')]
    es+=[event('inventory',READY+9,fixture_id='empty'),event('reconcile',READY+10,fixture_id='clear')]
    x=run(es,c);assert x.state.exposure=='SETTLING_FIXTURE' and x.state.inventory_positions==('manual',) and x.state.inventory_us==READY+7 and x.state.reason in ('RECONCILIATION_STALE_INVENTORY','RECONCILIATION_UNVERIFIED') and len(x.state.intents)==1

def test_equal_timestamp_inventory_conflict_sticky_no_empty_winner():
    r=receipt();man=inventory('manual',positions=['manual'],us=READY+2);empty=inventory('sameempty',us=READY+2);c=context(r,inventories=(inventory(),man,empty));es=base(r)+[event('inventory',READY+2,fixture_id='manual'),event('inventory',READY+3,fixture_id='sameempty'),event('reserve',READY+4,receipt_digest=r.digest,generation=1,gate_fixture='gate1')];x=run(es,c);assert x.state.inventory_conflict and x.state.inventory_positions==('manual',) and x.state.intents==() and x.state.reason=='INVENTORY_BLOCKED'

# Fixed serial schedule: P2 starts SECOND_READY-PHASE_DURATION, ends SECOND_READY.
# Every replacement receipt below is freshly frozen at its own checked/produced time.
def phase2_guard_case(elapsed=PHASE_DURATION, kind='provisional', mutation=None):
    es,c,rs,*_=serial_fixture(2)
    index=next(i for i,e in enumerate(es) if e['kind']=='analysis_start' and e['payload']['phase_id']=='phase2')
    prefix=es[:index+1];start=prefix[-1]['us'];at=start+elapsed
    payload=deepcopy(ad.revalidate(rs[1])['inputs']);raw=payload['records'];t=payload['trusted']
    for row in raw.values():
        if row['confidence'] is not None:row['confidence']=float(row['confidence'])
    t.update(checked_us=at,produced_us=at,received_us={n:at for n in AGENT_IDS})
    if kind=='provisional':
        t['phase']=ad.PENDING;t['lineage'].update(provisional_digest=None,settlement_pin=None)
    if mutation:mutation(t)
    r=ad.freeze(raw,trusted=t);c=replace(c,receipts=c.receipts if r.digest in {v.digest for v in c.receipts} else c.receipts+(r,))
    return prefix+[event(kind,at,receipt_digest=r.digest)],c,start,r

@pytest.mark.parametrize('elapsed',[0,1,899999999,900000000])
@pytest.mark.parametrize('kind',['provisional','final'])
def test_current_phase_exact_guard_not_initial_elapsed(elapsed,kind):
    es,c,start,r=phase2_guard_case(elapsed,kind)
    x=run(es,c,cutoff_us=SERIAL_END);before=x.history[-3][2];after=x.history[-2][2]
    assert before.phase_start_us==after.phase_start_us==start and after.start_us==START
    if elapsed<PHASE_DURATION:
        assert after==replace(before,reason='PHASE_ANALYSIS_INCOMPLETE')
    else:
        assert after.preparation==('PROVISIONAL' if kind=='provisional' else 'FINAL')
        assert after.reason=='OBSERVED'
        assert after.final_receipt==(None if kind=='provisional' else r.digest)
    assert len(after.intents)==1 and not after.execution_allowed and not after.purchase_gate

@pytest.mark.parametrize('mode',['epoch','phase','snapshot','parent_snapshot','future_check'])
@pytest.mark.parametrize('kind',['provisional','final'])
def test_mature_timer_never_bypasses_receipt_binding(mode,kind):
    def mutate(t):
        if mode=='epoch':t['clock_epoch']='otherboot'
        elif mode=='phase':t['phase_id']='wrongphase'
        elif mode=='snapshot':t['knowledge_snapshot_id']='wrongsnapshot'
        elif mode=='parent_snapshot':t['parent_knowledge_snapshot_id']='wrongparent'
        else:t['checked_us']+=1;t['produced_us']+=1;t['received_us']={n:t['checked_us'] for n in AGENT_IDS}
    es,c,start,r=phase2_guard_case(kind=kind,mutation=mutate)
    x=run(es,c,cutoff_us=SERIAL_END)
    assert x.history[-2][2]==replace(x.history[-3][2],reason='PHASE_BINDING_MISMATCH')

@pytest.mark.parametrize('mode',['same_id_other_snapshot','repeat','wrongparent','selfparent'])
def test_rejected_analysis_start_does_not_reset_phase_clock(mode):
    es,c,start,_=phase2_guard_case(1)
    es=es[:-1];payload=dict(phase_id='phase3',snapshot_id='snap3',parent_snapshot_id='snap2')
    if mode=='same_id_other_snapshot':payload['phase_id']='phase2'
    elif mode=='repeat':payload.update(phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1')
    elif mode=='wrongparent':payload['parent_snapshot_id']='wrong'
    else:payload['snapshot_id']='snap2'
    es.append(event('analysis_start',start+2,**payload))
    x=run(es,c,cutoff_us=SERIAL_END);before=x.history[-3][2];after=x.history[-2][2]
    assert after.phase_start_us==start and after==replace(before,reason=after.reason)
    assert after.reason==('PHASE_ID_REUSED' if mode=='same_id_other_snapshot' else 'SNAPSHOT_SELF_PARENT' if mode=='selfparent' else 'ANALYSIS_ALREADY_STARTED')

@pytest.mark.parametrize('kind',['stop','rearm','reconcile','timeout','lease_expired','crash'])
def test_control_or_reconcile_never_restarts_phase_clock(kind):
    es,c,start,_=phase2_guard_case(1);es=es[:-1]
    payload={'generation':2} if kind=='stop' else {'fixture_id':'arm2','generation':2} if kind=='rearm' else {'fixture_id':'recon1'} if kind=='reconcile' else {}
    es.append(event(kind,start+2,**payload));x=run(es,c,cutoff_us=SERIAL_END)
    assert x.state.phase_start_us==start and x.state.start_us==START
    assert x.state.phase_id=='phase2' and len(x.state.intents)==1

@pytest.mark.parametrize('elapsed',[1,899999999,900000000])
def test_subsequent_analysis_complete_respects_own_start(elapsed):
    es,c,start,_=phase2_guard_case(elapsed);es[-1]=event('analysis_complete',start+elapsed)
    x=run(es,c,cutoff_us=SERIAL_END);s=x.history[-2][2]
    assert s.preparation=='PREPARING_NEXT' and s.phase_start_us==start
    assert s.reason==('PHASE_ANALYSIS_INCOMPLETE' if elapsed<PHASE_DURATION else 'OBSERVED')

@pytest.mark.parametrize('kind',['provisional','final'])
def test_completion_cannot_demote_completed_phase(kind):
    es,c,start,_=phase2_guard_case(kind=kind);es.append(event('analysis_complete',SECOND_READY+1))
    x=run(es,c,cutoff_us=SERIAL_END)
    assert x.history[-2][2]==replace(x.history[-3][2],reason='PHASE_ANALYSIS_INCOMPLETE')


def test_initial_mature_timer_still_requires_explicit_completion():
    r=receipt();es=base(r);es=[e for e in es if e['kind']!='analysis_complete']
    x=run(es,context(r));assert x.state.preparation=='INITIAL_ANALYSIS' and x.state.reason=='PREPARATION_NOT_READY'
    assert x.state.intents==() and x.state.phase_start_us==START


def test_phase3_has_own_timer_and_preserves_first_two_starts():
    es,c,*_=serial_fixture(3);x=run(es,c,cutoff_us=SERIAL_END)
    starts=[s for _,_,s in x.history if s.reason=='OBSERVED' and s.phase_id is not None]
    assert {s.phase_start_us for s in starts}=={START,SECOND_READY-PHASE_DURATION,READY+2*SERIAL_STEP-PHASE_DURATION}
    assert x.state.phase_start_us==READY+2*SERIAL_STEP-PHASE_DURATION and len(x.state.intents)==3


def test_second_phase_stale_receipt_still_blocks_reserve_after_guard():
    es,c,start,r=phase2_guard_case(kind='final')
    gate=dict(fixture_id='freshgate',account=ACCOUNT,receipt_digest=r.digest,generation=1)
    c=replace(c,gates=c.gates+(gate,))
    es.append(event('reserve',SECOND_READY+30000001,receipt_digest=r.digest,generation=1,gate_fixture='freshgate'))
    x=run(es,c,cutoff_us=SERIAL_END)
    assert x.state.reason=='RECEIPT_EXPIRED' and x.state.exposure=='NONE_FIXTURE' and len(x.state.intents)==1

@pytest.mark.parametrize('kind',['provisional','final'])
def test_missing_expected_receipt_not_supplied_by_mature_timer(kind):
    es,c,start,_=phase2_guard_case(kind=kind);es[-1]['payload']['receipt_digest']='missing'
    x=run(es,c,cutoff_us=SERIAL_END)
    assert x.history[-2][2]==replace(x.history[-3][2],reason='RECEIPT_NOT_EXPECTED')


def test_settlement_correction_reconcile_and_boundary_preserve_active_phase_timer():
    r=receipt();first=eco(r)
    changed=eco(r,(outcome(),outcome(revision_id='v2',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True)),'changed')
    rep=ad.replay_set(changed.bundles,expected_receipts=changed.expected_receipts,expected_terminals=changed.expected_terminals,outcomes=changed.outcomes,initial_weights=W)
    c=context(r,economics=(first,changed),inventories=(inventory(),inventory('after',us=READY+9)),reconciliations=(dict(fixture_id='clear',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after'),))
    es=opened(r)+[event('analysis_start',READY+5,phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1'),event('terminal_apply',READY+6,fixture_id='eco1',contract='contract1'),event('correction',READY+7,fixture_id='changed',contract='contract1'),event('reconcile',READY+9,fixture_id='clear')]
    x=run(es,c)
    assert all(s.phase_start_us==READY+5 and s.start_us==START for _,_,s in x.history[8:])
    assert x.state.exposure=='NONE_FIXTURE' and x.state.pending_materialization==()
    assert x.state.economic_replay.replay.weights==tuple((n,'0.973000000000') for n in AGENT_IDS)


def test_retained_serial_timing_invariants_are_not_ttl_extensions():
    es,c,rs,rows,bundles,terms=serial_fixture(3)
    for i,r in enumerate(rs):
        t=ad.revalidate(r)['inputs']['trusted'];when=READY+i*SERIAL_STEP
        assert t['checked_us']==t['produced_us']==when
        assert set(t['received_us'].values())=={when} and t['receipt_ttl_us']==30000000
        ex=ad.load_json(bundles[i].execution)
        assert ex['executed_us']==when+4 and ex['executed_utc_ms']==1001+i*900000
        assert t['validated_utc_ms']<=ex['executed_utc_ms']<terms[i]['original_terminal_utc_ms']
        assert rows[i]['provider_event_utc_ms']==terms[i]['original_terminal_utc_ms']
        assert rows[i]['applied_utc_ms']>=rows[i]['provider_event_utc_ms']
        assert terms[i]['original_terminal_utc_ms']==2000+i*900000
    for i in range(1,3):
        begin=next(e['us'] for e in es if e['kind']=='analysis_start' and e['payload']['phase_id']=='phase'+str(i+1))
        finish=next(e['us'] for e in es if e['kind']=='final' and e['payload']['receipt_digest']==rs[i].digest)
        assert finish-begin==PHASE_DURATION+1
    assert es[-1]['us']<SERIAL_END and all(es[i]['us']<=es[i+1]['us'] for i in range(len(es)-1))
