import copy,json
import pytest
from engine.bridge import agent_view as av, telemetry

def record(**kw):
    value=dict(status='voted',vote=True,confidence=.7,observed_mono=99,reason_code='approve');value.update(kw);return value

def test_nine_missing_are_honestly_unavailable():
    view=av.build_agent_view({},now_mono=100)
    assert av.validate_agent_view(view) is None
    assert [a['id'] for a in view['agents']]==list(av.AGENT_IDS)
    assert all(a['status']=='unavailable' and a['vote'] is a['confidence'] is a['age'] is None for a in view['agents'])
    assert len(json.dumps(view).encode())<=4096

def test_names_fixed_complete():
    assert list(av.DISPLAY_NAMES.values())==['Hikari','Yami','Kairo','Raiden','Fumi','Tokei','Azathoth','Atlas','Fogueira']
    with pytest.raises(TypeError):av.DISPLAY_NAMES['favor']='Other'

def test_fresh_all_nine_and_false_contra_is_not_inverted():
    inputs={name:record(vote=False,reason_code='reject') for name in av.AGENT_IDS}
    view=av.build_agent_view(inputs,now_mono=100)
    assert av.validate_agent_view(view) is None
    assert all(a['vote'] is False and a['reason_code']=='reject' and a['age']==1 for a in view['agents'])

def test_stale_cannot_claim_current_or_hide_invalid_original():
    view=av.build_agent_view({'favor':record(observed_mono=1)},now_mono=100)
    assert view['agents'][0]==dict(id='favor',status='stale',vote=None,confidence=None,age=99,reason_code='unknown')
    with pytest.raises(av.AgentViewError):av.build_agent_view({'favor':record(vote='false',observed_mono=1)},now_mono=100)

@pytest.mark.parametrize('value',[False,[],(),None,{'other':record()},{'favor':{}},{'favor':[]},{1:record()}])
def test_original_envelope_invalid(value):
    with pytest.raises(av.AgentViewError):av.build_agent_view(value,now_mono=100)

@pytest.mark.parametrize('kw',[{'vote':1},{'vote':'false'},{'vote':None},{'confidence':None},{'confidence':True},{'confidence':float('nan')},{'confidence':float('inf')},{'confidence':1.1},{'observed_mono':101},{'observed_mono':-1},{'observed_mono':True},{'observed_mono':float('inf')},{'observed_mono':10**1000},{'status':[]},{'status':'stale'},{'reason_code':[]},{'reason_code':'https://private.test/secret'},{'raw_prompt':'secret'},{'token':'x'*50},{'reason_code':'approve\n'}])
def test_original_record_invalid(kw):
    with pytest.raises(av.AgentViewError):av.build_agent_view({'favor':record(**kw)},now_mono=100)

@pytest.mark.parametrize('value',[True,float('nan'),float('inf'),-1,10**1000])
def test_invalid_now(value):
    with pytest.raises(av.AgentViewError):av.build_agent_view({},now_mono=value)

def test_explicit_analyzing_with_no_vote_and_age():
    view=av.build_agent_view({'favor':record(status='analyzing',vote=None,confidence=None,reason_code='analyzing')},now_mono=100)
    assert view['agents'][0]['status']=='analyzing' and view['agents'][0]['age']==1

@pytest.mark.parametrize('mutation',['version','duplicate','count','stale_voted','stale_analyzing','missing_age','vote_no_conf','bad_reason','unknown_field','tuple','html'])
def test_untrusted_output_rejected(mutation):
    view=av.build_agent_view({'favor':record()},now_mono=100)
    a=view['agents'][0]
    if mutation=='version':view['v']='agent_view_v2'
    elif mutation=='duplicate':view['agents'][1]=copy.deepcopy(a)
    elif mutation=='count':view['agents'].pop()
    elif mutation=='stale_voted':a['age']=31
    elif mutation=='stale_analyzing':a.update(status='analyzing',vote=None,confidence=None,reason_code='analyzing',age=31)
    elif mutation=='missing_age':a['age']=None
    elif mutation=='vote_no_conf':a['confidence']=None
    elif mutation=='bad_reason':a['reason_code']='secret'*10000
    elif mutation=='unknown_field':a['raw_prompt']='secret'
    elif mutation=='tuple':view['agents']=tuple(view['agents'])
    elif mutation=='html':a['id']='<script>'
    assert av.validate_agent_view(view) is not None

def test_default_v4_rejects_view_field():
    snapshot={'boot_id':'boot_test','seq':1,'acq_age_s':0.,'agent_view_v1':av.build_agent_view({},now_mono=100)}
    assert telemetry.validate_snapshot(snapshot,v4=True) is not None

def test_no_aliasing_or_raw_reasoning_in_output():
    original={'favor':record()}
    view=av.build_agent_view(original,now_mono=100)
    original['favor']['vote']=False
    assert view['agents'][0]['vote'] is True
    assert all(set(a)=={'id','status','vote','confidence','age','reason_code'} for a in view['agents'])

def test_facts_hook_strict_type():
    assert av.validate_agent_view(av.build_agent_view_from_facts(av.AgentViewFacts(),100)) is None
    with pytest.raises(av.AgentViewError):av.build_agent_view_from_facts({},100)
