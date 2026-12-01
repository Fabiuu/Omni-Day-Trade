import hashlib
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import stat
from dataclasses import replace
import pytest
from engine.agents import fixture_archive as f, pipeline_trace as pt, directional_adapter as ad
from test_pipeline_trace import receipt, context, attempted, opened, eco, inventory, base, event, ACCOUNT, START, END, EPOCH, READY, S, AGENT_IDS

UUID='9edb146b-cc12-443d-898a-937a048771af'
def trace(ident='trace1',mode='empty',r=None,c=None):
    r=r or receipt();c=c or context(r)
    es=[] if mode=='empty' else attempted(r) if mode=='attempt' else opened(r) if mode=='open' else base(r)
    es.append(event('boundary',END,trace_id=ident))
    for i,e in enumerate(es):e['seq']=i
    es=tuple(es)
    manifest=pt.seal(es,trace_id=ident,account=ACCOUNT,start_us=START,cutoff_us=END,clock_epoch=EPOCH)
    return dict(events=es,manifest=manifest,expected=c)
def create(tmp_path):
    p=str(tmp_path/'archive.sqlite');assert f.initialize(p,ledger_uuid=UUID,account=ACCOUNT).status=='INIT_OK';return p
def put(path,ident='c1',head=(0,''),data=None,**kw):
    return f.append(path,ledger_uuid=UUID,account=ACCOUNT,commit_id=ident,previous_sequence=head[0],previous_hash=head[1],**(data or trace()),**kw)
def counts(path):
    with sqlite3.connect(path) as c:return {t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in f.TABLES}
def recovery(path,**kw):return f.recover(path,ledger_uuid=UUID,account=ACCOUNT,**kw)

def test_empty_recovery_read_only_history_only(tmp_path):
    path=create(tmp_path);before=Path(path).read_bytes();result=recovery(path)
    assert result.status=='HISTORY_ONLY' and result.sequence==0 and result.admission_blocked
    assert not result.execution_allowed and not result.purchase_gate and not result.calibrated
    assert Path(path).read_bytes()==before and stat.S_IMODE(os.stat(path).st_mode)==0o600
    with pytest.raises(f.LedgerError,match='EXISTING_PATH'):f.initialize(path,ledger_uuid=UUID,account=ACCOUNT)


def test_append_and_exact_idempotence_after_two_later_commits(tmp_path):
    path=create(tmp_path);data=trace();first=put(path,data=data);assert first.status=='APPEND_OK'
    second=put(path,'c2',(first.sequence,first.commit_hash),trace('t2'));third=put(path,'c3',(second.sequence,second.commit_hash),trace('t3'))
    assert third.status=='APPEND_OK' and third.sequence==3
    duplicate=put(path,data=data);assert duplicate.status=='IDEMPOTENT_EXISTING' and duplicate.commit_hash==first.commit_hash and duplicate.sequence==1
    assert counts(path)['commits']==3 and recovery(path).sequence==3
    with pytest.raises(f.LedgerError,match='COMMIT_ID_CONFLICT'):put(path,'c1',(third.sequence,third.commit_hash),data)
    with pytest.raises(f.LedgerError,match='COMMIT_ID_CONFLICT'):put(path,'c1',data=trace('changed'))
    assert put(path,'c4',data=trace('t4')).status=='BLOCKED_HEAD_CONFLICT'


def test_attempt_marker_reused_across_independent_traces(tmp_path):
    path=create(tmp_path);one=put(path,data=trace(mode='attempt'));two=put(path,'c2',(1,one.commit_hash),trace('independent2','attempt'))
    assert one.status==two.status=='APPEND_OK';assert counts(path)['attempts']==1 and counts(path)['marker_refs']==2 and counts(path)['decisions']==1
    assert recovery(path).status=='HISTORY_ONLY'

@pytest.mark.parametrize('version',['signal_id','horizon_id','weight_version','config_version','memory_version'])
def test_frozen_primary_identity_conflict_cross_archive(version,tmp_path):
    path=create(tmp_path);r=receipt();one=put(path,data=trace(mode='attempt',r=r));p=ad.revalidate(r)['inputs'];raw=p['records'];t=p['trusted'];t['scope'][version]='new'
    for value in raw.values():value['scope'][version]='new';value['confidence']=float(value['confidence'])
    changed=ad.freeze(raw,trusted=t);new=put(path,'c2',(1,one.commit_hash),trace('t2','attempt',changed))
    assert new.status=='BLOCKED_BINDING_CONFLICT' and counts(path)['commits']==1 and counts(path)['attempts']==1
    assert recovery(path).sequence==1


