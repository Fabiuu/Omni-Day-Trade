"""Regressions on W9 real consumers. Offline fixtures are never broker proof."""
import json
from datetime import datetime, timezone, timedelta
import pytest
from engine.storage.db import connect
from engine.agents.decision_logger import DecisionLogger, PROVENANCE_CONFIG, NON_ATOMIC_WARNING
from engine.reporting import build_period_report

NOW = datetime(2026,11,10,14,tzinfo=timezone.utc)

@pytest.fixture
def sample(tmp_path):
    c=connect(str(tmp_path/'w9.db'))
    l=DecisionLogger(c)
    sid=c.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1,'trend','{}')").lastrowid
    did=c.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,60,0,1,'[]')",(sid,)).lastrowid
    c.commit()
    l._now_ms=lambda:int(NOW.timestamp()*1000)
    l.log_decision(decision_id=did,signal_id=sid,cycle_id=1,domain='binary',symbol='R_100',mode='observe',final_result='vetoed',stages_executed=['sinal'],cuts=[{'stage':'sinal','reason':'UNVERSIONED_CANARY'}],votes_summary=[])
    l.log_cut(cycle_id=1,signal_id=sid,stage='sinal',reason='UNVERSIONED_CANARY')
    old=PROVENANCE_CONFIG.ENABLED
    try:yield c,l
    finally:
        PROVENANCE_CONFIG.ENABLED=old
        c.close()

@pytest.mark.parametrize('enabled',[False,True])
def test_all_real_consumers_keep_warning_and_reject_unregistered_text(sample,enabled):
    c,l=sample
    PROVENANCE_CONFIG.ENABLED=enabled
    outputs=[l.daily_summary(NOW-timedelta(days=1),NOW+timedelta(hours=1))['text'],
             l.daily_summary(NOW-timedelta(days=1),NOW+timedelta(hours=1),max_chars=100)['text'],
             l.build_daily_diary(NOW).to_text(),l.build_daily_diary(NOW).to_text(max_chars=10),
             l.consolidate_period(NOW).text,build_period_report(c,now=NOW+timedelta(hours=1))]
    for text in outputs:
        assert NON_ATOMIC_WARNING in text
        assert 'UNVERSIONED_CANARY' not in text
    assert not c.in_transaction


def test_weekly_preserves_caller_transaction_and_data(sample):
    c,l=sample
    c.execute('BEGIN DEFERRED')
    c.execute("INSERT INTO engine_state(key,value) VALUES('caller_pending','yes')")
    l.consolidate_period(NOW)
    assert c.in_transaction
    assert c.execute("SELECT value FROM engine_state WHERE key='caller_pending'").fetchone()[0]=='yes'
    c.rollback()
    assert c.execute("SELECT value FROM engine_state WHERE key='caller_pending'").fetchone() is None

@pytest.mark.parametrize('caller_owned',[False,True])
def test_weekly_keyboard_interrupt_transaction_ownership(sample,caller_owned):
    c,_=sample
    if caller_owned:c.execute('BEGIN DEFERRED')
    class Proxy:
        def __getattr__(self,k):return getattr(c,k)
        def execute(self,sql,*args):
            if 'SELECT payload FROM journal' in sql:raise KeyboardInterrupt()
            return c.execute(sql,*args)
    with pytest.raises(KeyboardInterrupt):DecisionLogger(Proxy()).consolidate_period(NOW)
    assert c.in_transaction is caller_owned
    if caller_owned:c.rollback()


def test_weekly_secondary_reads_stay_in_single_outer_snapshot(sample,monkeypatch):
    c,l=sample
    sql=[]
    c.set_trace_callback(sql.append)
    names=['_fetch_weekly_aggregates','_fetch_agent_performance','_fetch_blocked_orders','_fetch_calibration_status']
    for name in names:
        original=getattr(l,name)
        def checked(*args,original=original):
            assert c.in_transaction
            result=original(*args)
            assert c.in_transaction
            return result
        monkeypatch.setattr(l,name,checked)
    l.consolidate_period(NOW)
    assert len([q for q in sql if q.startswith('BEGIN')])==1
    assert len([q for q in sql if q=='COMMIT'])==1
    assert not c.in_transaction


def test_weekly_snapshot_excludes_concurrent_committed_rows(sample,monkeypatch):
    c,l=sample
    import sqlite3
    path=c.execute('PRAGMA database_list').fetchone()[2]
    c.execute('PRAGMA journal_mode=WAL')
    before=c.execute('SELECT COUNT(*) FROM journal').fetchone()[0]
    writer=sqlite3.connect(path)
    original=l._fetch_agent_performance
    def concurrent_write(*args):
        writer.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'snapshot_canary','{}')")
        writer.commit()
        assert c.execute('SELECT COUNT(*) FROM journal').fetchone()[0]==before
        return original(*args)
    monkeypatch.setattr(l,'_fetch_agent_performance',concurrent_write)
    try:
        l.consolidate_period(NOW)
        assert c.execute('SELECT COUNT(*) FROM journal').fetchone()[0]==before+1
    finally:writer.close()


def test_configured_unimplemented_pair_and_stage_lineage_fail_closed(sample):
    from engine.agents.decision_logger import ProvenanceType
    c,l=sample
    old_map=PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP
    PROVENANCE_CONFIG.ENABLED=True
    PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP={('dl_cut_journal','stage_executed'):True,('funnel_stage','stage_executed'):True}
    try:
        p=dict(source='dl_cut_journal',version='v1',cut_epoch=0,event_type='stage_executed',ref_id=999999)
        assert not l._has_registered_provenance('NO_SOURCE_CANARY',{ProvenanceType.STAGE_EXECUTED},p)
        c.execute("INSERT OR REPLACE INTO engine_state(key,value) VALUES('cut_epoch_signal_id','100')")
        c.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'dl_stage',?)",(json.dumps(dict(decision_id=7,stage='OLD_STAGE_CANARY')),))
        c.commit()
        p.update(source='funnel_stage',cut_epoch=100,ref_id=7)
        assert not l._has_registered_provenance('OLD_STAGE_CANARY',{ProvenanceType.STAGE_EXECUTED},p)
        c.execute("INSERT INTO journal(ts,kind,payload) VALUES(?,'dl_cut',?)",(int(NOW.timestamp()*1000),json.dumps(dict(signal_id=101,stage='OLD_STAGE_CANARY',reason='generic',provenance=p))))
        c.commit()
        assert 'OLD_STAGE_CANARY' not in l.consolidate_period(NOW).text
        # Positive source with a real decision/signal beyond the cut is accepted.
        c.execute("INSERT INTO signals(id,symbol,epoch,regime,indicators) VALUES(101,'R_100',1,'trend','{}')")
        c.execute("INSERT INTO decisions(id,signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(7,101,'CALL',.9,60,0,1,'[]')")
        c.commit()
        assert not l._has_registered_provenance('OLD_STAGE_CANARY',{ProvenanceType.STAGE_EXECUTED},p)
        c.execute("UPDATE journal SET ts=1000 WHERE kind='dl_stage'");c.commit()
        assert l._has_registered_provenance('OLD_STAGE_CANARY',{ProvenanceType.STAGE_EXECUTED},p)
        # Moving the live cut forward revokes it even if the supplied cut follows.
        c.execute("UPDATE engine_state SET value='101' WHERE key='cut_epoch_signal_id'");c.commit()
        p['cut_epoch']=101
        assert not l._has_registered_provenance('OLD_STAGE_CANARY',{ProvenanceType.STAGE_EXECUTED},p)
    finally:PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP=old_map
