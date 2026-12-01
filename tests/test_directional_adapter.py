from copy import deepcopy
from dataclasses import replace, FrozenInstanceError
import json
import pytest
from engine.agents import directional_adapter as a
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.directional_scoreboard import FAMILY, ema_step

S = dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol='frxEURUSD',duration_s=900,decision_id='d1',signal_id='s1',horizon_id='h1',evidence_asof_ms=1000,weight_version='w1',config_version='c1',memory_version='m1')
W = tuple((name,'1.000000000000') for name in AGENT_IDS)
def inputs():
    records={n:dict(scope=dict(S),status='available',action='BUY',confidence=1,reason_code='buy') for n in AGENT_IDS}
    t=dict(scope=dict(S),eligible_symbols=['frxEURUSD'],weights=[list(x) for x in W],clock_epoch='fixture_boot1_us',received_us={n:1000000 for n in AGENT_IDS},checked_us=1000000,produced_us=1000000,validated_utc_ms=1000,receipt_ttl_us=30000000,phase=a.INITIAL,phase_id='phase1',parent_phase_id=None,knowledge_snapshot_id='snapshot1',parent_knowledge_snapshot_id=None,lineage=dict(provisional_digest=None,previous_contract=None,settlement_pin=None,initial_empty_pin='empty_account_fixture'),expected=dict(account='demo1',environment='demo',profile=FAMILY,currency='USD'),source_fixture=True,dependencies=[dict(id='candles',version='v1',cutoff_utc_ms=1000,pin='fixture_pin',publication_utc_ms=None,revision=None,source_ttl_verified=False)])
    return records,t
def frozen(records=None,t=None):
    r,tr=inputs()
    return a.freeze(r if records is None else records,trusted=tr if t is None else t)
def execution(r,**kw):
    d=dict(version=a.VERSION,account='demo1',environment='demo',profile=FAMILY,currency='USD',contract='contract1',direction='BUY',symbol='frxEURUSD',duration_s=900,receipt_digest=r.digest,confirmation='CONFIRMED_FIXTURE',buy_price='1',total_payout='1.8',clock_epoch='fixture_boot1_us',executed_us=1000001,executed_utc_ms=1001,execution_pin='execution_fixture',**a.FLAGS);d.update(kw);return d
def terminal(**kw):
    d=dict(version=a.VERSION,account='demo1',contract='contract1',original_terminal_utc_ms=901001,clock_epoch='unix_utc_ms_v1',ordering_pin='terminal_fixture',evidence_pin='e1',endpoint_pin='ep1',parser_version='parser1',fixture_finality=True,**a.FLAGS);d.update(kw);return d
def outcome(**kw):
    d=dict(account='demo1',contract='contract1',revision_id='v1',parent_revision_id=None,status='won',realized_profit='.8',fixture_finality=True,provider_event_utc_ms=901001,applied_utc_ms=901002,external_id='transport',kind='fixture',fixture_correction=False);d.update(kw);return d
def replay(b=None,r=None,term=None,rows=None,**kw):
    r=r or frozen();term=term or terminal();b=b or a.bundle(r,execution=execution(r),terminal=term)
    args=dict(expected_receipts=(r,),expected_terminals=(term,),outcomes=(outcome(realized_profit='0.8'),) if rows is None else rows,initial_weights=W);args.update(kw)
    return a.replay_set((b,),**args)

def test_roundtrip_and_provenance():
    r=frozen();p=a.revalidate(r);assert p['selection']['result']=='BUY';assert p['source_gate']=='FIXTURE_ONLY_NO_SOURCE_TTL_PROOF'
    assert a.Receipt(r.payload,r.digest)==r and frozen()==r
    result=replay(r=r);assert result.replay.canonical==( ('demo1','contract1','won'), )
    assert result.bundles[0].receipt==r
    assert dict(result.replay.counts)['directional_scored']==11
    for obj in (r,result,result.replay,result.bundles[0]):
        assert not obj.execution_allowed and not obj.purchase_gate and not obj.calibrated
    with pytest.raises(FrozenInstanceError):r.digest='changed'