def test_open_contract_binding_and_economic_codec(tmp_path):
    path=create(tmp_path);r=receipt();c=context(r,economics=(eco(r),));data=trace(mode='open',r=r,c=c)
    x=put(path,data=data);assert x.status=='APPEND_OK' and counts(path)['contracts']==1
    assert recovery(path).sequence==1

@pytest.mark.parametrize('kind',['parent_symlink','final_symlink','dot','double','hardlink','relative'])
def test_path_aliases_rejected(tmp_path,kind):
    path=create(tmp_path)
    if kind=='parent_symlink':
        (tmp_path/'alias').symlink_to(tmp_path,target_is_directory=True);bad=str(tmp_path/'alias'/'archive.sqlite')
    elif kind=='final_symlink':
        (tmp_path/'alias').symlink_to(path);bad=str(tmp_path/'alias')
    elif kind=='dot':bad=str(tmp_path)+'/./archive.sqlite'
    elif kind=='double':bad=str(tmp_path)+'//archive.sqlite'
    elif kind=='relative':bad='archive.sqlite'
    else:os.link(path,str(tmp_path/'hard'));bad=path
    with pytest.raises(f.LedgerError):recovery(bad)


def test_missing_does_not_recreate_and_wrong_uuid(tmp_path):
    path=str(tmp_path/'missing')
    with pytest.raises(f.LedgerError,match='MISSING_FILE'):recovery(path)
    assert not Path(path).exists();path=create(tmp_path)
    with pytest.raises(f.LedgerError,match='IDENTITY_MISMATCH'):f.recover(path,ledger_uuid='9edb146b-cc12-443d-898a-937a048771ae',account=ACCOUNT)

@pytest.mark.parametrize('mutation',['trigger_same_name','table_same_name','extra_index','version','app_id','missing_trigger'])
def test_definition_not_only_name(tmp_path,mutation):
    path=create(tmp_path)
    with sqlite3.connect(path) as c:
        if mutation=='trigger_same_name':c.executescript("DROP TRIGGER commits_update;CREATE TRIGGER commits_update BEFORE UPDATE ON commits BEGIN SELECT 1; END;")
        elif mutation=='table_same_name':c.executescript('DROP TABLE checkpoints; CREATE TABLE checkpoints(seq INTEGER PRIMARY KEY,result_hash TEXT);')
        elif mutation=='extra_index':c.execute('CREATE INDEX bogus ON commits(request_hash)')
        elif mutation=='missing_trigger':c.execute('DROP TRIGGER commits_update')
        elif mutation=='version':c.execute('PRAGMA user_version=2')
        else:c.execute('PRAGMA application_id=1')
    before=Path(path).read_bytes()
    with pytest.raises(f.LedgerError,match='SCHEMA_MISMATCH'):recovery(path)
    assert Path(path).read_bytes()==before


def test_actual_effective_writer_pragmas_and_ro_defaults(tmp_path):
    path=create(tmp_path);conn=f._open(path)
    assert conn.execute('PRAGMA foreign_keys').fetchone()==(1,)
    assert conn.execute('PRAGMA synchronous').fetchone()==(2,)
    assert conn.execute('PRAGMA busy_timeout').fetchone()==(2000,);conn.close()
    ro=sqlite3.connect('file:'+path+'?mode=ro',uri=True);assert ro.execute('PRAGMA foreign_keys').fetchone()==(0,);ro.close()
    assert recovery(path).status=='HISTORY_ONLY'
    with sqlite3.connect(path) as c:c.execute('PRAGMA journal_mode=WAL')
    with pytest.raises(f.LedgerError,match='SETTINGS_MISMATCH'):recovery(path)


def test_bytes_not_text_and_bounds_before_decode(tmp_path,monkeypatch):
    path=create(tmp_path);x=put(path)
    with sqlite3.connect(path) as c:
        assert c.execute('SELECT length(CAST(request AS BLOB))>=length(request) FROM commits').fetchone()==(1,)
    text=f._dump({'x':'é'*100},1000);assert len(text.encode('utf8'))>len(text)
    with pytest.raises(f.LedgerError,match='LIMIT_EXCEEDED'):f._dump({'x':'é'*100},150)
    monkeypatch.setattr(f,'MAX_REQUEST',1)
    monkeypatch.setattr(f,'_load',lambda *a:pytest.fail('decoded before SQL byte bounds'))
    with pytest.raises(f.LedgerError,match='LIMIT_EXCEEDED'):recovery(path)

