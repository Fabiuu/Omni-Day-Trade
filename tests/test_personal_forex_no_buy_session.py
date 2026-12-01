"""Ownership proofs, fake clocks and actual finite subprocesses. No provider modules."""
import ast
from contextlib import redirect_stdout,redirect_stderr
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import threading
import time
import warnings

import pytest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'scripts'/'personal_forex_no_buy_session.py'
SENTINEL='PRIVATE_SESSION_SENTINEL_4bce'
FIXED=dict(version='PERSONAL_FOREX_NO_BUY_SESSION_V1',scope='LOCAL_RAM_ONLY_NO_INPUT',
    state='STOPPED_OBSERVED',work_state_before_stop='WAITING_FOR_VERIFIED_INPUT',
    stop_requested=True,stop_observed=True,worker_started=True,worker_finished=True,
    worker_joined=True,worker_alive=False,exposure='UNKNOWN',source_status='UNAVAILABLE',
    votes_status='UNAVAILABLE',settlement_status='UNAVAILABLE',phase_analysis_complete=False,
    final_available=False,rollover_allowed=False,hypothetical_intents=0,
    provider_no_buy_verified=False,execution_allowed=False,purchase_gate=False,live_ready=False,
    windows_validated=False,calibrated=False,restart_state='INITIAL_UNKNOWN_STOPPED')
WRAPPER=r'''
import socket,sys,runpy

def denied(*args,**kw):raise RuntimeError('SOCKET_BLOCKED')
for name in ('connect','connect_ex'):setattr(socket.socket,name,denied)
for name in ('create_connection','getaddrinfo','socket'):setattr(socket,name,denied)
script=sys.argv[1];sys.argv=[script]+sys.argv[2:]
try:
    runpy.run_path(script,run_name='__main__')
finally:
    if any(n=='engine' or n.startswith(('engine.','portable.','httpx','requests','websockets')) for n in sys.modules):
        raise RuntimeError('FORBIDDEN_IMPORT')
'''


def load():
    spec=importlib.util.spec_from_file_location('no_buy_session_under_test',SCRIPT)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module


def clock_values(*values):
    it=iter(values)
    return lambda:next(it)


def invoke(args,optimized=False,stdin=None):
    return subprocess.run([sys.executable,'-B']+(['-O'] if optimized else [])+['-c',WRAPPER,str(SCRIPT)]+args,
        input=stdin,cwd=ROOT,text=True,capture_output=True,timeout=60)


def check_summary(value,reason='DEADLINE'):
    assert set(value)==set(FIXED)|{'session_id','clock_epoch','stop_reason'}
    for k,v in FIXED.items():assert type(value[k]) is type(v) and value[k]==v
    assert value['stop_reason']==reason
    for k in ('session_id','clock_epoch'):
        assert type(value[k]) is str and len(value[k])==32 and set(value[k])<=set('0123456789abcdef')
    assert value['session_id']!=value['clock_epoch']


def snapshot(path):return {p.relative_to(path).as_posix():p.read_bytes() for p in path.rglob('*') if p.is_file()}

@pytest.mark.parametrize('optimized',[False,True])
@pytest.mark.parametrize('stdin',[None,'untrusted stdin '+SENTINEL])
def test_real_cli_short_deadline_ram_only_stdin_ignored(tmp_path,optimized,stdin):
    path=tmp_path/('new root '+SENTINEL);before=stat.S_IMODE(tmp_path.stat().st_mode)
    result=invoke(['--root',str(path)],optimized,stdin)
    assert result.returncode==0 and result.stderr=='' and SENTINEL not in result.stdout
    check_summary(json.loads(result.stdout));check_summary(json.loads((path/'session-summary.json').read_text()))
    assert {p.name for p in path.iterdir()}=={'session-summary.json'}
    assert stat.S_IMODE(tmp_path.stat().st_mode)==before
    if os.name=='posix':
        assert stat.S_IMODE(path.stat().st_mode)==0o700
        assert stat.S_IMODE((path/'session-summary.json').stat().st_mode)==0o600
    assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())
    previous=snapshot(path);repeat=invoke(['--root',str(path)],optimized)
    assert (repeat.returncode,repeat.stdout,repeat.stderr)==(2,'','SESSION_INPUT_REJECTED\n')
    assert snapshot(path)==previous

@pytest.mark.parametrize('elapsed',[2,900,1800])
def test_fake_clock_never_authorizes_any_phase_or_data(elapsed):
    module=load();report=module._run_session(_clock=clock_values(10,10+elapsed))
    check_summary(report)
    assert report['phase_analysis_complete'] is report['final_available'] is report['rollover_allowed'] is False