def test_raw_mutation_isolation_and_digest_covers_inputs():
    raw,t=inputs();r=frozen(raw,t);raw[AGENT_IDS[0]]['action']='SELL';assert a.revalidate(r)['agents'][0]['action']=='BUY'
    for key,val in [('clock_epoch','other'),('validated_utc_ms',1001),('produced_us',999999)]:
        raw,t=inputs();t[key]=val;assert frozen(raw,t).digest!=r.digest
    raw,t=inputs();t['expected']['account']='other';assert frozen(raw,t).digest!=r.digest
    raw,t=inputs();t['dependencies'][0]['pin']='other';assert frozen(raw,t).digest!=r.digest

def test_forged_selection_and_flags():
    r=frozen();p=json.loads(r.payload);p['selection']['result']='SELL'
    fake=a._receipt(p)
    with pytest.raises(a.AdapterError):a.revalidate(fake)
    object.__setattr__(r,'execution_allowed',True)
    with pytest.raises(a.AdapterError):a.revalidate(r)

@pytest.mark.parametrize('key,value',[('account','other'),('environment','real'),('profile','other'),('currency','EUR'),('direction','SELL'),('duration_s',True),('receipt_digest','0'*64),('confirmation','SENDING'),('clock_epoch','restart'),('executed_us',999999),('executed_us',31000001),('executed_utc_ms',999),('buy_price','0'),('total_payout','NaN'),('execution_allowed',True)])
def test_execution_negative(key,value):
    r=frozen()
    with pytest.raises(a.AdapterError):a.bundle(r,execution=execution(r,**{key:value}))

@pytest.mark.parametrize('phase',[a.PENDING,'FINAL_FAKE'])
def test_phase_negative(phase):
    raw,t=inputs();t['phase']=phase;t['lineage']=dict(provisional_digest='a'*64,previous_contract='prev1',settlement_pin=None,initial_empty_pin=None)
    if phase=='FINAL_FAKE':
        with pytest.raises(a.AdapterError):frozen(raw,t)
    else:
        r=frozen(raw,t);assert a.revalidate(r)['selection']['result']=='BUY'
        with pytest.raises(a.AdapterError):a.bundle(r,execution=execution(r))

def test_final_and_initial_lineage():
    raw,t=inputs();t['phase']=a.FINAL;t['parent_knowledge_snapshot_id']='snapshot0';t['parent_phase_id']='phase0';t['lineage']=dict(provisional_digest='a'*64,previous_contract='prev1',settlement_pin='settled_fixture',initial_empty_pin=None)
    r=frozen(raw,t);a.bundle(r,execution=execution(r));assert a.revalidate(r)['inputs']['trusted']['lineage']==t['lineage']
    raw,t=inputs();t['lineage']['settlement_pin']='fabricated'
    with pytest.raises(a.AdapterError):frozen(raw,t)

@pytest.mark.parametrize('mode',['wait','tie','quorum','margin'])
def test_no_trade_never_binding(mode):
    raw,t=inputs()
    if mode=='wait':
        for v in raw.values():v.update(action='WAIT',reason_code='wait')
    elif mode=='tie':
        for i,v in enumerate(raw.values()):v.update(action='BUY' if i<5 else 'SELL',reason_code='buy' if i<5 else 'sell',confidence=0 if i==10 else 1)
        # Force exact BUY/SELL tie in original9 policy by zeroing one BUY.
        raw[AGENT_IDS[0]]['confidence']=0
    elif mode=='quorum':
        for n in AGENT_IDS[5:9]:raw[n]['confidence']=0
    else:
        for i,v in enumerate(raw.values()):v.update(action='BUY' if i<6 else 'SELL',reason_code='buy' if i<6 else 'sell',confidence=.85 if i<6 else 1)
    r=frozen(raw,t);assert a.revalidate(r)['selection']['result'] not in ('BUY','SELL')
    with pytest.raises(a.AdapterError):a.bundle(r,execution=execution(r))

@pytest.mark.parametrize('age,stale',[(30000000,False),(30000001,True),(29999999,False)])
def test_exact_microsecond_boundary(age,stale):
    raw,t=inputs();t.update(checked_us=age+1000000,produced_us=age+1000000)
    r=frozen(raw,t);p=a.revalidate(r);assert (p['agents'][0]['status']=='stale')==stale;assert p['agents'][0]['age_us']==age
    if stale:assert p['selection']['result']=='NO_TRADE_QUORUM'

