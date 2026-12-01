import concurrent.futures
import json
import multiprocessing
import sqlite3
from dataclasses import replace
import pytest
from engine.bridge import snapshot_producer as sp, telemetry

@pytest.fixture
def store(tmp_path):
    s = sp.BootSeqStore(tmp_path / sp.SNAPSHOT_PRODUCER_DB_NAME)
    yield s
    s.close()

@pytest.fixture
def clocks():
    return sp.AsOfClocks(1800000000, 400, 399)

def test_minimal_unknown_no_fake_sensors(store, clocks):
    p=sp.SnapshotProducer(store)
    s=p.build_snapshot(sp.ObservedFacts(),clocks)
    assert telemetry.validate_snapshot(s,v4=True) is None
    assert s['engine_state']=='UNKNOWN' and s['mode']=='DEMO'
    assert s['services']==s['pc']==s['usage']=={}
    assert not {'uptime_s','last_activity_age_s','stop_all_active','results'} & s.keys()
    assert s['acq_age_s']==1 and s['seq']==1

def test_fresh_observed_values(store, clocks):
    f=sp.ObservedFacts(engine_state='RUNNING',uptime_s=999,services={'ws_connected':True,'deriv_ticks':'ok'},cpu_pct=20)
    s=sp.SnapshotProducer(store).build_snapshot(f,clocks)
    assert s['uptime_s']==999 and s['acq_age_s']==1
    assert s['services']['ws_connected'] is True

@pytest.mark.parametrize('kw',[{'engine_state':'INVALID'},{'engine_state':[]},{'cpu_pct':float('inf')},{'uptime_s':-1},{'last_activity_age_s':float('nan')},{'services':{'ws_connected':'False'}},{'services':{'token':'SECRET'}},{'stop':{}},{'errors':[{'token':'SECRET'}]}])
def test_invalid_facts_no_allocation(store,clocks,kw):
    p=sp.SnapshotProducer(store)
    with pytest.raises(sp.SnapshotProducerError,match='invalid_snapshot'):
        p.build_snapshot(sp.ObservedFacts(**kw),clocks)
    assert store.current_seq==0

@pytest.mark.parametrize('values',[(0,1,0),(1,float('nan'),0),(1,1,float('inf')),(1,1,2),(1,-1,0),(1,1,-1),(1,True,0),(1,10**1000,0)])
def test_invalid_clocks(values):
    with pytest.raises(ValueError,match='invalid_clock'):
        sp.AsOfClocks(*values)

def test_stale_rejected(store):
    with pytest.raises(sp.SnapshotProducerError,match='stale'):
        sp.SnapshotProducer(store).build_snapshot(sp.ObservedFacts(engine_state='RUNNING'),sp.AsOfClocks(1800000000,400,369))
    assert store.current_seq==0

def test_results_require_measured_origin(store,clocks):
    p=sp.SnapshotProducer(store)
    for origin in (None,'fixture','synthetic'):
        with pytest.raises(sp.SnapshotProducerError,match='unmeasured'):
            p.build_snapshot(sp.ObservedFacts(results={'USD':{'count':1}},results_origin=origin),clocks)

def test_reference_copy(store,clocks):
    sv={'deriv_ticks':'ok'}
    s=sp.SnapshotProducer(store).build_snapshot(sp.ObservedFacts(services=sv),clocks)
    sv['deriv_ticks']='down'
    assert s['services']['deriv_ticks']=='ok'

def test_restart_preserves_logical_stream_and_seq(store):
    a=store.allocate_next_seq()
    path=store._db_path
    store.close()
    b=sp.BootSeqStore(path)
    try:
        assert b.allocate_next_seq()==(a[0],a[1]+1)
    finally:b.close()

def test_explicit_rotate_never_resets_seq_and_old_handle_fails(store):
    other=sp.BootSeqStore(store._db_path)
    try:
        first=store.allocate_next_seq()
        rotated=store.start_new_boot()
        assert rotated[0]!=first[0] and rotated[1]>first[1]
        with pytest.raises(sp.SnapshotProducerError,match='stream_changed'):
            other.allocate_next_seq()
    finally:other.close()

def test_thread_concurrent_unique(store):
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        out=list(pool.map(lambda _:store.allocate_next_seq(),range(40)))
    assert sorted(x[1] for x in out)==list(range(1,41))

def _allocate_process(path):
    store=sp.BootSeqStore(path)
    try:return store.allocate_next_seq()
    finally:store.close()

def test_multiprocess_concurrent_unique(store):
    ctx=multiprocessing.get_context('spawn')
    with concurrent.futures.ProcessPoolExecutor(3,mp_context=ctx) as pool:
        fs=[pool.submit(_allocate_process,str(store._db_path)) for _ in range(12)]
        out=[f.result(timeout=15) for f in fs]
    assert len({x[0] for x in out})==1
    assert sorted(x[1] for x in out)==list(range(1,13))

