"""Fixed offline clocks and facts only. No live freshness or UI proof."""
import copy
from decimal import localcontext
import pytest
from engine.bridge import agent_view as av, panel_snapshot as ps, panel_display_age as p

def anchor(elapsed=0,transit=0,epoch='rx1',received=1000000):
    return dict(expected_epoch=epoch,observed_epoch=epoch,received_us=received,asof_us=received+elapsed,transit_upper_us=transit)

def panel(age=0,agent_age=0,status='voted'):
    view=av.build_agent_view({'favor':dict(status='voted',vote=True,confidence=.7,observed_mono=0,reason_code='approve')},now_mono=agent_age)
    if status=='stale':view['agents'][0].update(status='stale',age=31,vote=None,confidence=None,reason_code='unknown')
    snapshot=dict(boot_id='boot_test',seq=1,acq_age_s=age,engine_state='RUNNING',mode='DEMO',services={'ws_connected':True},pc={},usage={},demo_entries=[],errors=[],stop=dict(state='STOPPED_LOCAL',epoch=2,pending=True))
    return ps.build_panel_snapshot(snapshot,view)

def project(source=None,s=None,v=None):
    return p.project_display(source if source is not None else panel(),s,v)

def agent(output):return output['display']['agents'][0]
def snap(output):return output['display']['snapshot']

def test_normal_closed_output_flags_and_history():
    source=panel();output=project(source,anchor(),anchor())
    assert p.validate_panel_display_age(output) is None
    assert set(output)=={'v','original_panel','display',*p.FLAGS}
    assert set(snap(output))==p.SNAP_KEYS and set(agent(output))==p.AGENT_KEYS
    assert all(output[k] is v for k,v in p.FLAGS.items())
    assert snap(output)['status']==p.S_WITHIN and snap(output)['current_engine_state']=='RUNNING'
    assert agent(output)['current_vote'] is True and agent(output)['current_confidence']==.7
    assert output['original_panel']==source and output['original_panel']['snapshot']['stop']['pending'] is True
    assert set(output['display'])=={'snapshot','agents'}

@pytest.mark.parametrize('age',[1e-60,5e-324])
@pytest.mark.parametrize('transit',[0,None])
def test_positive_submicro_age_plus30_is_exactly_stale(age,transit):
    source=panel(age=age)
    with localcontext() as context:
        context.prec=2
        output=project(source,anchor(30000000,transit),anchor())
    assert snap(output)['status']==p.S_STALE
    assert snap(output)['age_lower_s']=='30'
    assert snap(output)['age_upper_s']==('30.000001' if transit==0 else None)
    assert agent(output)['status']==p.S_STALE and agent(output)['current_vote'] is None
    assert p.validate_panel_display_age(output) is None

@pytest.mark.parametrize('elapsed,transit,expected',[(30000000,0,p.S_WITHIN),(30000001,0,p.S_STALE),(0,30000000,p.S_WITHIN),(0,30000001,p.S_UNKNOWN),(30000000,None,p.S_UNKNOWN),(30000001,None,p.S_STALE),(0,None,p.S_UNKNOWN)])
def test_lower_upper_thresholds_and_unknown_transit(elapsed,transit,expected):
    output=project(panel(),anchor(elapsed,transit),anchor())
    assert snap(output)['status']==expected
    assert snap(output)['current_engine_state']==('RUNNING' if expected==p.S_WITHIN else 'UNKNOWN')
    assert agent(output)['status']==expected
    assert p.validate_panel_display_age(output) is None


def test_separate_anchors_not_subtracted_or_reused():
    source=panel(age=1,agent_age=5)
    output=project(source,anchor(2000000,1000000,epoch='rxsnapshot',received=200),anchor(3000000,2000000,epoch='rxview',received=100000000))
    assert snap(output)['age_lower_s']=='3' and snap(output)['age_upper_s']=='4'
    assert agent(output)['age_lower_s']=='8' and agent(output)['age_upper_s']=='10'
    assert output['original_panel']==source


