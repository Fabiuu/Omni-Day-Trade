"""Actual local composition, fixture fetchers and fake Windows samples only."""
import json
import pytest
from engine.bridge.pc_cloud_bridge import BridgeReceiver
from engine.jobs.local_ecosystem_cycle import LocalEcosystemCycle
from engine.jobs.paper_calibration_cycle import _context_evidence
from engine.relay.resource_guard import Sample
from test_coletor_fontes import _fetchers, KEY, NOW


class Backend:
    def __init__(self, *, memory=1, fail=False):self.memory=memory;self.fail=fail
    def lower_priority(self):
        if self.fail:raise OSError('private detail')
    def sample(self):return Sample(self.memory,0.)


def session(tmp_path, *, backend=None, fetchers=None):
    rx=BridgeReceiver(KEY,tmp_path/'replay.db',now=lambda:NOW)
    ticks=iter(range(100))
    return LocalEcosystemCycle(tmp_path,fetchers=_fetchers() if fetchers is None else fetchers,
                               key=KEY,receiver=rx,resource_backend=backend or Backend(),
                               resource_clock=lambda:next(ticks)),rx


def test_fixture_collection_to_authenticated_queue_to_context_consumer(tmp_path):
    cycle,rx=session(tmp_path)
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='prepared_not_consumed'
        assert report['supervisor']=='running'
        assert report['queue_remaining']==0
        assert all(x['accepted']>0 for x in report['contexts'].values())
        counts=_context_evidence({s:tmp_path/f'metric_context_{s}.json' for s in ('VIX',)},NOW)
        assert all(v['status']=='ok' and not v['stale'] for v in counts.values())
        assert sum(v['accepted'] for v in counts.values())==report['collection']['accepted']
        assert not report['orders'] and not report['model_calls'] and not report['calibrated']
        with pytest.raises(RuntimeError,match='single_use'):cycle.run_once(now=NOW)
    finally:rx.store.conn.close()


@pytest.mark.parametrize('backend',[Backend(fail=True),Backend(memory=600*1024**2)])
def test_start_guard_blocks_before_fetchers(tmp_path,backend):
    def forbidden():pytest.fail('fetch before guard')
    cycle,rx=session(tmp_path,backend=backend,fetchers={'vix':forbidden})
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='blocked' and report['resource_blocked']
        assert report['stages']==[] and report['queue_remaining']==0
    finally:rx.store.conn.close()


def test_bad_source_is_partial_other_sources_persist(tmp_path):
    fetchers=_fetchers()
    def bad():raise RuntimeError('never expose this')
    fetchers['vix']=bad
    cycle,rx=session(tmp_path,fetchers=fetchers)
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='partial'
        assert report['collection']['failed']=={'vix':'RuntimeError'}
        assert report['queue_remaining']==0
        assert 'never expose' not in json.dumps(report)
    finally:rx.store.conn.close()


def test_drain_failure_latches_without_retry_and_preserves_queue(tmp_path,monkeypatch):
    import engine.jobs.local_ecosystem_cycle as m
    calls=[]
    def fail(*a,**kw):calls.append(1);raise OSError('private filesystem detail')
    monkeypatch.setattr(m,'drain_metric_context',fail)
    cycle,rx=session(tmp_path)
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='incomplete' and report['supervisor']=='latched'
        assert report['error_class']=='OSError' and calls==[1]
        assert report['queue_remaining']>0
        assert 'private filesystem' not in json.dumps(report)
    finally:rx.store.conn.close()


def test_receiver_clock_expiry_is_not_prepared_success(tmp_path):
    rx=BridgeReceiver(KEY,tmp_path/'replay.db',now=lambda:NOW+86401)
    ticks=iter(range(100))
    cycle=LocalEcosystemCycle(tmp_path,fetchers=_fetchers(),key=KEY,receiver=rx,
                              resource_backend=Backend(),resource_clock=lambda:next(ticks))
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='partial'
        assert all(x['accepted']==0 and x['status']=='unavailable' for x in report['contexts'].values())
        assert sum(x['rejected'] for x in report['contexts'].values())>0
    finally:rx.store.conn.close()


def test_resource_trip_after_collection_keeps_queued_evidence(tmp_path):
    class TripAfterCollection(Backend):
        def __init__(self):super().__init__();self.samples=0
        def sample(self):
            self.samples+=1
            return Sample(600*1024**2 if self.samples>=3 else 1,0.)
    cycle,rx=session(tmp_path,backend=TripAfterCollection())
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='incomplete' and report['supervisor']=='latched'
        assert report['resource_blocked'] and report['queue_remaining']>0
        assert report['stages']==['collected_to_local_queue']
        assert not list(tmp_path.glob('metric_context_*.json'))
    finally:rx.store.conn.close()


def test_wrong_receiver_key_reports_partial_not_ready(tmp_path):
    rx=BridgeReceiver(b'z'*32,tmp_path/'replay.db',now=lambda:NOW)
    ticks=iter(range(100))
    cycle=LocalEcosystemCycle(tmp_path,fetchers=_fetchers(),key=KEY,receiver=rx,
                              resource_backend=Backend(),resource_clock=lambda:next(ticks))
    try:
        report=cycle.run_once(now=NOW)
        assert report['status']=='partial'
        assert all(x['status']=='unavailable' for x in report['contexts'].values())
    finally:rx.store.conn.close()