@pytest.mark.parametrize('value',[-1,sp.MAX_SEQ_PER_BOOT+1,'bad'])
def test_corrupt_state_no_reset(store,value):
    store._conn.execute('UPDATE boot_seq SET seq=? WHERE id=1',(value,));store._conn.commit()
    with pytest.raises(sp.SnapshotProducerError,match='invalid_store_state'):
        store.allocate_next_seq()
    path=store._db_path;store.close()
    with pytest.raises(sp.SnapshotProducerError,match='store_init_failed'):
        sp.BootSeqStore(path)

def test_exhausted_and_closed(store):
    store._conn.execute('UPDATE boot_seq SET seq=? WHERE id=1',(sp.MAX_SEQ_PER_BOOT,));store._conn.commit()
    with pytest.raises(sp.SnapshotProducerError,match='sequence_exhausted'):store.allocate_next_seq()
    store.close()
    with pytest.raises(sp.SnapshotProducerError,match='store_closed'):store.allocate_next_seq()

def test_bad_path_is_fixed_error(tmp_path):
    with pytest.raises(sp.SnapshotProducerError,match='store_init_failed'):
        sp.BootSeqStore(tmp_path/'not-allowed')
    secret=tmp_path/'PRIVATE-DATABASE';secret.mkdir()
    with pytest.raises(sp.SnapshotProducerError) as e:sp.BootSeqStore(secret/sp.SNAPSHOT_PRODUCER_DB_NAME/'x')
    assert 'PRIVATE' not in str(e.value) and e.value.__suppress_context__

def test_symlink_rejected(tmp_path):
    target=tmp_path/'outside';target.mkdir()
    root=tmp_path/'project';root.mkdir();(root/'data').symlink_to(target,target_is_directory=True)
    with pytest.raises(sp.SnapshotProducerError,match='invalid_store_path'):sp.create_boot_seq_store(root)

def test_size_limit_reject_not_truncate(store,clocks):
    f=sp.ObservedFacts(errors=[{}]*(telemetry.MAX_ERRORS+1))
    with pytest.raises(sp.SnapshotProducerError):sp.SnapshotProducer(store).build_snapshot(f,clocks)
    assert store.current_seq==0

def test_enqueue_validated_batch(store,clocks,tmp_path):
    from engine.bridge.pc_cloud_bridge import LocalQueue
    q=LocalQueue(tmp_path)
    p=sp.SnapshotProducer(store,hmac_key=b'x'*32,local_queue=q)
    result=p.build_and_enqueue(sp.ObservedFacts(),clocks)
    assert result['queued']['queued'] is True
    assert result['snapshot']['seq']==1

def test_enqueue_failure_fixed_and_no_claim(store,clocks):
    class BadQueue:
        def enqueue(self,e):raise ValueError('SECRET-SOURCE')
    p=sp.SnapshotProducer(store,hmac_key=b'x'*32,local_queue=BadQueue())
    with pytest.raises(sp.SnapshotProducerError,match='enqueue_failed') as err:p.build_and_enqueue(sp.ObservedFacts(),clocks)
    assert 'SECRET' not in str(err.value) and err.value.__suppress_context__
    assert store.current_seq==1 # reserved, never reused

@pytest.mark.parametrize('event,sent',[(True,None),(1800000001,None),(1799999900,None),(1800000000,1800000001),(float('nan'),None)])
def test_bad_batch_clock_no_queue(store,clocks,event,sent):
    p=sp.SnapshotProducer(store,hmac_key=b'x'*32,local_queue=object())
    with pytest.raises(sp.SnapshotProducerError,match='invalid_batch_clock'):
        p.build_and_enqueue(sp.ObservedFacts(),clocks,event_ts=event,sent_ts=sent)
    assert store.current_seq==0

@pytest.mark.parametrize('kind',['row','table'])
def test_structural_corruption_is_not_fresh_database(store,kind):
    for _ in range(3):store.allocate_next_seq()
    path=store._db_path;store.close()
    with sqlite3.connect(path) as conn:
        conn.execute('DELETE FROM boot_seq' if kind=='row' else 'DROP TABLE boot_seq')
    with pytest.raises(sp.SnapshotProducerError,match='store_init_failed'):
        sp.BootSeqStore(path)

@pytest.mark.parametrize('kw',[{'agents':{}},{'sources':[]},{'results':[]},{'results':False},{'errors':()},{'demo_entries':()},{'services':[]},{'agents':[()]},{'sources':{1:{}}},{'stop':('RUN',)},{'results_origin':False}])
def test_original_falsy_non_json_frame_rejected_before_sequence(store,clocks,kw):
    with pytest.raises(sp.SnapshotProducerError,match='invalid_snapshot'):
        sp.SnapshotProducer(store).build_snapshot(sp.ObservedFacts(**kw),clocks)
    assert store.current_seq==0
