"""Offline process ownership/IPC/transport tests. Never contacts external endpoints."""
import ast
import asyncio
from contextlib import redirect_stdout,redirect_stderr
import io
import json
import os
from pathlib import Path
import runpy
import signal
import shutil
import stat
import subprocess
import sys
import time

import pytest
from engine.data import forex_public_catalog_process as p

ROOT=Path(__file__).resolve().parents[1]
CHILD=ROOT/'scripts/forex_public_catalog_child.py'
CLI=ROOT/'scripts/forex_public_catalog_once.py'
SENTINEL='PRIVATE_PROCESS_SENTINEL_615b'
FAKE=r'''
import os,sys,json,time,pathlib,hashlib
root=pathlib.Path(sys.argv[1]);mode=sys.argv[2]
context=json.loads((root/'parent-session.json').read_text())
def write(name,value):
 # Publicacao atomica como o child real (staged .part + rename): o pai faz
 # poll de existencia a cada 25ms e le o arquivo em seguida; escrita direta
 # expoe o arquivo vazio entre open e flush, e sob carga o pai le b'' e o
 # run falha com CATALOG_PROCESS_FAILED (flake #176, 0,371s, sem deadline).
 data=json.dumps(value,separators=(',',':')).encode();part=root/(name+'.part')
 fd=os.open(str(part),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as stream:stream.write(data)
 if (root/name).exists():raise RuntimeError('duplicate publish')
 os.rename(part,root/name)
if mode=='startfail':raise SystemExit(4)
if mode=='errdiag':write('child-error.json',dict(version=context['version'],stage='env',error_class='ImportError'));raise SystemExit(3)
if mode=='errdiag-bad':write('child-error.json',dict(version=context['version'],stage='bogus',error_class='ImportError'));raise SystemExit(3)
if mode=='no-ready':
 while not (root/'parent-stop.json').exists():time.sleep(.025)
 raise SystemExit(3)
ready=time.monotonic_ns()//1000
if mode=='bad-clock':ready=2**53
write('child-ready.json',dict(context,child_us=ready))
while not (root/'parent-go.json').exists():
 if (root/'parent-stop.json').exists():raise SystemExit(3)
 time.sleep(.025)
go=json.loads((root/'parent-go.json').read_text())
if mode=='hang':
 while True:time.sleep(.025)
if mode=='cooperative':
 while not (root/'parent-stop.json').exists():time.sleep(.025)
 raise SystemExit(3)
row=dict(exchange_is_open=1,is_trading_suspended=0,market='forex',pip_size=.0001,subgroup='none',submarket='major_pairs',trade_count=1,underlying_symbol='frxEURUSD',underlying_symbol_name='EUR/USD',underlying_symbol_type='forex')
raw=json.dumps(dict(active_symbols=[row],echo_req=dict(active_symbols='full',req_id=1),msg_type='active_symbols',req_id=1)).encode()
if mode=='invalid':raw=b'{}'
fd=os.open(str(root/'catalog-response.bin'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as stream:stream.write(raw)
result=dict(context,code='OK',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),received_us=time.monotonic_ns()//1000,receipt_utc_ms=time.time_ns()//1000000,closed_confirmed=True)
if mode=='hash':result['sha256']='0'*64
if mode=='ids':result['session']='0'*32
if mode=='closed':result['closed_confirmed']=False
if mode=='future':result['received_us']=go['deadline_us']+1
write('child-result.json',result)
if mode=='late':
 while True:time.sleep(.025)
'''


def _encerra(proc,timeout):
    """Espera o processo filho terminar; em estouro mata, le tudo e falha com returncode/stdout/stderr."""
    try:return proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill();out,err=proc.communicate()
        raise AssertionError(('processo nao terminou',proc.returncode,out,err))


def _espera_go(proc,path,timeout=30):
    end=time.monotonic()+timeout
    while not path.exists():
        if proc.poll() is not None or time.monotonic()>=end:
            if proc.poll() is None:proc.kill()
            out,err=proc.communicate()
            raise AssertionError(('GO ausente',path.name,proc.returncode,out,err))
        time.sleep(.025)


def load_child():return runpy.run_path(str(CHILD),run_name='child_under_test')
def load_cli():return runpy.run_path(str(CLI),run_name='cli_under_test')
def fake_owner(tmp_path,mode='ok',**kw):
    fake=tmp_path/'fake.py';fake.write_text(FAKE)
    root=p.new_root(str(tmp_path/'root'))
    owner=p.CatalogProcessOwner(root,_test_command=[sys.executable,'-I','-B',str(fake),str(root),mode],**kw)
    return owner


