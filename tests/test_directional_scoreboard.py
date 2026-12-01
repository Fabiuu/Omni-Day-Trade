from dataclasses import replace, FrozenInstanceError
from decimal import Decimal, localcontext, ROUND_DOWN
import itertools
import pytest
from engine.agents import directional_scoreboard as d
from engine.agents.directional_contract import AGENT_IDS

W = tuple((a, '1.000000000000') for a in AGENT_IDS)

def binding(contract='c1', direction='BUY', time=10, **kw):
    ps = tuple(d.Participant(a, 'BUY', 1) for a in AGENT_IDS)
    b = d.Binding('demo1', contract, 'decision'+contract, 'signal', 'horizon', 'frxEURUSD', direction, time, ps, 'w1', 'sha256-fixture-pin', 'fixture-endpoint', 'fixture-parser')
    return replace(b, **kw)

def event(b, **kw):
    return replace(d.Event(b, 'r0', None, 'won', '1', True, 11, 12), **kw)

def run(es, bs=None, w=W):
    if bs is None:
        bs = tuple(dict(((e.binding.account,e.binding.contract),e.binding) for e in es).values())
    return d.replay(tuple(es), expected_bindings=tuple(bs), initial_weights=w)

def test_direction_explicit_loss_and_counterfactual():
    b=binding(); e=event(b,status='lost',realized_profit='-1')
    r=run([e]); assert dict(r.weights)['favor']=='0.973000000000'
    assert r.samples[0].correct is False
    b=replace(b,executed_direction='SELL');r=run([replace(e,binding=b)])
    assert r.samples[0].reason=='unverified_counterfactual'
    assert dict(r.weights)['favor']=='1.000000000000'
    b=replace(b,participants=tuple(replace(p,action='SELL') for p in b.participants))
    assert run([replace(e,binding=b)]).samples[0].correct is False

@pytest.mark.parametrize('status,profit,correct',[('won','1',False),('lost','-1',True)])
def test_wait_separate(status,profit,correct):
    b=binding();b=replace(b,participants=tuple(replace(p,action='WAIT') for p in b.participants))
    r=run([event(b,status=status,realized_profit=profit)])
    assert r.samples[0].metric=='wait_avoidance' and r.samples[0].correct is correct
    assert dict(r.counts)['directional_scored']==0

@pytest.mark.parametrize('status,profit,finality', [('open','-1',False),('expired','-1',False),('sold','-1',True),('cancelled','1',True),('cancelled','-1',True),('cancelled','0',True),('refund','1',True),('void','0',True),('zero','0',True)])
def test_nonscorable(status,profit,finality):
    r=run([event(binding(),status=status,realized_profit=profit,authenticated_finality=finality)])
    assert all(s.correct is None for s in r.samples)
    assert r.weights==W and r.execution_allowed is False and r.purchase_gate is False and r.calibrated is False

@pytest.mark.parametrize('kw',[{'realized_profit':None},{'realized_profit':'0'},{'realized_profit':'-1'},{'authenticated_finality':False}])
def test_unverified_or_contradictory_won(kw):
    with pytest.raises(d.ScoreboardError):run([event(binding(),**kw)])

@pytest.mark.parametrize('value',['NaN','Infinity','1e1000000','0.'+'0'*100+'1',True,1.0,'-0.1','1.0000000000001'])
def test_weight_rejection(value):
    w=((AGENT_IDS[0],value),)+W[1:]
    with pytest.raises(d.ScoreboardError):run([],w=w)

@pytest.mark.parametrize('value',[True,False,float('nan'),float('inf'),-.1,1.1,1e-7,.30000000000000004,'0.5',Decimal('.5')])
def test_confidence_rejection(value):
    b=binding(); b=replace(b,participants=(replace(b.participants[0],confidence=value),)+b.participants[1:])
    with pytest.raises(d.ScoreboardError):run([event(b)])

@pytest.mark.parametrize('value',[0,-0.0,1,1e-6,.3])
def test_confidence_grid_and_zero(value):
    b=binding();b=replace(b,participants=(replace(b.participants[0],confidence=value),)+b.participants[1:])
    r=run([event(b)]);assert (r.samples[0].correct is None)==(value==0)

@pytest.mark.parametrize('field,value',[('account','other'),('contract','c2'),('decision','other'),('symbol','frxUSDJPY'),('profile','other'),('executed_direction','SELL'),('evidence_pin','other'),('parser_version','other')])
def test_binding_mismatch(field,value):
    b=binding();bad=replace(b,**{field:value})
    with pytest.raises(d.ScoreboardError):run([event(bad)],bs=[b])