def test_large_clock_precision_loss():
    raw,t=inputs();t.update(checked_us=2**53-1,produced_us=2**53-1);t['received_us']={n:2**53-1 for n in AGENT_IDS}
    with pytest.raises(a.AdapterError):frozen(raw,t)

class I(int):pass
class D(dict):pass
@pytest.mark.parametrize('confidence',[True,False,float('nan'),float('inf'),.30000000000000004,1e-7,I(1),'1'])
def test_confidence_negative(confidence):
    raw,t=inputs();raw[AGENT_IDS[0]]['confidence']=confidence
    with pytest.raises(a.AdapterError):frozen(raw,t)

@pytest.mark.parametrize('mutator',[lambda t:t.update(extra='x'),lambda t:t.update(clock_epoch=''),lambda t:t.update(checked_us=True),lambda t:t.update(receipt_ttl_us=30000001),lambda t:t.update(source_fixture=False),lambda t:t.update(dependencies=[]),lambda t:t['dependencies'][0].update(source_ttl_verified=True),lambda t:t['weights'][0].__setitem__(1,'1'),lambda t:t['expected'].update(environment='real')])
def test_trusted_negative(mutator):
    raw,t=inputs();mutator(t)
    with pytest.raises(a.AdapterError):frozen(raw,t)

@pytest.mark.parametrize('text',['{"x":1,"x":2}','{"x":NaN}','{"x":1.0}','['*1000+']'*1000,'"'+'é'*20000+'"'])
def test_json_negative(text):
    with pytest.raises(a.AdapterError):a.load_json(text)

def test_cycles_subclasses_and_bounds():
    cyc={};cyc['x']=cyc
    for obj in (cyc,D(x=1),{'x':I(1)}, {'x':[0]*4001}, {'x':[[[[[[[[[0]]]]]]]]]}):
        with pytest.raises(a.AdapterError):a._bound(obj)

@pytest.mark.parametrize('key,value',[('account','other'),('contract','other'),('original_terminal_utc_ms',True),('clock_epoch','boot1'),('fixture_finality',False),('original_terminal_utc_ms',1),('execution_allowed',True)])
def test_terminal_negative(key,value):
    r=frozen()
    with pytest.raises(a.AdapterError):a.bundle(r,execution=execution(r),terminal=terminal(**{key:value}))

def test_missing_or_unexpected_terminal():
    r=frozen();b=a.bundle(r,execution=execution(r))
    with pytest.raises(a.AdapterError):replay(b,r)
    b=a.bundle(r,execution=execution(r),terminal=terminal(ordering_pin='other'))
    with pytest.raises(a.AdapterError):replay(b,r)
    with pytest.raises(a.AdapterError):a.bundle(r,terminal=terminal())

def test_expected_account_and_receipt_independent():
    r=frozen();raw,t=inputs();t['expected']['account']='other';other=frozen(raw,t)
    b=a.bundle(other,execution=execution(other,account='other'),terminal=terminal(account='other'))
    with pytest.raises(a.AdapterError):replay(b,r)

@pytest.mark.parametrize('mode',['one_receipt_two_contracts','one_contract_two_receipts','one_decision_two_contracts'])
def test_set_uniqueness(mode):
    r=frozen();b=a.bundle(r,execution=execution(r),terminal=terminal());r2=r
    if mode!='one_receipt_two_contracts':
        raw,t=inputs();t['validated_utc_ms']=1001;r2=frozen(raw,t)
    contract='contract1' if mode=='one_contract_two_receipts' else 'contract2'
    term2=terminal(contract=contract)
    b2=a.bundle(r2,execution=execution(r2,contract=contract),terminal=term2)
    expected=(r,) if r==r2 else (r,r2)
    terms=(terminal(),) if contract=='contract1' else (terminal(),term2)
    with pytest.raises(a.AdapterError):a.replay_set((b,b2),expected_receipts=expected,expected_terminals=terms,outcomes=(),initial_weights=W)