def test_cancel_and_restart_are_local_unknown_and_new_ids():
    module=load();one=module._run_session(_clock=lambda:1,_control=lambda:'CANCEL')
    two=module._run_session(_clock=lambda:1,_control=lambda:'CANCEL')
    check_summary(one,'CANCEL');check_summary(two,'CANCEL')
    assert one['session_id']!=two['session_id'] and one['clock_epoch']!=two['clock_epoch']
    state=module._State();assert state.state=='INITIAL_UNKNOWN_STOPPED' and state.exposure=='UNKNOWN'
    assert not state.ready.is_set() and not state.stop_observed.is_set() and state.worker_started is False

class IntChild(int):pass
class FloatChild(float):pass
@pytest.mark.parametrize('bad',[float('nan'),float('inf'),-1,True,'1',IntChild(2),FloatChild(2)])
def test_invalid_clock_drains_with_native_cleanup(bad):
    module=load();before={t.ident for t in threading.enumerate()}
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_clock=lambda:bad)
    assert {t.ident for t in threading.enumerate()}==before


def test_backwards_or_raising_clock_never_used_for_cleanup():
    module=load()
    for clock in (clock_values(10,9),clock_values()):
        with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):module._run_session(_clock=clock)
    assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())


def test_signal_sticky_before_ready_and_first_reason_not_overwritten():
    module=load();flag=[signal.SIGINT]
    def startup(state):
        state.stop_requested.wait(.1)  # owner sees scalar before real worker becomes ready
        module._worker(state)
    report=module._run_session(_clock=lambda:1,_signal_flag=flag,_target=startup)
    check_summary(report,'SIGINT')


def test_captured_sigint_during_deadline_clock_wins():
    module=load();flag=[None];calls=[]
    def clock():
        calls.append(1)
        if len(calls)==2:flag[0]=signal.SIGINT;return 1800
        return 0
    check_summary(module._run_session(_clock=clock,_signal_flag=flag),'SIGINT')


def test_finished_alone_is_not_ack_or_started_ready():
    module=load()
    def failed_start(state):state.finished.set()
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_target=failed_start)
    def no_ack(state):
        state.worker_started=True;state.state='WAITING_FOR_VERIFIED_INPUT';state.ready.set()
        state.stop_requested.wait(1);state.finished.set()
    with pytest.raises(module.SessionError,match='^SESSION_STOP_UNCONFIRMED$'):
        module._run_session(_clock=lambda:1,_control=lambda:'CANCEL',_target=no_ack)


def test_startup_failure_and_join_timeout_do_not_claim_stop():
    module=load()
    class FakeThread:
        def __init__(self,**kw):self.kw=kw
        def start(self):raise RuntimeError(SENTINEL)
        def join(self,timeout):raise AssertionError('not started')
        def is_alive(self):return False
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_thread_factory=FakeThread)
    class AliveThread:
        def __init__(self,target,args,**kw):self.state=args[0];self.joined=[]
        def start(self):
            self.state.worker_started=True;self.state.state='WAITING_FOR_VERIFIED_INPUT';self.state.ready.set()
        def join(self,timeout):self.joined.append(timeout)
        def is_alive(self):return True
    with pytest.raises(module.SessionError,match='^SESSION_STOP_UNCONFIRMED$'):
        module._run_session(_thread_factory=AliveThread,_clock=lambda:1,_control=lambda:'CANCEL')
    # No real uncooperative thread is created by either fault simulation.


def test_startup_timeout_still_stops_cooperative_worker(tmp_path,monkeypatch):
    module=load();monkeypatch.setattr(module,'STARTUP_SECONDS',.05)
    def waiting_start(state):
        state.stop_requested.wait(1);state.finished.set()
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_target=waiting_start)
    assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())


def test_worker_and_owner_exceptions_cleanup_without_false_summary():
    module=load()
    def failed_control():raise RuntimeError(SENTINEL)
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_clock=lambda:1,_control=failed_control)
    assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())

