"""Real subprocess rehearsal and refusal proofs. Synthetic temporary destinations only."""
import ast
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import warnings

import pytest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts'/'forex_offline_rehearsal.py'
SENTINEL='PRIVATE_SENTINEL_7e93e'
EXPECTED=dict(version='FOREX_PERSONAL_APP_OFFLINE_REHEARSAL_V1',scope='FIXED_SYNTHETIC_OFFLINE',
    status='REHEARSAL_COMPLETED',trace_version='offline_trace_v2_phase_guard_us_complete100',
    symbol='frxEURUSD',duration_s=900,simulated_phase_us=900000000,
    early_boundary='BLOCKED_AS_EXPECTED',exact_boundary='ACCEPTED_FIXTURE_ONLY',
    archive_status='HISTORY_ONLY',archive_sequence=1,hypothetical_intents=1,
    economic_applications=2,final_weight='0.973000000000',broker_settlement_verified=False,
    windows_validated=False,live_ready=False,execution_allowed=False,purchase_gate=False,
    calibrated=False,admission_blocked=True,read_only_recovery=True)
# Installed BEFORE the script or engine imports. Real subprocess, real SQLite APIs.
WRAPPER=r'''
import socket,sys,runpy

def denied(*args,**kw):
    raise RuntimeError('SOCKET_BLOCKED')
for name in ('connect','connect_ex'):
    setattr(socket.socket,name,denied)
for name in ('create_connection','getaddrinfo','socket'):
    setattr(socket,name,denied)
script=sys.argv[1]
sys.argv=[script]+sys.argv[2:]
try:
    runpy.run_path(script,run_name='__main__')
finally:
    forbidden=('engine.execution','engine.application.core','engine.data.deriv_client',
               'engine.jobs.demo_execution_harness','engine.orchestrator',
               'requests','httpx','websockets','engine.launcher')
    if any(name==p or name.startswith(p+'.') for name in sys.modules for p in forbidden):
        raise RuntimeError('FORBIDDEN_IMPORT')
'''

def invoke(args,optimized=False,blocked=True):
    command=[sys.executable,'-B']+(['-O'] if optimized else [])
    command+=['-c',WRAPPER,str(SCRIPT)] if blocked else [str(SCRIPT)]
    return subprocess.run(command+list(args),cwd=ROOT,text=True,capture_output=True,timeout=60)


def load():
    spec=importlib.util.spec_from_file_location('offline_rehearsal_under_test',SCRIPT)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def snapshot(path):
    return {p.relative_to(path).as_posix():p.read_bytes() for p in path.rglob('*') if p.is_file()}


def strict_summary(actual):
    assert actual==EXPECTED
    assert set(actual)==set(EXPECTED)
    for key,value in EXPECTED.items():assert type(actual[key]) is type(value)
    assert type(actual['final_weight']) is str and actual['final_weight']=='0.973000000000'

@pytest.mark.parametrize('optimized',[False,True])
@pytest.mark.parametrize('blocked',[False,True])
def test_real_subprocess_fixed_scenario_and_exclusive_artifacts(tmp_path,optimized,blocked):
    path=tmp_path/('new space '+SENTINEL)
    result=invoke(['--root',str(path)],optimized,blocked)
    assert result.returncode==0 and result.stderr==''
    assert SENTINEL not in result.stdout and 'Traceback' not in result.stdout
    strict_summary(json.loads(result.stdout))
    strict_summary(json.loads((path/'rehearsal-summary.json').read_text()))
    assert len((path/'rehearsal-summary.json').read_bytes())<=8192
    assert {p.name for p in path.iterdir()}=={'rehearsal-v2.sqlite','rehearsal-summary.json'}
    if os.name=='posix':
        assert stat.S_IMODE(path.stat().st_mode)==0o700
        assert stat.S_IMODE((path/'rehearsal-summary.json').stat().st_mode)==0o600
    before=snapshot(path)
    module=load()
    reply=module.fa.recover(str(path/'rehearsal-v2.sqlite'),ledger_uuid=module.UUID,account=module.ACCOUNT)
    assert reply.status=='HISTORY_ONLY' and reply.sequence==1 and reply.admission_blocked
    assert reply.execution_allowed is False and reply.purchase_gate is False
    with sqlite3.connect((path/'rehearsal-v2.sqlite').as_uri()+'?mode=ro',uri=True) as conn:
        for table in ('commits','attempts','contracts','decisions','checkpoints','marker_refs'):
            assert conn.execute('SELECT count(*) FROM '+table).fetchone()==(1,)
    assert snapshot(path)==before
    again=invoke(['--root',str(path)],optimized)
    assert again.returncode==2 and again.stdout=='' and again.stderr=='REHEARSAL_INPUT_REJECTED\n'
    assert snapshot(path)==before