def test_no_anchor_unknown_not_zero_original_stale_not_revived():
    output=project(panel(status='stale'))
    assert snap(output)['status']==p.S_UNKNOWN and snap(output)['age_lower_s'] is None
    assert agent(output)['status']==p.S_STALE and agent(output)['age_lower_s'] is None and agent(output)['age_upper_s'] is None
    assert output['display']['agents'][1]['status']==p.S_MISSING
    assert p.validate_panel_display_age(output) is None


def test_stale_global_and_missing_precedence():
    output=project(panel(),anchor(30000001),anchor())
    assert agent(output)['status']==p.S_STALE and agent(output)['age_lower_s']=='0'
    assert output['display']['agents'][1]['status']==p.S_MISSING
    assert output['display']['agents'][1]['current_status']=='unavailable'


def test_old_agent_stale_over_global_unknown_and_no_revival():
    source=panel(status='stale')
    for a in (None,anchor(),anchor(1,0)):
        output=project(source,None,a)
        assert agent(output)['status']==p.S_STALE and agent(output)['current_confidence'] is None


def test_permuted_source_display_fixed_order_history_preserved():
    source=panel();source['agent_view']['agents'].reverse()
    assert ps.validate_panel_snapshot(source) is None
    output=project(source,anchor(),anchor())
    assert [a['id'] for a in output['display']['agents']]==list(av.AGENT_IDS)
    assert output['original_panel']['agent_view']['agents']==source['agent_view']['agents']


def test_unknown_global_masks_otherwise_fresh_view():
    output=project(panel(),None,anchor())
    assert agent(output)['status']==p.S_UNKNOWN and agent(output)['age_upper_s']=='0'
    assert agent(output)['current_status']=='unavailable' and agent(output)['current_vote'] is None


def test_idempotence_age_forward_and_no_reprojection():
    source=panel();one=project(source,anchor(1),anchor(1));same=project(source,anchor(1),anchor(1))
    two=project(source,anchor(2),anchor(2))
    assert one==same and snap(one)['age_lower_s']=='0.000001' and snap(two)['age_lower_s']=='0.000002'
    with pytest.raises(p.DisplayError):project(one,anchor(),anchor())
    source['snapshot']['seq']=2;assert one['original_panel']['snapshot']['seq']==1
    one['original_panel']['snapshot']['services']['ws_connected']=False;assert source['snapshot']['services']['ws_connected'] is True

class I(int):pass
class F(float):pass
class D(dict):pass
class S(str):pass

@pytest.mark.parametrize('key,value',[
    ('received_us',True),('received_us',I(1)),('received_us',1.0),('received_us',-1),('asof_us',0),('asof_us',2**53+1),('transit_upper_us',False),('transit_upper_us',F(1)),('transit_upper_us',-1),('transit_upper_us',float('nan')),('expected_epoch','é'),('observed_epoch','other'),('expected_epoch',S('rx1')),('expected_epoch','x\n'),('expected_epoch','x'*65),('extra',1),
])
def test_clock_negative_closed_types_codes(key,value):
    a=anchor();a[key]=value
    with pytest.raises(p.DisplayError,match='^INVALID_CLOCK$'):project(panel(),a,anchor())
    with pytest.raises(p.DisplayError,match='^INVALID_CLOCK$'):project(panel(),anchor(),a)

@pytest.mark.parametrize('value',[D(anchor()),[],True,1,'anchor'])
def test_anchor_type_rejected(value):
    with pytest.raises(p.DisplayError,match='^INVALID_CLOCK$'):project(panel(),value,None)

@pytest.mark.parametrize('field,value',[('acq_age_s',True),('acq_age_s',F(1)),('acq_age_s',float('nan')),('acq_age_s',float('inf')),('acq_age_s',-1),('acq_age_s',10**100),('extra','secret')])
def test_original_bad_even_globally_stale(field,value):
    source=panel();source['snapshot'][field]=value
    with pytest.raises(p.DisplayError):project(source,anchor(99999999),anchor())


def test_derived_age_overflow_rejected_not_clamped():
    with pytest.raises(p.DisplayError,match='LIMIT_EXCEEDED'):project(panel(age=10**12),anchor(1),anchor())
    with pytest.raises(p.DisplayError,match='LIMIT_EXCEEDED'):project(panel(age=10**12),anchor(0,1),anchor())