@pytest.mark.parametrize('limit',['MAX_AGGREGATE','MAX_RESULT','MAX_DB','MAX_COMMITS'])
def test_profile_limits(tmp_path,monkeypatch,limit):
    path=create(tmp_path);x=put(path);monkeypatch.setattr(f,limit,0)
    with pytest.raises(f.LedgerError,match='LIMIT_EXCEEDED'):recovery(path)


def test_codec_exact_types_cycles_flags(tmp_path):
    class I(int):pass
    cycle={};cycle['self']=cycle
    for obj in (I(1),float('nan'),cycle):
        with pytest.raises(f.LedgerError):f._dump(obj,10000)
    expected=context();r=expected.receipts[0];object.__setattr__(r,'purchase_gate',True)
    path=create(tmp_path)
    with pytest.raises(f.LedgerError):put(path,data=trace(c=expected))
    assert counts(path)['commits']==0


def worker(path,data,head,ident,stage,queue):
    def crash(point):
        if point==stage:os._exit(77)
    try:
        result=put(path,ident,head,data,_test_fault=crash if stage else None)
        queue.put(result.status)
    except Exception as e:queue.put(type(e).__name__+':'+str(e))

@pytest.mark.parametrize('stage',['before_begin','after_begin','after_commit_row','after_bindings','after_markers','after_checkpoint','before_commit','after_commit'])
def test_real_process_exit_atomicity(stage,tmp_path):
    path=create(tmp_path);ctx=mp.get_context('spawn');q=ctx.Queue();child=ctx.Process(target=worker,args=(path,trace(mode='attempt'),(0,''),'c1',stage,q));child.start();child.join(8)
    assert not child.is_alive() and child.exitcode==77
    rows=counts(path);new=stage=='after_commit'
    assert rows['commits']==rows['checkpoints']==rows['attempts']==rows['marker_refs']==rows['decisions']==int(new)
    result=recovery(path);assert result.status=='HISTORY_ONLY' and result.sequence==int(new)
    if new:assert put(path,data=trace(mode='attempt')).status=='IDEMPOTENT_EXISTING'


def test_two_processes_same_expected_head_one_winner(tmp_path):
    path=create(tmp_path);ctx=mp.get_context('spawn');q=ctx.Queue();children=[ctx.Process(target=worker,args=(path,trace('trace'+str(i)),(0,''),'c'+str(i),None,q)) for i in range(2)]
    for child in children:child.start()
    for child in children:child.join(8);assert not child.is_alive() and child.exitcode==0
    statuses=sorted(q.get(timeout=2) for _ in children);assert statuses==['APPEND_OK','BLOCKED_HEAD_CONFLICT'];assert recovery(path).sequence==1 and counts(path)['checkpoints']==1


def test_busy_is_blocked_without_external_retry(tmp_path):
    path=create(tmp_path);conn=sqlite3.connect(path);conn.execute('BEGIN IMMEDIATE')
    try:assert put(path).status=='BLOCKED_BUSY'
    finally:conn.rollback();conn.close()

@pytest.mark.parametrize('mode',['request','checkpoint','binding','bytes'])
def test_corruption_fails_closed(tmp_path,mode):
    path=create(tmp_path);put(path,data=trace(mode='attempt'))
    if mode=='bytes':Path(path).write_bytes(b'not sqlite')
    else:
        with sqlite3.connect(path) as c:
            if mode=='request':
                c.execute('DROP TRIGGER commits_update');c.execute("UPDATE commits SET request='{}'");c.execute(next(s for s in f.TRIGGERS if s.startswith('CREATE TRIGGER commits_update ')))
            elif mode=='checkpoint':
                c.execute('DROP TRIGGER checkpoints_delete');c.execute('DELETE FROM checkpoints');c.execute(next(s for s in f.TRIGGERS if s.startswith('CREATE TRIGGER checkpoints_delete ')))
            else:
                c.execute('DROP TRIGGER decisions_update');c.execute("UPDATE decisions SET frozen='wrong'");c.execute(next(s for s in f.TRIGGERS if s.startswith('CREATE TRIGGER decisions_update ')))
    before=Path(path).read_bytes()
    with pytest.raises(f.LedgerError):recovery(path)
    assert Path(path).read_bytes()==before


