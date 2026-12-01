import copy
import pytest
from engine.bridge import panel_snapshot as ps,agent_view as av,telemetry
from engine.bridge.snapshot_producer import BootSeqStore,SnapshotProducer,ObservedFacts,AsOfClocks

def snapshot():return {'boot_id':'boot_test','seq':1,'acq_age_s':1.,'engine_state':'UNKNOWN','mode':'DEMO','services':{},'pc':{},'usage':{},'demo_entries':[],'errors':[]}
def view():return av.build_agent_view({},now_mono=100)

def test_valid_composition_and_separate_legacy_contract():
    panel=ps.build_panel_snapshot(snapshot(),view())
    assert ps.validate_panel_snapshot(panel) is None
    assert set(panel)=={'v','snapshot','agent_view'}
    assert telemetry.validate_snapshot(panel,v4=True) is not None

def test_copy_isolated_both_directions():
    a,b=snapshot(),view();p=ps.build_panel_snapshot(a,b)
    a['services']['deriv_ticks']='down';b['agents'][0]['status']='bad'
    assert p['snapshot']['services']=={}
    assert p['agent_view']['agents'][0]['status']=='unavailable'
    p['snapshot']['errors'].append({})
    assert a['errors']==[]

@pytest.mark.parametrize('mutation',['version','no_version','extra','tuple_snapshot','tuple_errors','tuple_agents','bad_view','url','secret','nan','inf','hugeint','depth','dict_subclass','nonstring_key','bad_stale'])
def test_invalid_original_rejected_not_coerced(mutation):
    p=ps.build_panel_snapshot(snapshot(),view())
    if mutation=='version':p['v']='panel_snapshot_v2'
    elif mutation=='no_version':p.pop('v')
    elif mutation=='extra':p['raw_prompt']='private'
    elif mutation=='tuple_snapshot':p['snapshot']=tuple(p['snapshot'].items())
    elif mutation=='tuple_errors':p['snapshot']['errors']=()
    elif mutation=='tuple_agents':p['agent_view']['agents']=tuple(p['agent_view']['agents'])
    elif mutation=='bad_view':p['agent_view']['v']='x'
    elif mutation=='url':p['snapshot']['demo_entries']=[{'url':'https://private.test'}]
    elif mutation=='secret':p['snapshot']['token']='SECRET'
    elif mutation=='nan':p['snapshot']['acq_age_s']=float('nan')
    elif mutation=='inf':p['snapshot']['acq_age_s']=float('inf')
    elif mutation=='hugeint':p['snapshot']['seq']=10**10000
    elif mutation=='depth':
        x=[];p['snapshot']['errors']=x
        for _ in range(30):y=[];x.append(y);x=y
    elif mutation=='dict_subclass':
        class D(dict):pass
        p['snapshot']=D(p['snapshot'])
    elif mutation=='nonstring_key':p['snapshot']['services']={1:True}
    elif mutation=='bad_stale':p['agent_view']['agents'][0].update(status='voted',vote=True,confidence=.9,age=999,reason_code='approve')
    assert ps.validate_panel_snapshot(p) is not None
    with pytest.raises(ps.PanelSnapshotError):ps.build_panel_snapshot(p['snapshot'],p['agent_view']) if mutation not in ('version','no_version','extra') else (_ for _ in ()).throw(ps.PanelSnapshotError('envelope'))

def test_oversize_original_rejected():
    s=snapshot();s['errors']=['x'*30000]
    with pytest.raises(ps.PanelSnapshotError):ps.build_panel_snapshot(s,view())

def test_cyclic_original_is_fixed_failure():
    s=snapshot();s['errors'].append(s)
    with pytest.raises(ps.PanelSnapshotError) as e:ps.build_panel_snapshot(s,view())
    assert str(e.value)=='invalid_json'

def test_common_clock_builder(tmp_path):
    store=BootSeqStore(tmp_path/'snapshot_producer.sqlite');p=SnapshotProducer(store)
    try:
        observed=av.AgentViewFacts({'favor':dict(status='voted',vote=True,confidence=.7,observed_mono=395,reason_code='approve')})
        facts=ps.PanelSnapshotFacts(ObservedFacts(),observed,AsOfClocks(1800000000,400,399))
        panel=ps.build_panel_snapshot_from_facts(facts,snapshot_producer=p)
        assert panel['snapshot']['acq_age_s']==1
        assert panel['agent_view']['agents'][0]['age']==5
        assert ps.validate_panel_snapshot(panel) is None
    finally:store.close()

def test_bad_view_before_sequence_allocation(tmp_path):
    store=BootSeqStore(tmp_path/'snapshot_producer.sqlite')
    try:
        facts=ps.PanelSnapshotFacts(ObservedFacts(),av.AgentViewFacts({'bad':{}}),AsOfClocks(1800000000,400,399))
        with pytest.raises(ps.PanelSnapshotError):ps.build_panel_snapshot_from_facts(facts,snapshot_producer=SnapshotProducer(store))
        assert store.current_seq==0
    finally:store.close()

def test_absent_sensors_do_not_appear_measured(tmp_path):
    store=BootSeqStore(tmp_path/'snapshot_producer.sqlite')
    try:
        panel=ps.build_panel_snapshot_from_facts(ps.PanelSnapshotFacts(clocks=AsOfClocks(1800000000,400,399)),snapshot_producer=SnapshotProducer(store))
        assert panel['snapshot']['engine_state']=='UNKNOWN'
        assert 'results' not in panel['snapshot']
        assert all(a['vote'] is None for a in panel['agent_view']['agents'])
    finally:store.close()