def test_duplicate_identical_deduplicates_economic_sample():
    r=frozen();b=a.bundle(r,execution=execution(r),terminal=terminal())
    x=a.replay_set((b,b),expected_receipts=(r,),expected_terminals=(terminal(),),outcomes=(outcome(realized_profit='0.8'),),initial_weights=W)
    assert len(x.replay.samples)==11

def test_no_order_no_labels_and_no_injected_outcome():
    r=frozen();b=a.bundle(r);x=a.replay_set((b,),expected_receipts=(r,),expected_terminals=(),outcomes=(),initial_weights=W);assert x.replay.samples==()
    with pytest.raises(a.AdapterError):a.replay_set((b,),expected_receipts=(r,),expected_terminals=(),outcomes=(outcome(),),initial_weights=W)

@pytest.mark.parametrize('field',['votes','policy','receipt_digest','date_expiry','binding'])
def test_outcome_cannot_inject(field):
    row=outcome(realized_profit='0.8');row[field]='forged'
    with pytest.raises(a.AdapterError):replay(rows=(row,))

@pytest.mark.parametrize('fallback',['zero','absent','stale'])
def test_extra_pair_fallback(fallback):
    raw,t=inputs()
    if fallback=='zero':raw[AGENT_IDS[9]]['confidence']=0
    elif fallback=='absent':raw.pop(AGENT_IDS[9]);t['received_us'].pop(AGENT_IDS[9])
    else:t['received_us'][AGENT_IDS[9]]=0;t.update(checked_us=30000001,produced_us=30000001);t['received_us'].update({n:30000001 for n in AGENT_IDS if n!=AGENT_IDS[9]})
    r=frozen(raw,t);p=a.revalidate(r);assert p['selection']['removed_extras']==list(AGENT_IDS[9:])
    e=execution(r,executed_us=t['checked_us']+1);b=a.bundle(r,execution=e,terminal=terminal());x=replay(b,r)
    assert all(s.correct is None for s in x.replay.samples[9:])
    assert x.replay.samples[10].reason=='removed_from_policy'

def test_actions_absences_and_wait_credit_preserved():
    raw,t=inputs();raw[AGENT_IDS[0]].update(action='WAIT',reason_code='wait');raw[AGENT_IDS[1]].update(status='unavailable',action=None,confidence=None,reason_code='timeout');raw[AGENT_IDS[2]]['confidence']=0
    r=frozen(raw,t);x=replay(r=r,rows=(outcome(status='lost',realized_profit='-1'),));samples=x.replay.samples
    assert samples[0].metric=='wait_avoidance' and samples[0].correct is True
    assert samples[1].reason=='unavailable' and samples[2].reason=='confidence_zero'
    assert samples[3].correct is False

def test_correction_replaces_only_outcome_current_weight():
    r=frozen();b=a.bundle(r,execution=execution(r),terminal=terminal())
    win=outcome(realized_profit='0.8');loss=outcome(revision_id='v2',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True)
    w=tuple((n,'0.500000000000') for n in AGENT_IDS)
    x=replay(b,r,rows=(loss,win),initial_weights=w)
    assert x.bundles[0]==b and x.replay.weights[0][1]==ema_step('0.500000000000',False)
    assert len(x.replay.samples)==11
    assert x==replay(b,r,rows=(win,loss),initial_weights=w)
    loss['fixture_correction']=False
    with pytest.raises(a.AdapterError):replay(b,r,rows=(win,loss))

def test_restart_no_durability_claim_and_complete_set():
    r=frozen();rr=a.Receipt(r.payload,r.digest);assert a.revalidate(rr)==a.revalidate(r)
    with pytest.raises(a.AdapterError):replay(expected_receipts=())
    with pytest.raises(a.AdapterError):a.replay_set(tuple([a.bundle(r)]*101),expected_receipts=(r,),expected_terminals=(),outcomes=(),initial_weights=W)

def test_bundle_tamper_public_revalidation():
    r=frozen();b=a.bundle(r,execution=execution(r),terminal=terminal());e=json.loads(b.execution);e['direction']='SELL';bad=replace(b,execution=json.dumps(e))
    with pytest.raises(a.AdapterError):replay(bad,r)
    object.__setattr__(b,'purchase_gate',True)
    with pytest.raises(a.AdapterError):replay(b,r)