def test_real_fake_child_ready_go_reap_and_offline_provenance(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path)
    original=p._read
    def read(path,cap):
        if path.name in ('catalog-response.bin','child-result.json'):
            assert owner._reaped and owner.proc.returncode==0
        return original(path,cap)
    monkeypatch.setattr(p,'_read',read)
    result=owner.run()
    assert result['provenance']=='TEST_TRANSPORT_ONLY' and result['public_socket_observed'] is False
    assert result['inner_provenance']=='OFFLINE_TEST_BYTES' and result['child_reaped'] is True
    assert result['forex_count']==1 and result['exposure']=='UNKNOWN'
    assert result['work_state']=='WAITING_FOR_VERIFIED_INPUT'
    for field in ('source_ttl_verified','account_eligibility_verified','contract_900s_verified',
            'provider_no_buy_verified','execution_allowed','purchase_gate','live_ready','windows_validated','calibrated'):
        assert result[field] is False
    assert owner.proc.poll()==0 and owner not in p._UNCONFIRMED_OWNERS
    published=p.publish_summary(owner,result,[None]);assert published==result
    assert json.loads((owner.root/'acquisition-summary.json').read_text())==result
    with pytest.raises(p.CatalogProcessError):owner.run()
    if os.name=='posix':
        assert stat.S_IMODE(owner.root.stat().st_mode)==0o700
        assert all(stat.S_IMODE(x.stat().st_mode)==0o600 for x in owner.root.iterdir())


@pytest.mark.parametrize('mode',['startfail','hash','ids','closed','future','invalid','bad-clock'])
def test_real_fake_failures_never_publish_success(tmp_path,mode):
    owner=fake_owner(tmp_path,mode)
    with pytest.raises(p.CatalogProcessError):owner.run()
    assert owner._reaped and owner.proc.poll() is not None
    assert not (owner.root/'acquisition-summary.json').exists()
    if mode=='bad-clock':assert not (owner.root/'parent-go.json').exists()


@pytest.mark.parametrize('mode,expect',[('errdiag',True),('errdiag-bad',False)])
def test_child_error_class_surfaced_in_parent_diag(tmp_path,mode,expect):
    owner=fake_owner(tmp_path,mode)
    with pytest.raises(p.CatalogProcessError) as caught:owner.run()
    assert str(caught.value)=='CATALOG_PROCESS_FAILED'
    diag=owner.root/'parent-diag.json'
    assert diag.exists() is expect
    if expect:
        value=json.loads(diag.read_text())
        assert value==dict(version=p.VERSION,session=owner.session,error='CATALOG_PROCESS_FAILED',
            child_stage='env',child_error_class='ImportError')


def test_real_child_env_gate_failure_diagnosed(tmp_path,monkeypatch):
    monkeypatch.setattr(p,'child_environment',lambda root:{})
    owner=p.CatalogProcessOwner(p.new_root(str(tmp_path/'root')))
    with pytest.raises(p.CatalogProcessError):owner.run()
    value=json.loads((owner.root/'parent-diag.json').read_text())
    assert value['child_stage']=='env' and value['child_error_class'] in ('ChildError','ImportError')


@pytest.mark.parametrize('mode',['hang','late','no-ready'])
def test_real_owned_child_timeout_reaped_without_late_acceptance(tmp_path,monkeypatch,mode):
    # Janelas 1,0s (ordem registrada 03/12, #130): o que esta sob teste e a
    # LOGICA de timeout/limpeza, nao o valor 0,1 - janela apertada + spawn
    # real sob CI compartilhada = flake. Producao intacta (3,0/1,0/10s).
    monkeypatch.setattr(p,'BUDGET_US',1000000)
    if mode=='no-ready':monkeypatch.setattr(p,'STARTUP',1.0)
    monkeypatch.setattr(p,'DRAIN',1.0)
    owner=fake_owner(tmp_path,mode)
    try:
        with pytest.raises(p.CatalogProcessError):owner.run()
        assert owner._reaped and owner.proc.poll() is not None
        assert not (owner.root/'acquisition-summary.json').exists()
        if mode in ('hang','late'):assert owner._forced
    finally:
        if owner.proc is not None and owner.proc.poll() is None:owner.proc.kill();owner.proc.wait(5)


@pytest.mark.parametrize('number',[signal.SIGINT,signal.SIGTERM])
def test_signal_before_ready_sticky_cleanup_and_no_go(tmp_path,number):
    owner=fake_owner(tmp_path,'cooperative')
    with pytest.raises(p.CatalogProcessError):owner.run([number])
    assert owner.reason in ('SIGINT','SIGTERM') and owner._reaped
    assert not (owner.root/'parent-go.json').exists()


def test_final_parser_time_exhaustion_refused(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path)
    original=p.parse_catalog_receipt
    def expensive(*args,**kwargs):
        result=original(*args,**kwargs)
        owner._clock=lambda:kwargs['checked_us']+20000000
        return result
    monkeypatch.setattr(p,'parse_catalog_receipt',expensive)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_LATE_RESPONSE'):owner.run()
    assert owner._reaped and not (owner.root/'acquisition-summary.json').exists()