def test_no_execution_and_absence():
    b=binding(executed=False);r=run([event(b)])
    assert all(s.reason=='no_executed_contract' for s in r.samples)
    b=binding();ps=list(b.participants)
    ps[0]=replace(ps[0],status='unavailable',action=None,confidence=None)
    ps[1]=replace(ps[1],fresh=False)
    ps[2]=replace(ps[2],confidence=0)
    b=replace(b,participants=tuple(ps));r=run([event(b)])
    assert [s.reason for s in r.samples[:3]]==['unavailable','stale','confidence_zero']

def test_extra_zero_requires_both_removed():
    b=binding();ps=list(b.participants);ps[9]=replace(ps[9],confidence=0)
    with pytest.raises(d.ScoreboardError):run([event(replace(b,participants=tuple(ps)))])
    for i in (9,10):ps[i]=replace(ps[i],in_policy=False)
    r=run([event(replace(b,participants=tuple(ps)))])
    assert all(s.reason=='removed_from_policy' for s in r.samples[9:])

@pytest.mark.parametrize('changes',[{'action':False},{'agent_id':'unknown'},{'fresh':1},{'in_policy':1},{'status':'whatever'}])
def test_participant_structural(changes):
    b=binding();b=replace(b,participants=(replace(b.participants[0],**changes),)+b.participants[1:])
    with pytest.raises(d.ScoreboardError):run([event(b)])

def test_canonical_correction_no_double_sample_arrival_convergence():
    a=binding('a',time=10);b=binding('b',time=20)
    original=event(a)
    correction=event(a,revision_id='r1',parent_revision_id='r0',authenticated_correction=True,status='lost',realized_profit='-1',provider_event_time=100,applied_time=100)
    later=event(b)
    hashes=set()
    for history in itertools.permutations([original,correction,later]):
        r=run(history); hashes.add(r.version_hash)
        assert len(r.samples)==22 and len(r.canonical)==2
        assert dict(r.weights)['favor']==d.ema_step(d.ema_step('1',False),True)
    assert len(hashes)==1

@pytest.mark.parametrize('mode',['unknown','fork','cycle','immutable'])
def test_parent_conflicts(mode):
    b=binding();o=event(b);c=event(b,revision_id='r1',parent_revision_id='r0',authenticated_correction=True,status='lost',realized_profit='-1')
    es=[o,c]
    if mode=='unknown':es=[c]
    if mode=='fork':es.append(replace(c,revision_id='r2'))
    if mode=='cycle':es=[replace(o,parent_revision_id='r1'),c]
    if mode=='immutable':es=[o,replace(c,binding=replace(b,original_terminal_time=9))]
    with pytest.raises(d.ScoreboardError):run(es,bs=[b])

def test_duplicate_transport_or_revision_ids_do_not_double_count():
    b=binding();e=event(b)
    r=run([e,replace(e,external_id='new',kind='new',applied_time=999,provider_event_time=998)])
    assert r.version_hash==run([e]).version_hash and len(r.samples)==11
    r=run([e,replace(e,revision_id='new',realized_profit='1.00')])
    assert len(r.samples)==11 and r.version_hash==run([e]).version_hash
    with pytest.raises(d.ScoreboardError):run([e,replace(e,status='lost',realized_profit='-1')])

def test_long_sequence_restart_replay_and_context_isolation():
    sequence=[i%3==0 for i in range(400)]
    before=Decimal('1');expected=[]
    with localcontext(d.CTX):
        for correct in sequence:
            raw=Decimal('.97')*before+Decimal('.03')*(Decimal('1') if correct else Decimal('.1'))
            before=max(Decimal('.1'),min(Decimal('1'),raw)).quantize(d.Q)
            expected.append(format(before,'f'))
    w='1'
    with localcontext() as ctx:
        ctx.prec=6;ctx.rounding=ROUND_DOWN
        for i,label in enumerate(sequence):
            w=d.ema_step(w,label);assert w==expected[i]
        assert ctx.prec==6 and ctx.rounding==ROUND_DOWN
    for cut in range(len(sequence)):
        w='1'
        for label in sequence[:cut]:w=d.ema_step(w,label)
        serialized=str(w)
        for label in sequence[cut:]:serialized=d.ema_step(serialized,label)
        assert serialized==expected[-1]

def test_half_even_boundaries_floor_cap():
    # current12-digit weight ends50 -> next raw ends...5 at13th place.
    assert d.ema_step('0.100000000050',False)=='0.100000000048'
    assert d.ema_step('0.100000000150',False)=='0.100000000146'
    assert d.ema_step('0.100000000000',False)=='0.100000000000'
    assert d.ema_step('1',True)=='1.000000000000'