def test_valid_old_backup_needs_external_expected_head(tmp_path):
    path=create(tmp_path);first=put(path);old=Path(path).read_bytes();second=put(path,'c2',(1,first.commit_hash),trace('t2'));Path(path).write_bytes(old)
    assert recovery(path).status=='HISTORY_ONLY'  # Cannot independently detect valid rollback.
    assert recovery(path,expected_head=(2,second.commit_hash)).status=='BLOCKED_HEAD_CONFLICT'


def test_unconfirmed_after_commit_readback_loss_lookup(tmp_path):
    path=create(tmp_path)
    def fail(stage):
        if stage=='after_commit':raise OSError('simulated return loss')
    assert put(path,_test_fault=fail).status=='UNCONFIRMED_LOCAL_COMMIT'
    assert put(path).status=='IDEMPOTENT_EXISTING' and counts(path)['commits']==1


def changed_receipt(**changes):
    old=receipt();p=ad.revalidate(old)['inputs'];raw=p['records'];trusted=p['trusted']
    trusted['scope'].update(changes);trusted['eligible_symbols']=[trusted['scope']['symbol']]
    for value in raw.values():value['scope'].update(changes);value['confidence']=float(value['confidence'])
    return ad.freeze(raw,trusted=trusted)


def test_contract_single_decision_and_immutable_execution(tmp_path):
    path=create(tmp_path);one=put(path,data=trace(mode='open'))
    ctx=context();accepted=dict(ctx.acceptances[0]);accepted['contract']='contract2';ctx=replace(ctx,acceptances=(accepted,))
    assert put(path,'c2',(1,one.commit_hash),trace('t2','open',c=ctx)).status=='BLOCKED_BINDING_CONFLICT'
    assert counts(path)['contracts']==1 and recovery(path).sequence==1
    # Fresh archive with execution known: its original order fields cannot change.
    other=str(tmp_path/'other.sqlite');f.initialize(other,ledger_uuid=UUID,account=ACCOUNT)
    r=receipt();original=eco(r);a=put(other,data=trace(mode='open',r=r,c=context(r,economics=(original,))))
    b=original.bundles[0];execution=ad.load_json(b.execution);execution['buy_price']='2'
    modified=ad.bundle(r,execution=execution,terminal=ad.load_json(b.terminal))
    revised=replace(original,bundles=(modified,))
    assert put(other,'c2',(1,a.commit_hash),trace('t2','open',r,context(r,economics=(revised,)))).status=='BLOCKED_BINDING_CONFLICT'
    assert recovery(other).sequence==1


def test_two_processes_different_symbols_decisions_same_archive(tmp_path):
    path=create(tmp_path);ctx=mp.get_context('spawn');q=ctx.Queue()
    r2=changed_receipt(decision_id='d2',signal_id='s2',symbol='frxGBPUSD');c2=context(r2)
    accept=dict(c2.acceptances[0]);accept['attempt_id']=pt.attempt_identity(ACCOUNT,'d2',r2.digest,1);c2=replace(c2,acceptances=(accept,))
    data=[trace('t1','attempt'),trace('t2','attempt',r2,c2)]
    children=[ctx.Process(target=worker,args=(path,data[i],(0,''),'c'+str(i),None,q)) for i in range(2)]
    for child in children:child.start()
    for child in children:child.join(8);assert not child.is_alive() and child.exitcode==0
    assert sorted(q.get(timeout=2) for _ in children)==['APPEND_OK','BLOCKED_HEAD_CONFLICT']
    assert counts(path)['attempts']==counts(path)['commits']==1 and recovery(path).sequence==1


def test_archived_economic_state_and_outcomes_remain_per_trace(tmp_path):
    from test_pipeline_trace import outcome
    path=create(tmp_path);r=receipt();f1=eco(r);f2=eco(r,rows=(outcome(status='lost',realized_profit='-1'),))
    data=[]
    for name,fixture in (('won',f1),('lost',f2)):
        events=opened(r)+[event('terminal_apply',READY+5,fixture_id='eco1',contract='contract1'),event('boundary',END,trace_id=name)]
        for i,e in enumerate(events):e['seq']=i
        events=tuple(events);data.append(dict(events=events,manifest=pt.seal(events,trace_id=name,account=ACCOUNT,start_us=START,cutoff_us=END,clock_epoch=EPOCH),expected=context(r,economics=(fixture,))))
    first=put(path,data=data[0]);second=put(path,'c2',(1,first.commit_hash),data[1]);assert second.status=='APPEND_OK'
    with sqlite3.connect(path) as c:
        states=[f._load(row[0],f.MAX_RESULT) for row in c.execute('SELECT body FROM checkpoints ORDER BY seq')]
        assert states[0].economic_replay.replay.weights!=states[1].economic_replay.replay.weights
        assert len(states[0].ledger)==len(states[1].ledger)==1
    assert counts(path)['contracts']==counts(path)['attempts']==1 and recovery(path).sequence==2