def test_cycle_tuple_nonstring_and_nested_subclass_rejected():
    for mode in ('cycle','tuple','key','subclass'):
        source=panel()
        if mode=='cycle':source['snapshot']['errors'].append(source)
        elif mode=='tuple':source['agent_view']['agents']=tuple(source['agent_view']['agents'])
        elif mode=='key':source['snapshot']['services'][1]=False
        else:source['snapshot']['services']=D(source['snapshot']['services'])
        with pytest.raises(p.DisplayError):project(source,anchor(),anchor())

@pytest.mark.parametrize('path,value',[
    (('display_only',),False),(('display_only',),1),(('read_only',),False),(('actions_enabled',),True),(('execution_allowed',),True),(('purchase_gate',),True),(('calibrated',),True),(('v',),'unknown'),(('v',),S(p.VERSION)),(('extra',),1),
    (('original_panel','snapshot','mode'),'REAL'),(('original_panel','snapshot','extra'),'private'),
    (('display','snapshot','current_engine_state'),'STOPPED'),(('display','snapshot','status'),'ONLINE'),(('display','snapshot','age_lower_s'),'-1'),(('display','snapshot','age_upper_s'),'NaN'),(('display','snapshot','age_upper_s'),'0.0000001'),(('display','snapshot','age_upper_s'),'00'),(('display','snapshot','extra'),1),
    (('display','agents',0,'current_status'),'bogus'),(('display','agents',0,'current_vote'),False),(('display','agents',0,'current_confidence'),True),(('display','agents',0,'current_reason_code'),'private'),(('display','agents',0,'age_lower_s'),True),(('display','agents',0,'status'),'UNAVAILABLE'),(('display','agents',0,'id'),'contra'),(('display','agents',1,'current_vote'),True),
])
def test_closed_output_negative_fields(path,value):
    output=project(panel(),anchor(),anchor());target=output
    for key in path[:-1]:target=target[key]
    target[path[-1]]=value
    assert p.validate_panel_display_age(output) is not None


def test_output_global_stale_cannot_smuggle_votes():
    output=project(panel(),anchor(30000001),anchor())
    agent(output).update(status=p.S_WITHIN,current_status='voted',current_vote=True,current_confidence=.7,current_reason_code='approve')
    assert p.validate_panel_display_age(output) is not None


def test_output_unknown_never_current_and_unavailable_bounds():
    output=project(panel());agent(output)['current_status']='stale'
    assert p.validate_panel_display_age(output) is not None
    output=project(panel());output['display']['agents'][1]['age_lower_s']='0'
    assert p.validate_panel_display_age(output) is not None


def test_output_bytes_depth_nodes_and_types_bound():
    for mutate in (lambda o:o.update(extra='é'*40000),lambda o:o.update(extra=10**10000),lambda o:o.update(extra=()),lambda o:o.update(extra=float('nan'))):
        output=project(panel());mutate(output);assert p.validate_panel_display_age(output) is not None
    output=project(panel());output['display']['agents']=D({})
    assert p.validate_panel_display_age(output) is not None


def test_validator_source_submicro_cannot_be_rounded_down_to_fresh():
    output=project(panel(age=1e-60),anchor(),anchor())
    snap(output)['age_upper_s']='0'
    assert p.validate_panel_display_age(output) is not None


def test_stale_snapshot_cannot_have_zero_or_missing_lower():
    for value in ('0',None):
        output=project(panel(),anchor(30000001),anchor());snap(output)['age_lower_s']=value
        assert p.validate_panel_display_age(output) is not None


def test_stale_status_ageless_original_valid_and_closed():
    output=project(panel(status='stale'),None,None)
    assert agent(output)['status']==p.S_STALE
    assert p.validate_panel_display_age(output) is None
    agent(output)['status']=p.S_UNKNOWN
    assert p.validate_panel_display_age(output) is not None


def test_display_age_strings_outward_not_nearest():
    output=project(panel(age=.0000001),anchor(),anchor())
    assert snap(output)['age_lower_s']=='0' and snap(output)['age_upper_s']=='0.000001'
    output=project(panel(age=.0000011),anchor(),anchor())
    assert snap(output)['age_lower_s']=='0.000001' and snap(output)['age_upper_s']=='0.000002'