@pytest.mark.skipif(os.name!='posix',reason='actual POSIX signals; no Windows assertion')
@pytest.mark.parametrize('number,reason,rc',[(signal.SIGINT,'SIGINT',130),(signal.SIGTERM,'SIGTERM',143)])
def test_actual_signal_only_after_harness_proves_ready_and_handlers(tmp_path,number,reason,rc):
    # The observer exists only in this harness; production never writes READY or extra artifacts.
    wrapper=WRAPPER.replace("runpy.run_path(script,run_name='__main__')", """ns=runpy.run_path(script,run_name='under_test')
    original=ns['_run_session']
    def observed(**kw):
        def ready():
            import os
            os.write(2,b'READY\\n')
        return original(_ready_observer=ready,**kw)
    ns['main'].__globals__['_run_session']=observed
    raise SystemExit(ns['main'](sys.argv[1:]))""")
    path=tmp_path/'signalled'
    proc=subprocess.Popen([sys.executable,'-B','-c',wrapper,str(SCRIPT),'--root',str(path)],cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        available,_,_=select.select([proc.stderr],[],[],5)
        assert available and proc.stderr.readline()=='READY\n'
        proc.send_signal(number)
        out,err=proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:proc.kill();proc.wait(timeout=5)
    assert proc.returncode==rc and err==''
    check_summary(json.loads(out),reason)
    check_summary(json.loads((path/'session-summary.json').read_text()),reason)

@pytest.mark.parametrize('mode',['missing','value_missing','unknown','unknownroot','duplicate','extra','abbrev','equals','helpextra'])
def test_closed_arg_grammar_no_echo(tmp_path,mode):
    path=str(tmp_path/SENTINEL)
    args={'missing':[],'value_missing':['--root'],'unknown':['--'+SENTINEL],
        'unknownroot':['--root',path,'--'+SENTINEL],'duplicate':['--root',path,'--root',path],
        'extra':['--root',path,SENTINEL],'abbrev':['--ro',path],
        'equals':['--root='+path],'helpextra':['--help',SENTINEL]}[mode]
    result=invoke(args)
    assert (result.returncode,result.stdout,result.stderr)==(2,'','SESSION_INPUT_REJECTED\n')
    assert list(tmp_path.iterdir())==[]

@pytest.mark.parametrize('mode',['dot','dotdot','relative','double','dotsegment','dotdotsegment','trailing','filesystem','checkout','missingparent','existing','file'])
def test_closed_root_refusals(tmp_path,mode):
    path=tmp_path/SENTINEL
    inputs={'dot':'.','dotdot':'..','relative':SENTINEL,'double':str(tmp_path)+'//'+SENTINEL,
        'dotsegment':str(tmp_path)+'/./'+SENTINEL,'dotdotsegment':str(tmp_path)+'/../'+SENTINEL,
        'trailing':str(path)+'/', 'filesystem':'/', 'checkout':str(ROOT),
        'missingparent':str(tmp_path/'absent'/SENTINEL),'existing':str(path),'file':str(path)}
    if mode=='existing':path.mkdir()
    if mode=='file':path.write_text(SENTINEL)
    before=snapshot(tmp_path);names={str(p) for p in tmp_path.rglob('*')}
    result=invoke(['--root',inputs[mode]])
    assert (result.returncode,result.stdout,result.stderr)==(2,'','SESSION_INPUT_REJECTED\n')
    assert snapshot(tmp_path)==before and {str(p) for p in tmp_path.rglob('*')}==names

@pytest.mark.parametrize('mode',['leaf','parent'])
def test_symlink_refused_before_resolving_destination(tmp_path,mode):
    real=tmp_path/'real';real.mkdir();link=tmp_path/'link';link.symlink_to(real,target_is_directory=True)
    path=link if mode=='leaf' else link/SENTINEL
    result=invoke(['--root',str(path)])
    assert (result.returncode,result.stdout,result.stderr)==(2,'','SESSION_INPUT_REJECTED\n')
    assert list(real.iterdir())==[]


def test_help_and_import_have_no_root_or_thread_effect(tmp_path,monkeypatch):
    result=invoke(['--help']);assert result.returncode==0 and result.stderr=='' and str(ROOT) not in result.stdout
    def blocked(*args,**kw):raise AssertionError('unexpected import effect')
    monkeypatch.setattr(Path,'mkdir',blocked);monkeypatch.setattr(threading.Thread,'start',blocked)
    module=load();assert callable(module.main) and list(tmp_path.iterdir())==[]

@pytest.mark.parametrize('stage',['run','write','read','typed'])
def test_failure_after_join_preserves_partial_and_suppresses_paths(tmp_path,monkeypatch,stage):
    module=load();path=tmp_path/SENTINEL
    original_run=module._run_session
    def run(**kw):return original_run(_clock=lambda:1,_control=lambda:'CANCEL',**kw)
    monkeypatch.setattr(module,'_run_session',run)
    def fail(*args,**kw):
        assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())
        print(SENTINEL);print(SENTINEL,file=sys.stderr);warnings.warn(SENTINEL)
        raise RuntimeError(SENTINEL)
    if stage=='run':monkeypatch.setattr(module,'_run_session',fail)
    elif stage=='write':monkeypatch.setattr(module.os,'open',fail)
    else:
        original=module.Path.read_text
        def read(self,*args,**kw):
            if stage=='read':return fail()
            report=json.loads(original(self,*args,**kw));report['hypothetical_intents']=False
            return json.dumps(report)
        monkeypatch.setattr(module.Path,'read_text',read)
    prior={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):rc=module.main(['--root',str(path)])
    assert (rc,out.getvalue(),err.getvalue())==(3,'','SESSION_FAILED\n')
    assert {s:signal.getsignal(s) for s in prior}==prior and path.is_dir()
    old=snapshot(path);again=invoke(['--root',str(path)])
    assert again.returncode==2 and snapshot(path)==old