def test_signal_during_parser_wins_over_complete_result(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path);flag=[None];original=p.parse_catalog_receipt
    def parser(*args,**kwargs):
        result=original(*args,**kwargs);flag[0]=signal.SIGINT;return result
    monkeypatch.setattr(p,'parse_catalog_receipt',parser)
    with pytest.raises(p.CatalogProcessError):owner.run(flag)
    assert owner.reason=='SIGINT' and owner._reaped
    assert not (owner.root/'acquisition-summary.json').exists()


def test_summary_write_pending_signal_suppresses_result(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path);result=owner.run();flag=[None];original=p._publish
    def publish(*args,**kw):
        value=original(*args,**kw);flag[0]=signal.SIGTERM;return value
    monkeypatch.setattr(p,'_publish',publish)
    with pytest.raises(p.CatalogProcessError):p.publish_summary(owner,result,flag)
    assert owner._reaped


class Stuck:
    returncode=None
    def __init__(self):self.actions=[]
    def poll(self):return None
    def wait(self,timeout):self.actions.append(('wait',timeout));raise subprocess.TimeoutExpired('owned',timeout)
    def terminate(self):self.actions.append('terminate')
    def kill(self):self.actions.append('kill')


def test_unconfirmed_retains_handle_and_no_second_launch(tmp_path,monkeypatch):
    root=p.new_root(str(tmp_path/'root'));handle=Stuck();calls=[]
    def launch(*a,**kw):calls.append(1);return handle
    owner=p.CatalogProcessOwner(root,_popen=launch);monkeypatch.setattr(p,'STARTUP',0)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_PROCESS_CLEANUP_UNCONFIRMED') as err:owner.run()
    assert err.value.owner is owner and owner.proc is handle and owner in p._UNCONFIRMED_OWNERS
    assert 'terminate' in handle.actions and 'kill' in handle.actions
    with pytest.raises(p.CatalogProcessError):owner.run()
    assert calls==[1]
    p._UNCONFIRMED_OWNERS.remove(owner) # controlled fake, no process exists


def test_start_without_handle_retained_no_retry(tmp_path):
    root=p.new_root(str(tmp_path/'root'));calls=[]
    def launch(*a,**kw):calls.append(1);raise OSError(SENTINEL)
    owner=p.CatalogProcessOwner(root,_popen=launch)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_PROCESS_START_UNCONFIRMED'):owner.run()
    assert owner in p._UNCONFIRMED_OWNERS and owner.proc is None
    with pytest.raises(p.CatalogProcessError):owner.run()
    assert len(calls)==1
    p._UNCONFIRMED_OWNERS.remove(owner)


def test_cli_unconfirmed_retains_owner_reference(tmp_path,monkeypatch):
    cli=load_cli();handles=[]
    def factory(root):
        owner=p.CatalogProcessOwner(root,_popen=lambda *a,**kw:Stuck());handles.append(owner);return owner
    monkeypatch.setattr(p,'STARTUP',0)
    out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):
        rc=cli['main'](['--root',str(tmp_path/'root'),'--fetch-public-catalog-once'],_owner_factory=factory)
    assert rc==3 and out.getvalue()=='' and err.getvalue()=='CATALOG_PROCESS_CLEANUP_UNCONFIRMED\n'
    assert handles[0] in cli['_CLI_OWNERS'] and handles[0] in p._UNCONFIRMED_OWNERS
    p._UNCONFIRMED_OWNERS.remove(handles[0]);cli['_CLI_OWNERS'].clear()


@pytest.mark.parametrize('args',[[],['--root'],['--help','x'],['--root','relative','--fetch-public-catalog-once'],
    ['--root=x','--fetch-public-catalog-once'],['--root','x','--force']])
def test_cli_grammar_before_effects(args,tmp_path):
    cli=load_cli()
    def forbidden(*args):raise AssertionError('started')
    out=io.StringIO();err=io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):rc=cli['main'](args,_owner_factory=forbidden)
    assert rc==2 and out.getvalue()=='' and err.getvalue()=='CATALOG_PROCESS_INPUT_REJECTED\n'
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize('raw',['.','..','relative','/','//tmp/x','/tmp/./x','/tmp/x/'])
def test_root_grammar(raw):
    with pytest.raises(p.CatalogProcessError,match='CATALOG_PROCESS_INPUT_REJECTED'):p.new_root(raw)


def test_roots_existing_missing_symlink(tmp_path):
    real=tmp_path/'real';real.mkdir();link=tmp_path/'link';link.symlink_to(real,target_is_directory=True)
    for root in (real,link,link/'leaf',tmp_path/'absent'/'leaf',ROOT):
        with pytest.raises(p.CatalogProcessError):p.new_root(str(root))
    assert list(real.iterdir())==[]


@pytest.mark.parametrize('kind',['symlink','fifo','directory','large','hardlink'])
def test_read_regular_caps_prevent_blocking_special_file(tmp_path,kind):
    path=tmp_path/'packet'
    if kind=='symlink':path.symlink_to(tmp_path/'target')
    elif kind=='fifo':os.mkfifo(path)
    elif kind=='directory':path.mkdir()
    elif kind=='large':path.write_bytes(b'x'*513)
    else:
        path.write_text('x');os.link(path,tmp_path/'alias')
    with pytest.raises((p.CatalogProcessError,FileNotFoundError)):p._read(path,512)