@pytest.mark.parametrize('bad',['not-a-uuid','9EDB146B-CC12-443D-898A-937A048771AF','',True])
def test_uuid_canonical_input(tmp_path,bad):
    path=str(tmp_path/'bad.sqlite')
    with pytest.raises(f.LedgerError):f.initialize(path,ledger_uuid=bad,account=ACCOUNT)
    assert not Path(path).exists()


def test_unknown_profile_and_wal_sidecar_rejected(tmp_path):
    path=create(tmp_path)
    with pytest.raises(f.LedgerError,match='UNSUPPORTED_PROFILE'):recovery(path,profile='other')
    Path(path+'-wal').write_bytes(b'unknown sidecar')
    before=Path(path).read_bytes()
    with pytest.raises(f.LedgerError,match='SETTINGS_MISMATCH'):recovery(path)
    assert Path(path).read_bytes()==before


def test_commit_call_failure_and_readback_loss_require_lookup(tmp_path,monkeypatch):
    path=create(tmp_path);real_open=f._open
    class Proxy:
        def __init__(self,conn):self.conn=conn
        def __getattr__(self,name):return getattr(self.conn,name)
        def execute(self,sql,*args):
            if sql=='COMMIT':raise sqlite3.OperationalError('simulated commit response loss')
            return self.conn.execute(sql,*args)
    monkeypatch.setattr(f,'_open',lambda *args,**kw:Proxy(real_open(*args,**kw)))
    assert put(path).status=='UNCONFIRMED_LOCAL_COMMIT'
    monkeypatch.setattr(f,'_open',real_open)
    assert recovery(path).sequence==0
    assert put(path).status=='APPEND_OK'
    # A separate archive loses only fresh-read verification after commit.
    other=str(tmp_path/'other.sqlite');f.initialize(other,ledger_uuid=UUID,account=ACCOUNT)
    def missing_readback(p,ro=False):
        if ro:raise OSError('unavailable readback')
        return real_open(p,ro)
    monkeypatch.setattr(f,'_open',missing_readback)
    assert put(other).status=='UNCONFIRMED_LOCAL_COMMIT'
    monkeypatch.setattr(f,'_open',real_open)
    assert put(other).status=='IDEMPOTENT_EXISTING' and recovery(other).sequence==1

COLUMNS={
    'meta':('singleton','ledger_uuid','account','profile','schema_id','calculation_version'),
    'commits':('seq','commit_id','previous_hash','request_hash','result_hash','commit_hash','request','result'),
    'decisions':('account','decision_id','frozen'),
    'contracts':('account','contract_id','decision_id','frozen'),
    'attempts':('attempt_id','account','decision_id','frozen'),
    'marker_refs':('seq','attempt_id'),
    'checkpoints':('seq','commit_hash','result_hash','body'),
}
@pytest.mark.parametrize('table,column',[(table,col) for table,cols in COLUMNS.items() for col in cols])
def test_every_persisted_column_is_verified(table,column,tmp_path):
    path=create(tmp_path);r=receipt();put(path,data=trace(mode='open',r=r,c=context(r,economics=(eco(r),))))
    with sqlite3.connect(path) as c:
        before=c.execute('SELECT '+column+' FROM '+table).fetchone()[0]
        altered=before+10 if type(before) is int else 'WRONG_VALUE'
        c.execute('DROP TRIGGER '+table+'_update')
        try:
            c.execute('UPDATE '+table+' SET '+column+'=?',(altered,))
        except sqlite3.IntegrityError:
            # An unalterable CHECK/UNIQUE field fails before a corrupt row exists.
            c.execute(next(sql for sql in f.TRIGGERS if sql.startswith('CREATE TRIGGER '+table+'_update ')))
            return
        c.execute(next(sql for sql in f.TRIGGERS if sql.startswith('CREATE TRIGGER '+table+'_update ')))
    untouched=Path(path).read_bytes()
    with pytest.raises(f.LedgerError):recovery(path)
    assert Path(path).read_bytes()==untouched


def test_economic_fixture_identity_bounded_even_unused(tmp_path):
    path=create(tmp_path);r=receipt();fixture=replace(eco(r),fixture_id='x'*129)
    with pytest.raises(f.LedgerError):put(path,data=trace(c=context(r,economics=(fixture,))))
    assert counts(path)['commits']==0