def test_input_immutability_and_invalid_structures():
    b=binding();e=event(b);es=(e,);r=run(es)
    assert es==(e,)
    with pytest.raises(FrozenInstanceError):r.calibrated=True
    with pytest.raises(d.ScoreboardError):d.replay([e],expected_bindings=(b,),initial_weights=W)
    with pytest.raises(d.ScoreboardError):run(es,bs=[b,b])
    bad=replace(b,participants=(b.participants[0],)*11)
    with pytest.raises(d.ScoreboardError):run([event(bad)])
    with pytest.raises(d.ScoreboardError):run([event(replace(b,contract=None))])

@pytest.mark.parametrize('status',['open','expired','sold','cancelled','refund','void','zero'])
def test_unverified_successor_cannot_erase_terminal(status):
    b=binding();o=event(b,status='lost',realized_profit='-1')
    c=event(b,revision_id='r1',parent_revision_id='r0',status=status,realized_profit=None,authenticated_finality=False)
    for history in [(o,c),(c,o)]:
        with pytest.raises(d.ScoreboardError,match='unverified_successor'):run(history)
    assert dict(run([o]).weights)['favor']=='0.973000000000'

@pytest.mark.parametrize('status',['open','expired'])
def test_provisional_successor_even_claimed_authenticated_is_not_terminal_correction(status):
    b=binding();o=event(b);c=event(b,revision_id='r1',parent_revision_id='r0',authenticated_correction=True,status=status,realized_profit=None)
    with pytest.raises(d.ScoreboardError,match='unverified_successor'):run([c,o])

def test_authenticated_cancel_correction_is_unscored_not_new_label():
    b=binding();o=event(b,status='lost',realized_profit='-1')
    c=event(b,revision_id='r1',parent_revision_id='r0',authenticated_correction=True,status='cancelled',realized_profit='0')
    r=run([c,o]);assert len(r.canonical)==1 and r.weights==W
    assert all(s.correct is None for s in r.samples)

class IntSubclass(int):pass

@pytest.mark.parametrize('value',[10**5000,True,IntSubclass(1)],ids=['giant','bool','subclass'])
def test_confidence_bound_before_conversion_fixed_code(value):
    with pytest.raises(d.ScoreboardError,match='^invalid_confidence$'):d._confidence(value)

def test_policy_cannot_drop_original_or_healthy_extras_after_result():
    b=binding();ps=list(b.participants);ps[0]=replace(ps[0],in_policy=False)
    with pytest.raises(d.ScoreboardError,match='original_policy_mismatch'):run([event(replace(b,participants=tuple(ps)))])
    ps=list(b.participants)
    for i in (9,10):ps[i]=replace(ps[i],in_policy=False)
    with pytest.raises(d.ScoreboardError,match='extra_policy_mismatch'):run([event(replace(b,participants=tuple(ps)))])

def test_effective_configuration_and_fallback_counters():
    b=binding();ps=list(b.participants);ps[9]=replace(ps[9],confidence=0)
    for i in (9,10):ps[i]=replace(ps[i],in_policy=False)
    r=run([event(replace(b,participants=tuple(ps)))]);c=dict(r.counts)
    assert c['configured_universe']==11 and c['configured_effective']==9 and c['fallback_contracts']==1
    assert c['fallback:confidence_zero']==1

@pytest.mark.parametrize('value',['','a'*129,'a@b','a b'])
def test_identity_boundaries(value):
    b=binding(contract=value)
    with pytest.raises(d.ScoreboardError):run([event(b)])

@pytest.mark.parametrize('value',[-1,2**53+1,True])
def test_order_boundaries(value):
    with pytest.raises(d.ScoreboardError):run([event(binding(time=value))])

@pytest.mark.parametrize('value',['frxEUREUR','frxeurusd','frxEURUS'])
def test_symbol_boundaries(value):
    with pytest.raises(d.ScoreboardError):run([event(binding(symbol=value))])

def test_multistep_correction_and_bounds():
    b=binding();o=event(b)
    c=event(b,revision_id='r1',parent_revision_id='r0',authenticated_correction=True,status='lost',realized_profit='-1')
    c2=replace(c,revision_id='r2',parent_revision_id='r1',status='won',realized_profit='2')
    for history in itertools.permutations([o,c,c2]):
        r=run(history);assert len(r.canonical)==1 and r.weights==W
    with pytest.raises(d.ScoreboardError):run([o]*10001)
    with pytest.raises(d.ScoreboardError):run([o],bs=[b]*10001)
    with pytest.raises(d.ScoreboardError):run([replace(o,realized_profit='1.0000000000001')])
    assert d._confidence(.999999)==Decimal('.999999')
    assert d.ema_step('0.100000000001',False)=='0.100000000001'
    assert d.ema_step('0.999999999999',True)=='0.999999999999'


def test_initial_weight_serialization_canonical_for_hash():
    b=binding();e=event(b)
    short=tuple((a,'1') for a in AGENT_IDS)
    assert run([e],w=short).version_hash==run([e],w=W).version_hash