def test_conflicting_execution_same_contract_rejected():
    r=frozen();b=a.bundle(r,execution=execution(r),terminal=terminal());b2=a.bundle(r,execution=execution(r,buy_price='2'),terminal=terminal())
    with pytest.raises(a.AdapterError):a.replay_set((b,b2),expected_receipts=(r,),expected_terminals=(terminal(),),outcomes=(),initial_weights=W)

@pytest.mark.parametrize('field,value',[('cutoff_utc_ms',1001),('publication_utc_ms',1001)])
def test_cutoff_and_publication_fences(field,value):
    raw,t=inputs();t['dependencies'][0][field]=value
    with pytest.raises(a.AdapterError):frozen(raw,t)

def test_canonical_scores18():
    p=a.revalidate(frozen());assert dict(p['selection']['scores'])['BUY']=='11.000000000000000000'

def test_unhashable_outcome_or_expected_terminal_rejected():
    with pytest.raises(a.AdapterError):replay(rows=(outcome(account=[]),))
    with pytest.raises(a.AdapterError):replay(expected_terminals=(terminal(account=[]),))


@pytest.mark.parametrize('field',['signal_id','horizon_id','memory_version','config_version','weight_version'])
def test_decision_primary_uniqueness_across_scope_versions(field):
    r=frozen();raw,t=inputs();t['scope'][field]='different'
    for record in raw.values():record['scope'][field]='different'
    r2=frozen(raw,t);term2=terminal(contract='contract2')
    b=a.bundle(r,execution=execution(r),terminal=terminal());b2=a.bundle(r2,execution=execution(r2,contract='contract2'),terminal=term2)
    with pytest.raises(a.AdapterError):a.replay_set((b,b2),expected_receipts=(r,r2),expected_terminals=(terminal(),term2),outcomes=(),initial_weights=W)

@pytest.mark.parametrize('field,value',[('scope',{}),('eligible_symbols',[{}]),('eligible_symbols',[True]),('eligible_symbols','frxEURUSD'),('scope',[]),('parent_knowledge_snapshot_id','snapshot1')])
def test_public_boundaries_fixed_error(field,value):
    raw,t=inputs();t[field]=value
    with pytest.raises(a.AdapterError):frozen(raw,t)

def test_future_evidence_asof_rejected():
    raw,t=inputs();t['scope']['evidence_asof_ms']=999999999
    for r in raw.values():r['scope']['evidence_asof_ms']=999999999
    with pytest.raises(a.AdapterError):frozen(raw,t)

@pytest.mark.parametrize('entry',[lambda:a.load_json(None),lambda:a.freeze(None,trusted=None),lambda:a.revalidate(None),lambda:a.bundle(None),lambda:a.replay_set(None,expected_receipts=(),expected_terminals=(),outcomes=(),initial_weights=W)])
def test_public_entrypoints_normalize(entry):
    with pytest.raises(a.AdapterError):entry()

def test_phase_and_snapshot_ids_frozen_in_hash():
    raw,t=inputs();r=frozen(raw,t);t['phase_id']='phase2';assert frozen(raw,t).digest!=r.digest
    raw,t=inputs();t['knowledge_snapshot_id']='snapshot2';assert frozen(raw,t).digest!=r.digest
    raw,t=inputs();t['phase']=a.FINAL;t['lineage']=dict(provisional_digest='a'*64,previous_contract='prev1',settlement_pin='settled',initial_empty_pin=None)
    with pytest.raises(a.AdapterError):frozen(raw,t)


def test_signed_zero_canonical_semantics_and_extra_fallback():
    receipts=[]
    for zero in (0,0.0,-0.0):
        raw,t=inputs();raw[AGENT_IDS[9]]['confidence']=zero;receipts.append(frozen(raw,t))
    assert receipts[0]==receipts[1]==receipts[2]
    assert [AGENT_IDS[9],'EXTRA_ZERO_CONFIDENCE'] in a.revalidate(receipts[0])['selection']['fallback_reasons']
    raw,t=inputs();raw[AGENT_IDS[9]]['confidence']=-.000001
    with pytest.raises(a.AdapterError):frozen(raw,t)