def test_signal_handler_scalar_only_and_no_essential_assert_or_live_import():
    tree=ast.parse(SCRIPT.read_text());assert not any(isinstance(n,ast.Assert) for n in ast.walk(tree))
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.extend(a.name for a in node.names)
        elif isinstance(node,ast.ImportFrom):imports.append(node.module or '')
    assert all(n in sys.stdlib_module_names for n in imports)
    handler=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='record_signal')
    assert not any(isinstance(n,ast.Call) for n in ast.walk(handler))
    assert not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='sleep' for n in ast.walk(tree))


def test_repeated_signal_during_drain_preserves_first_reason():
    module=load();flag=[signal.SIGINT]
    def draining(state):
        state.worker_started=True;state.state='WAITING_FOR_VERIFIED_INPUT';state.ready.set()
        state.stop_requested.wait(1)
        flag[0]=signal.SIGTERM  # subsequent flag cannot change reason already owned
        state.stop_observed.set();state.work_state_before_stop=state.state;state.finished.set()
    report=module._run_session(_clock=lambda:1,_signal_flag=flag,_target=draining)
    check_summary(report,'SIGINT')


def test_signals_during_summary_do_not_restart_or_abort_joined_owner(tmp_path,monkeypatch):
    module=load();original_run=module._run_session;original_open=module.os.open;calls=[]
    def run(**kw):
        calls.append('worker')
        return original_run(_clock=clock_values(0,3),**kw)
    def write(*args,**kw):
        assert not any(t.name=='forex-no-input-session' for t in threading.enumerate())
        for number in (signal.SIGINT,signal.SIGTERM,signal.SIGINT):
            signal.getsignal(number)(number,None)
        return original_open(*args,**kw)
    monkeypatch.setattr(module,'_run_session',run);monkeypatch.setattr(module.os,'open',write)
    out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):rc=module.main(['--root',str(tmp_path/'write-signals')])
    assert rc==0 and err.getvalue()=='' and calls==['worker']
    check_summary(json.loads(out.getvalue()))


def test_no_stop_success_when_only_finished_joined_but_no_ack(tmp_path,monkeypatch):
    module=load()
    def unconfirmed(**kw):raise module.SessionError('SESSION_STOP_UNCONFIRMED')
    monkeypatch.setattr(module,'_run_session',unconfirmed)
    path=tmp_path/SENTINEL;out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):rc=module.main(['--root',str(path)])
    assert (rc,out.getvalue(),err.getvalue())==(3,'','SESSION_STOP_UNCONFIRMED\n')
    assert path.is_dir() and list(path.iterdir())==[]


def test_clock_starts_only_after_ready_and_session_predates_handlers(tmp_path,monkeypatch):
    module=load();state=module._State();observations=[]
    def clock():
        assert state.ready.is_set() and state.worker_started
        observations.append(1)
        return 100 if len(observations)==1 else 102
    check_summary(module._run_session(_state=state,_clock=clock))
    assert len(observations)==2
    factory=module._State;created=[];original_signal=module.signal.signal
    def make_state():
        new=factory();created.append(new);return new
    def install(number,handler):
        assert len(created)==1
        return original_signal(number,handler)
    original_run=module._run_session
    def run(**kw):return original_run(_clock=clock_values(1,3),**kw)
    monkeypatch.setattr(module,'_State',make_state);monkeypatch.setattr(module.signal,'signal',install)
    monkeypatch.setattr(module,'_run_session',run)
    with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
        assert module.main(['--root',str(tmp_path/'state-before-handler')])==0


def test_invalid_clock_uses_fixed_native_join_timeout():
    module=load();joined=[]
    class Controlled:
        def __init__(self,target,args,**kw):self.state=args[0]
        def start(self):
            self.state.worker_started=True;self.state.state='WAITING_FOR_VERIFIED_INPUT';self.state.ready.set()
        def join(self,timeout):
            assert self.state.stop_requested.is_set()
            joined.append(timeout)
        def is_alive(self):return False
    with pytest.raises(module.SessionError,match='^SESSION_FAILED$'):
        module._run_session(_clock=lambda:float('nan'),_thread_factory=Controlled)
    assert joined==[1.0]


def test_optimized_invalid_clock_fails_without_assert_dependency():
    code='''import runpy,sys
ns=runpy.run_path(sys.argv[1],run_name='under_test')
try:ns['_run_session'](_clock=lambda:True)
except ns['SessionError'] as error:
    if str(error)!='SESSION_FAILED':raise SystemExit(7)
else:raise SystemExit(8)
'''
    result=subprocess.run([sys.executable,'-B','-O','-c',code,str(SCRIPT)],text=True,capture_output=True,timeout=10)
    assert (result.returncode,result.stdout,result.stderr)==(0,'','')