def test_different_roots_same_semantics(tmp_path):
    one=invoke(['--root',str(tmp_path/'one')]);two=invoke(['--root',str(tmp_path/'two')])
    assert one.returncode==two.returncode==0 and one.stdout==two.stdout
    strict_summary(json.loads(one.stdout))

@pytest.mark.parametrize('mode',['absent','unknown','unknown_with_root','duplicate','extra','abbreviated','equals','help_extra'])
def test_closed_arguments_no_argv_echo(tmp_path,mode):
    path=str(tmp_path/SENTINEL)
    args={'absent':[], 'unknown':['--'+SENTINEL], 'unknown_with_root':['--root',path,'--'+SENTINEL],
        'duplicate':['--root',path,'--root',path], 'extra':['--root',path,SENTINEL],
        'abbreviated':['--ro',path], 'equals':['--root='+path], 'help_extra':['--help',SENTINEL]}[mode]
    result=invoke(args)
    assert (result.returncode,result.stdout,result.stderr)==(2,'','REHEARSAL_INPUT_REJECTED\n')
    assert list(tmp_path.iterdir())==[]

@pytest.mark.parametrize('pathmode',['dot','dotdot','relative','double','dotsegment','dotdotsegment','trailing','filesystem','checkout','missingparent','existingempty','existingfile'])
def test_root_refusals_without_data_effects(tmp_path,pathmode):
    destination=tmp_path/SENTINEL
    paths={'dot':'.','dotdot':'..','relative':SENTINEL,'double':str(tmp_path)+'//'+SENTINEL,
        'dotsegment':str(tmp_path)+'/./'+SENTINEL,'dotdotsegment':str(tmp_path)+'/../'+SENTINEL,
        'trailing':str(destination)+'/', 'filesystem':'/', 'checkout':str(ROOT),
        'missingparent':str(tmp_path/'absent'/SENTINEL), 'existingempty':str(destination),
        'existingfile':str(destination)}
    if pathmode=='existingempty':destination.mkdir()
    if pathmode=='existingfile':destination.write_text(SENTINEL)
    before=snapshot(tmp_path);names={p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*')}
    result=invoke(['--root',paths[pathmode]])
    assert (result.returncode,result.stdout,result.stderr)==(2,'','REHEARSAL_INPUT_REJECTED\n')
    assert snapshot(tmp_path)==before and {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*')}==names

@pytest.mark.parametrize('mode',['leaf','parent','grandparent'])
def test_symlink_component_refused_before_resolution(tmp_path,mode):
    real=tmp_path/'real';real.mkdir();link=tmp_path/'link'
    if mode=='leaf':link.symlink_to(real,target_is_directory=True);dest=link
    elif mode=='parent':link.symlink_to(real,target_is_directory=True);dest=link/SENTINEL
    else:
        (real/'sub').mkdir();link.symlink_to(real,target_is_directory=True);dest=link/'sub'/SENTINEL
    result=invoke(['--root',str(dest)])
    assert (result.returncode,result.stdout,result.stderr)==(2,'','REHEARSAL_INPUT_REJECTED\n')
    assert not (real/SENTINEL).exists() and not (real/'sub'/SENTINEL).exists()


def test_help_is_inert_and_path_free(tmp_path):
    result=invoke(['--help'])
    assert result.returncode==0 and result.stderr==''
    assert '--root' in result.stdout and '--help' in result.stdout and str(ROOT) not in result.stdout
    assert list(tmp_path.iterdir())==[]

@pytest.mark.parametrize('stage',['scenario','append','recover','summaryopen','summaryread'])
def test_failure_preserves_partial_root_without_success_or_leak(tmp_path,monkeypatch,stage):
    module=load();path=tmp_path/SENTINEL
    def failed(*args,**kw):
        print(SENTINEL);print(SENTINEL,file=sys.stderr);warnings.warn(SENTINEL)
        raise RuntimeError(SENTINEL)
    if stage=='scenario':monkeypatch.setattr(module,'scenario',failed)
    elif stage in ('append','recover'):monkeypatch.setattr(module.fa,stage,failed)
    elif stage=='summaryopen':
        original=module.os.open
        def open_file(name,*args,**kw):
            if str(name).endswith('rehearsal-summary.json'):return failed()
            return original(name,*args,**kw)
        monkeypatch.setattr(module.os,'open',open_file)
    else:
        original=module.Path.read_text
        def read_file(self,*args,**kw):
            if self.name=='rehearsal-summary.json':return failed()
            return original(self,*args,**kw)
        monkeypatch.setattr(module.Path,'read_text',read_file)
    out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):rc=module.main(['--root',str(path)])
    assert rc==3 and out.getvalue()=='' and err.getvalue()=='REHEARSAL_FAILED\n'
    assert path.is_dir();before=snapshot(path)
    with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):assert module.main(['--root',str(path)])==2
    assert snapshot(path)==before