@pytest.mark.parametrize('raw',[b'{"x":1,"x":2}',b'{"x":NaN}',b'[[[[[0]]]]]'])
def test_control_json_duplicate_constant_depth(raw):
    with pytest.raises(p.CatalogProcessError):p._json(raw)


def test_clean_environment_not_proxy_or_secret_inheritance(tmp_path,monkeypatch):
    for key in ('HTTPS_PROXY','WSS_PROXY','SSLKEYLOGFILE','PYTHONPATH','TOKEN'):
        monkeypatch.setenv(key,SENTINEL)
    env=p.child_environment(tmp_path)
    assert env['WEBSOCKETS_MAX_FRAGMENTS']=='64'
    assert SENTINEL not in str(env) and not any(k in env for k in ('HTTPS_PROXY','WSS_PROXY','TOKEN','PYTHONPATH'))


def test_transport_exact_kwargs_text_and_closed_success(monkeypatch):
    child=load_child();observed={};events=[]
    class Transport:
        def abort(self):events.append('abort')
    class Connection:
        transport=Transport()
        protocol=type('P',(),{'close_sent':None,'close_rcvd':None})()
        async def send(self,value):events.append(('send',value))
        async def recv(self):return '{}'
        async def close(self):events.append('close');self.protocol.close_sent=object()
        async def wait_closed(self):events.append('wait_closed');self.protocol.close_rcvd=object()
    async def connect(endpoint,**kw):observed.update(endpoint=endpoint,**kw);return Connection()
    raw,received,utc=asyncio.run(child['_receive'](time.monotonic_ns()//1000+10000000,lambda:False,_connect=connect))
    assert raw==b'{}' and type(received) is int and type(utc) is int
    assert observed['endpoint']==p.ENDPOINT
    for key in ('proxy','compression','ping_interval','ping_timeout','additional_headers','origin','subprotocols','user_agent_header'):
        assert observed[key] is None
    assert observed['max_queue']==(2,1) and observed['max_size']==262144
    assert observed['ssl'].check_hostname and observed['ssl'].verify_mode!=0
    assert events==[('send',p.REQUEST),'close','wait_closed']


@pytest.mark.parametrize('message',[b'{}','x'*262145])
def test_transport_binary_or_oversize_aborts(message):
    child=load_child();events=[]
    class Conn:
        transport=type('T',(),{'abort':lambda self:events.append('abort')})()
        async def send(self,value):pass
        async def recv(self):return message
    async def factory(*a,**kw):return Conn()
    with pytest.raises(child['ChildError']):
        asyncio.run(child['_receive'](time.monotonic_ns()//1000+1000000,lambda:False,_connect=factory))
    assert events==['abort']


def test_transport_close_frame_withheld_fails_and_aborts():
    child=load_child();events=[]
    class Conn:
        transport=type('T',(),{'abort':lambda self:events.append('abort')})()
        protocol=type('P',(),{'close_sent':None,'close_rcvd':None})()
        async def send(self,value):pass
        async def recv(self):return '{}'
        async def close(self):self.protocol.close_sent=object()
        async def wait_closed(self):pass # peer close frame never arrives
    async def factory(*a,**kw):return Conn()
    with pytest.raises(child['ChildError']):
        asyncio.run(child['_receive'](time.monotonic_ns()//1000+1000000,lambda:False,_connect=factory))
    assert events==['abort']
def test_transport_close_sent_missing_also_fails():
    child=load_child();events=[]
    class Conn:
        transport=type('T',(),{'abort':lambda self:events.append('abort')})()
        protocol=type('P',(),{'close_sent':None,'close_rcvd':None})()
        async def send(self,value):pass
        async def recv(self):return '{}'
        async def close(self):pass # no close frame left the client
        async def wait_closed(self):self.protocol.close_rcvd=object()
    async def factory(*a,**kw):return Conn()
    with pytest.raises(child['ChildError']):
        asyncio.run(child['_receive'](time.monotonic_ns()//1000+1000000,lambda:False,_connect=factory))
    assert events==['abort']
def test_child_stop_cancels_fetch_no_success():
    child=load_child();calls=[]
    async def fetch(*a):
        try:await asyncio.sleep(10)
        finally:calls.append('cancelled')
    count=[0]
    def stopped():count[0]+=1;return count[0]>1
    with pytest.raises(child['ChildError']):
        asyncio.run(child['_fetch_or_stop'](time.monotonic_ns()//1000+1000000,stopped,_fetch=fetch))
    assert calls==['cancelled']


def test_import_help_ast_without_production_asserts_or_live_imports(tmp_path):
    for file in (ROOT/'engine/data/forex_public_catalog_process.py',CHILD,CLI):
        tree=ast.parse(file.read_text());assert not any(isinstance(n,ast.Assert) for n in ast.walk(tree))
    code='import runpy; ns=runpy.run_path('+repr(str(CLI))+',run_name="inert"); raise SystemExit(ns["main"](["--help"]))'
    result=subprocess.run([sys.executable,'-B','-O','-c',code],cwd=tmp_path,text=True,capture_output=True,timeout=10)
    assert result.returncode==0 and result.stderr=='' and list(tmp_path.iterdir())==[]


LOOPBACK=r'''
import asyncio,runpy,sys,time,json,socket
child=runpy.run_path(sys.argv[1],run_name='loopback_harness');mode=sys.argv[2]
from websockets.asyncio.server import serve
from websockets.http11 import Response
from websockets.datastructures import Headers
from websockets.asyncio.messages import MAX_FRAGMENTS
if MAX_FRAGMENTS!=64:raise SystemExit(20)
# Constrain test DNS/connections to the harness loopback, never production endpoint.
original=socket.getaddrinfo
def local(host,*args,**kw):
 if host not in ('127.0.0.1','localhost'):raise AssertionError('non-loopback DNS')
 return original(host,*args,**kw)
socket.getaddrinfo=local
requests=[];pongs=[];handshakes=[]
async def handler(ws):
 try:
  requests.append(await ws.recv())
  if mode=='text':await ws.send('{}')
  elif mode=='binary':await ws.send(b'{}')
  elif mode=='oversize':await ws.send('x'*262145)
  elif mode=='fragment64':await ws.send(['{']+[' ']*61+['}'])
  elif mode=='fragment65':await ws.send(['{']+[' ']*62+['}'])
  elif mode=='control-flood':
   for i in range(100):
    pong=await ws.ping(str(i).encode());await pong;pongs.append(1);await asyncio.sleep(.005)
  elif mode=='closehang':await asyncio.sleep(1)
 except Exception:pass
async def process_request(conn,request):
 handshakes.append(1)
 if mode=='redirect':return Response(302,'Found',Headers({'Location':location}),b'')
async def main():
 global location
 async with serve(handler,'127.0.0.1',0,compression=None,process_request=process_request,ping_interval=None) as server:
  port=server.sockets[0].getsockname()[1];location=f'ws://127.0.0.1:{port}/other'
  async def factory(endpoint,**kw):
   if endpoint!=child['ENDPOINT']:raise AssertionError('endpoint drift')
   if kw['proxy'] is not None:raise AssertionError('proxy active')
   kw['ssl']=None # harness-only plain loopback transport, not production TLS
   return await child['_connector_type']()(f'ws://127.0.0.1:{port}/',**kw)
  success=False
  try:
   raw,_,_=await child['_receive'](time.monotonic_ns()//1000+200000,lambda:False,_connect=factory)
   success=True
   if mode in ('text','fragment64') and json.loads(raw)!={}:raise AssertionError('wrong payload')
  except Exception:pass
  if success!=(mode in ('text','fragment64')):raise AssertionError((mode,success))
  if mode=='redirect' and len(handshakes)!=1:raise AssertionError('redirect followed')
  if mode!='redirect' and requests!=[child['REQUEST']]:raise AssertionError('application sends not one')
  if mode=='control-flood' and not pongs:raise AssertionError('no automatic control response observed')
asyncio.run(main())
'''


@pytest.mark.parametrize('mode',['text','binary','oversize','fragment64','fragment65','redirect','control-flood','closehang'])
def test_real_loopback_transport_only_not_broker(mode):
    env=dict(os.environ,WEBSOCKETS_MAX_FRAGMENTS='64',HTTPS_PROXY='http://invalid.example:1')
    result=subprocess.run([sys.executable,'-I','-B','-c',LOOPBACK,str(CHILD),mode],
        env=env,text=True,capture_output=True,timeout=10)
    assert result.returncode==0,result.stderr
    assert result.stdout==''


LOOPBACK_TLS=r'''
import asyncio,runpy,sys,time,json,socket,ssl
child=runpy.run_path(sys.argv[1],run_name='tls_harness');mode=sys.argv[2]
from websockets.asyncio.server import serve
original=socket.getaddrinfo
def local(host,*args,**kw):
 if host not in ('127.0.0.1','localhost'):raise AssertionError('non-loopback DNS')
 return original(host,*args,**kw)
socket.getaddrinfo=local
requests=[]
async def handler(ws):
 try:
  requests.append(await ws.recv());await ws.send('{}');await ws.close()
 except Exception:pass
async def main():
 ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(sys.argv[3],sys.argv[4])
 async with serve(handler,'127.0.0.1',0,compression=None,ping_interval=None,ssl=ctx) as server:
  port=server.sockets[0].getsockname()[1]
  async def factory(endpoint,**kw):
   if endpoint!=child['ENDPOINT']:raise AssertionError('endpoint drift')
   if kw['proxy'] is not None or kw['ssl'] is None:raise AssertionError('kwargs drift')
   return await child['_connector_type']()(f'wss://127.0.0.1:{port}/',**kw)
  ok=False;err=None
  try:
   raw,_,_=await child['_receive'](time.monotonic_ns()//1000+200000,lambda:False,_connect=factory)
   ok=json.loads(raw)=={}
  except Exception as caught:err=type(caught).__name__
  if ok!=(mode=='trusted'):raise AssertionError((mode,ok,err))
  if mode=='trusted' and requests!=[child['REQUEST']]:raise AssertionError('request drift')
  if mode=='untrusted' and (err is None or 'SSL' not in err):raise AssertionError(err)
asyncio.run(main())
'''


@pytest.mark.parametrize('mode',['trusted','untrusted'])
def test_transport_real_kwargs_over_local_tls(tmp_path,mode):
    if shutil.which('openssl') is None:pytest.skip('openssl unavailable')
    ca=tmp_path/'ca.pem';cakey=tmp_path/'cakey.pem';key=tmp_path/'key.pem'
    csr=tmp_path/'req.csr';cert=tmp_path/'cert.pem';ext=tmp_path/'ext.cnf'
    ext.write_text('subjectAltName=IP:127.0.0.1')
    # CA precisa de basicConstraints CA:TRUE e keyUsage keyCertSign explicitos: sem keyUsage,
    # a verificacao com purpose (cliente TLS) rejeita a CA independente do openssl.cnf do host.
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=loopback-test-ca','-addext','basicConstraints=critical,CA:TRUE',
        '-addext','keyUsage=critical,keyCertSign,cRLSign',
        '-keyout',str(cakey),'-out',str(ca)],check=True,capture_output=True)
    subprocess.run(['openssl','req','-newkey','rsa:2048','-nodes','-subj','/CN=127.0.0.1',
        '-keyout',str(key),'-out',str(csr)],check=True,capture_output=True)
    subprocess.run(['openssl','x509','-req','-days','1','-in',str(csr),'-CA',str(ca),'-CAkey',str(cakey),
        '-CAcreateserial','-extfile',str(ext),'-out',str(cert)],check=True,capture_output=True)
    env=dict(os.environ,WEBSOCKETS_MAX_FRAGMENTS='64',HTTPS_PROXY='http://invalid.example:1')
    if mode=='trusted':env['SSL_CERT_FILE']=str(ca)
    else:env.pop('SSL_CERT_FILE',None)
    result=subprocess.run([sys.executable,'-I','-B','-c',LOOPBACK_TLS,str(CHILD),mode,str(cert),str(key)],
        env=env,text=True,capture_output=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert result.stdout==''


def test_redirect_guard_returns_error_never_uri():
    child=load_child();connector=child['_connector_type']()(p.ENDPOINT,proxy=None)
    error=connector.process_redirect(RuntimeError(SENTINEL))
    assert isinstance(error,Exception) and str(error)=='CATALOG_REDIRECT_REJECTED'


@pytest.mark.parametrize('optimized',[False,True])
def test_real_fake_cli_success_and_signal_no_external_network(tmp_path,optimized):
    fake=tmp_path/'fake.py';fake.write_text(FAKE)
    code=r'''
import runpy,sys,socket
from pathlib import Path
ns=runpy.run_path(sys.argv[1],run_name='harness_cli')
p=ns['CatalogProcessOwner']
def denied(*a,**kw):raise RuntimeError('external network disabled')
socket.socket=denied;socket.getaddrinfo=denied
fake=Path(sys.argv[2]);root=sys.argv[3]
def factory(path):return p(path,_test_command=[sys.executable,'-I','-B',str(fake),str(path),'ok'])
raise SystemExit(ns['main'](['--root',root,'--fetch-public-catalog-once'],_owner_factory=factory))
'''
    result=subprocess.run([sys.executable,'-B']+(['-O'] if optimized else [])+['-c',code,str(CLI),str(fake),str(tmp_path/'root')],
        text=True,capture_output=True,timeout=10)
    assert result.returncode==0,result.stderr
    summary=json.loads(result.stdout)
    assert summary['provenance']=='TEST_TRANSPORT_ONLY' and summary['public_socket_observed'] is False
    assert result.stderr==''


def test_final_recheck_time_also_inside_budget(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path);original=p.recheck_catalog_receipt
    def expensive(*args,**kwargs):
        result=original(*args,**kwargs);owner._clock=lambda:kwargs['checked_us']+20000000;return result
    monkeypatch.setattr(p,'recheck_catalog_receipt',expensive)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_LATE_RESPONSE'):owner.run()
    assert owner._reaped


def test_unconfirmed_exceptions_keep_original_handle(tmp_path):
    owner=fake_owner(tmp_path);owner.proc=Stuck();owner._used=True
    owner.proc.terminate=lambda:(_ for _ in ()).throw(RuntimeError(SENTINEL))
    assert owner.cleanup() is False and owner in p._UNCONFIRMED_OWNERS
    assert owner.proc is not None
    p._UNCONFIRMED_OWNERS.remove(owner)


def test_child_control_regular_only_no_fifo(tmp_path):
    child=load_child();path=tmp_path/'fifo';os.mkfifo(path)
    with pytest.raises(child['ChildError']):child['_control'](path,512)
    path.unlink();path.write_bytes(b'{"version":1,"version":2}')
    with pytest.raises(child['ChildError']):child['_control'](path,512)


def test_publish_partial_preserved_and_exclusive(tmp_path):
    path=tmp_path/'packet.json';p._publish(path,{'x':1},512)
    before=path.read_bytes()
    with pytest.raises((p.CatalogProcessError,OSError)):p._publish(path,{'x':2},512)
    assert path.read_bytes()==before
    assert path.with_suffix('.part').exists()


def test_real_signals_harness_ready_go_cleanup(tmp_path):
    fake=tmp_path/'fake.py';fake.write_text(FAKE)
    code=r'''
import runpy,sys,time,pathlib
ns=runpy.run_path(sys.argv[1],run_name='signal_cli');p=ns['CatalogProcessOwner']
fake=pathlib.Path(sys.argv[2]);root=pathlib.Path(sys.argv[3])
def factory(path):return p(path,_test_command=[sys.executable,'-I','-B',str(fake),str(path),'cooperative'])
raise SystemExit(ns['main'](['--root',str(root),'--fetch-public-catalog-once'],_owner_factory=factory))
'''
    for number,expected in ((signal.SIGINT,130),(signal.SIGTERM,143)):
        root=tmp_path/str(expected)
        proc=subprocess.Popen([sys.executable,'-B','-c',code,str(CLI),str(fake),str(root)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            # GO so existe com handlers instalados e filho READY: unica espera por arquivo
            # (sinal antes disso mataria o processo com o handler padrao). Teto folgado de
            # runner carregado; em falha mostra returncode/stdout/stderr do processo.
            _espera_go(proc,root/'parent-go.json')
            proc.send_signal(number)
            out,err=_encerra(proc,30)
            assert proc.returncode==expected and out=='' and err=='CATALOG_PROCESS_FAILED\n',(proc.returncode,out,err)
            assert not (root/'acquisition-summary.json').exists()
        finally:
            if proc.poll() is None:proc.kill();proc.wait(5)


def test_wait_call_proof_precedes_payload_read_not_just_flag(tmp_path,monkeypatch):
    waits=[]
    def popen(*args,**kwargs):
        proc=subprocess.Popen(*args,**kwargs);original=proc.wait
        def wait(*a,**kw):
            result=original(*a,**kw);waits.append(result);return result
        proc.wait=wait;return proc
    owner=fake_owner(tmp_path,_popen=popen);original=p._read
    def read(path,cap):
        if path.name in ('child-result.json','catalog-response.bin'):assert waits==[0]
        return original(path,cap)
    monkeypatch.setattr(p,'_read',read)
    assert owner.run()['child_reaped'] is True


def test_signal_repetition_during_drain_does_not_restart(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path,'cooperative');flag=[signal.SIGINT];calls=[];original=owner.cleanup
    def cleanup():
        calls.append(1);flag[0]=signal.SIGTERM;return original()
    monkeypatch.setattr(owner,'cleanup',cleanup)
    with pytest.raises(p.CatalogProcessError):owner.run(flag)
    assert calls==[1] and owner.reason=='SIGINT' and owner._reaped


def test_child_ready_module_and_clock_proof_before_any_go(tmp_path):
    child=load_child();root=p.new_root(str(tmp_path/'root'))
    context=dict(version=p.VERSION,session='1a'*16,epoch='2b'*16)
    p._publish(root/'parent-session.json',context,512,staged=False)
    # Independent subprocess executes real child through READY, but never GO/network.
    env=p.child_environment(root)
    proc=subprocess.Popen([sys.executable,'-I','-B',str(CHILD),str(root)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        # STOP publicado de saida: o filho escreve READY, ve o STOP e sai (3). Espera pelo
        # PROCESSO (communicate) e so depois confere o arquivo; sem poll de arquivo.
        p._publish(root/'parent-stop.json',dict(version=p.VERSION,session=context['session'],reason='ERROR'),256,staged=False)
        out,err=_encerra(proc,30)
        assert proc.returncode==3 and out==err==b'' and not (root/'catalog-response.bin').exists(),(proc.returncode,out,err)
        ready=json.loads((root/'child-ready.json').read_text())
        assert ready['session']==context['session'] and ready['epoch']==context['epoch'] and type(ready['child_us']) is int
    finally:
        if proc.poll() is None:proc.kill();proc.wait(5)


def test_cleanup_success_time_cannot_escape_deadline(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path);original=owner.cleanup
    def cleanup():
        value=original();owner._clock=lambda:owner.deadline+1;return value
    monkeypatch.setattr(owner,'cleanup',cleanup)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_LATE_RESPONSE'):owner.run()
    assert owner._reaped


def test_summary_validation_consumes_budget_no_success(tmp_path,monkeypatch):
    owner=fake_owner(tmp_path);summary=owner.run();original=p._read
    def read(path,cap):
        value=original(path,cap)
        if path.name=='acquisition-summary.json':owner._clock=lambda:owner.deadline+1
        return value
    monkeypatch.setattr(p,'_read',read)
    with pytest.raises(p.CatalogProcessError,match='CATALOG_LATE_RESPONSE'):p.publish_summary(owner,summary,[None])

CLOSEHARNESS=r'''
import asyncio,base64,hashlib,json,runpy,socket,struct,sys,time
child=runpy.run_path(sys.argv[1],run_name='close_harness');mode=sys.argv[2]
original=socket.getaddrinfo
def local(host,*args,**kw):
 if host not in ('127.0.0.1','localhost'):raise AssertionError('non-loopback DNS')
 return original(host,*args,**kw)
socket.getaddrinfo=local
GUID='258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
async def main():
 loop=asyncio.get_running_loop();events=[]
 async def exact(conn,n):
  buf=b''
  while len(buf)<n:
   chunk=await loop.sock_recv(conn,n-len(buf))
   if not chunk:raise AssertionError('eof')
   buf+=chunk
  return buf
 async def read_frame(conn):
  h=await exact(conn,2);opcode=h[0]&0x0F;masked=h[1]&0x80;length=h[1]&0x7F
  if length==126:length=struct.unpack('>H',await exact(conn,2))[0]
  elif length==127:length=struct.unpack('>Q',await exact(conn,8))[0]
  mask=await exact(conn,4) if masked else b'\x00'*4
  payload=bytearray(await exact(conn,length))
  for i in range(length):payload[i]^=mask[i%4]
  return opcode,bytes(payload)
 async def send_frame(conn,opcode,payload):
  header=bytes([0x80|opcode]);n=len(payload)
  if n<126:header+=bytes([n])
  elif n<65536:header+=bytes([126])+struct.pack('>H',n)
  else:header+=bytes([127])+struct.pack('>Q',n)
  await loop.sock_sendall(conn,header+payload)
 server=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
 server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
 server.bind(('127.0.0.1',0));server.listen(1);server.setblocking(False)
 port=server.getsockname()[1]
 async def serve_once():
  conn,_=await loop.sock_accept(server);conn.setblocking(False)
  head=b''
  while b'\r\n\r\n' not in head:head+=await loop.sock_recv(conn,65536)
  key=[l.split(':',1)[1].strip() for l in head.decode().split('\r\n') if l.lower().startswith('sec-websocket-key')][0]
  accept=base64.b64encode(hashlib.sha1((key+GUID).encode()).digest()).decode()
  await loop.sock_sendall(conn,('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '+accept+'\r\n\r\n').encode())
  opcode,payload=await read_frame(conn);events.append(('request',opcode,payload.decode()))
  await send_frame(conn,0x1,b'{}') # one complete application message first (transport payload, not a parser-A catalog), close games after
  opcode,payload=await read_frame(conn);events.append(('got-close',opcode))
  if mode=='closehold-echo':
   await send_frame(conn,0x8,payload);events.append(('echoed-close',));await asyncio.sleep(8)
  elif mode=='closehold':await asyncio.sleep(8) # never answer close, keep TCP open
  elif mode=='closeok':await send_frame(conn,0x8,payload);conn.close()
  events.append(('server-done',))
 task=asyncio.create_task(serve_once())
 async def factory(endpoint,**kw):
  if endpoint!=child['ENDPOINT']:raise AssertionError('endpoint drift')
  if kw['proxy'] is not None:raise AssertionError('proxy active')
  kw['ssl']=None # harness-only plain loopback transport, not production TLS
  return await child['_connector_type']()(f'ws://127.0.0.1:{port}/',**kw)
 start=time.monotonic();success=False
 try:
  raw,_,_=await child['_receive'](time.monotonic_ns()//1000+5000000,lambda:False,_connect=factory)
  success=True
  if json.loads(raw)!={}:raise AssertionError('wrong payload')
 except Exception:pass
 elapsed=time.monotonic()-start
 task.cancel()
 try:await task
 except BaseException:pass
 server.close()
 if success!=(mode in ('closeok','closehold-echo')):raise AssertionError((mode,success,events))
 if elapsed>=4:raise AssertionError(('outer deadline path, not close handling',mode,elapsed))
 if mode=='closehold' and events!=[('request',1,child['REQUEST']),('got-close',8)]:raise AssertionError(events)
 if mode=='closehold-echo' and ('echoed-close',) not in events:raise AssertionError(events)
asyncio.run(main())
'''
@pytest.mark.parametrize('mode',['closeok','closehold','closehold-echo'])
def test_real_loopback_close_handshake_after_payload(mode):
    """Raw loopback peer holds/answers the close AFTER a complete application message; never external."""
    env=dict(os.environ,WEBSOCKETS_MAX_FRAGMENTS='64',HTTPS_PROXY='http://invalid.example:1')
    result=subprocess.run([sys.executable,'-I','-B','-c',CLOSEHARNESS,str(CHILD),mode],
        env=env,text=True,capture_output=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert result.stdout==''