@pytest.mark.parametrize('key,value',[('duration_s',True),('archive_sequence',True),('final_weight',.973),('purchase_gate',0),('hypothetical_intents','1')])
def test_summary_recheck_is_exact_type_not_python_coercion(key,value):
    module=load();bad=dict(EXPECTED);bad[key]=value
    with pytest.raises(module.RehearsalError,match='^REHEARSAL_FAILED$'):module.same_typed(bad,EXPECTED)


def test_boundary_scenarios_run_real_components_with_literal_expectations():
    module=load();result,context=module.scenario()
    assert result.state.phase_start_us==module.READY+5
    assert result.state.start_us==module.START
    assert result.state.preparation=='FINAL' and result.state.exposure=='NONE_FIXTURE'
    assert len(result.state.intents)==1 and len(result.state.ledger)==2
    assert result.state.economic_replay.replay.weights==tuple((n,'0.973000000000') for n in module.AGENT_IDS)
    for r in context.receipts:
        t=module.da.revalidate(r)['inputs']['trusted'];assert t['receipt_ttl_us']==30000000
    initial=module.receipt();events=[e for e in module.base_events(initial) if e['kind']!='analysis_complete']
    x=module.seal_and_run(events,module.expected_context(initial))
    assert x.state.preparation=='INITIAL_ANALYSIS' and x.state.reason=='PREPARATION_NOT_READY'


def test_source_has_no_essential_assert_or_sender_and_import_is_inert(tmp_path,monkeypatch):
    tree=ast.parse(SCRIPT.read_text())
    assert not any(isinstance(n,ast.Assert) for n in ast.walk(tree))
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.extend(a.name for a in node.names)
        elif isinstance(node,ast.ImportFrom):imports.append(node.module or '')
    assert not any(n.startswith(('subprocess','socket','requests','httpx','websockets','engine.execution','engine.application','engine.data','engine.jobs')) for n in imports)
    def blocked(*args,**kw):raise AssertionError('import side effect')
    monkeypatch.setattr(Path,'mkdir',blocked)
    module=load()
    assert callable(module.main) and not list(tmp_path.iterdir())


def test_root_value_missing_closed():
    result=invoke(['--root'])
    assert (result.returncode,result.stdout,result.stderr)==(2,'','REHEARSAL_INPUT_REJECTED\n')


def test_exclusive_root_does_not_chmod_parent(tmp_path):
    before=stat.S_IMODE(tmp_path.stat().st_mode)
    result=invoke(['--root',str(tmp_path/'mode-check')])
    assert result.returncode==0 and stat.S_IMODE(tmp_path.stat().st_mode)==before


def test_summary_semantic_reread_failure_never_prints_success(tmp_path,monkeypatch):
    module=load();old=module.Path.read_text
    def tamper(self,*args,**kw):
        if self.name=='rehearsal-summary.json':
            data=json.loads(old(self,*args,**kw));data['archive_sequence']=True
            return json.dumps(data)
        return old(self,*args,**kw)
    monkeypatch.setattr(module.Path,'read_text',tamper)
    out=io.StringIO();err=io.StringIO();path=tmp_path/SENTINEL
    with redirect_stdout(out),redirect_stderr(err):rc=module.main(['--root',str(path)])
    assert rc==3 and out.getvalue()=='' and err.getvalue()=='REHEARSAL_FAILED\n'
    assert (path/'rehearsal-summary.json').is_file()


def test_guard_checks_not_compiled_out_under_optimized_failure(tmp_path):
    wrapper=WRAPPER.replace("runpy.run_path(script,run_name='__main__')", """ns=runpy.run_path(script,run_name='under_test')
    ns['main'].__globals__['scenario']=lambda: (_ for _ in ()).throw(ValueError('PRIVATE_SENTINEL_7e93e'))
    raise SystemExit(ns['main'](sys.argv[1:]))""")
    path=tmp_path/SENTINEL
    result=subprocess.run([sys.executable,'-B','-O','-c',wrapper,str(SCRIPT),'--root',str(path)],cwd=ROOT,text=True,capture_output=True,timeout=60)
    assert (result.returncode,result.stdout,result.stderr)==(3,'','REHEARSAL_FAILED\n')
    assert path.is_dir() and list(path.iterdir())==[]
