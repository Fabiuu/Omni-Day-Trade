"""Local spawn mailbox experiments, no external network or runtime."""
import dataclasses
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from engine.bridge import deadline_transport as dt

def fast(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    dt._publish(resp,flags,{'ok':True},config.max_response_bytes)

def hung(config,req,resp,flags):
    flags[0]=1
    while True: time.sleep(.01)

def late(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    time.sleep(.3)
    dt._publish(resp,flags,{'ok':True},config.max_response_bytes)

def big(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    resp[:8]=(dt.MAX_BYTES+1).to_bytes(8,'big');flags[2]=1

def partial(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    resp[:8]=(100).to_bytes(8,'big')
    # Partial write never publishes completion. Caller must not read/block.
    while True: time.sleep(.01)

def invalid(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    resp[:8]=(1).to_bytes(8,'big');resp[8]=ord('{');flags[2]=1

def error(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    flags[2]=2

def cfg(**kw):
    x=dict(base_url='https://relay.test',key=b'private-secret'*4,device='pc1',version='1',total_bound_s=.1)
    x.update(kw);return dt.DeadlineTransportConfig(**x)

def finish(t):
    end=time.monotonic()+3
    while not t.close() and time.monotonic()<end: time.sleep(.01)
    assert t.close()

@pytest.mark.parametrize('name,value',[('total_bound_s',True),('total_bound_s',0),('total_bound_s',float('nan')),('total_bound_s',float('inf')),('total_bound_s',31),('max_request_bytes',1.0),('max_response_bytes',True),('max_response_bytes',65537),('key',b'x'),('base_url','http://relay.test'),('base_url','https://u:p@relay.test'),('device','bad@id')])
def test_config(name,value):
    with pytest.raises(dt.DeadlineConfigError): cfg(**{name:value})

def test_repr_and_frozen_config():
    c=cfg()
    assert 'private-secret' not in repr(c)
    with pytest.raises(dataclasses.FrozenInstanceError): c.total_bound_s=1000

def test_explicit_prepare_no_autostart():
    t=dt.DeadlineTransport(cfg(),_worker_target=fast)
    with pytest.raises(dt.DeadlineWorkerError,match='not_prepared'): t.fetch()
    assert t._proc is None
    finish(t)

@pytest.mark.parametrize('method,payload',[('fetch',None),('post_batch',{'x':1}),('post_acks',[{'id':1}])])
def test_success(method,payload):
    t=dt.DeadlineTransport(cfg(total_bound_s=1),_worker_target=fast)
    try:
        t.prepare()
        assert (getattr(t,method)() if method=='fetch' else getattr(t,method)(payload))=={'ok':True}
        with pytest.raises(dt.DeadlineWorkerError,match='not_prepared'): t.fetch()
    finally: finish(t)

@pytest.mark.parametrize('worker',[hung,late,partial])
def test_response_wait_expiry_not_idle_timeout(worker):
    # Relogio injetado (ordem 00:53): o wait do deadline roda em tempo
    # VIRTUAL (clock fake + sleep que avanca o clock) — o assert de janela
    # de parede .08<=elapsed<.8 flakava ~1/20 sob carga (alarme falso de
    # tempo). prepare() segue em relogio real (budget de readiness).
    relogio={'t':1000.0}
    t=dt.DeadlineTransport(cfg(),_worker_target=worker,
                           _clock=lambda:relogio['t'],
                           _sleep=lambda s:relogio.__setitem__('t',relogio['t']+max(0.0,s)))
    try:
        t.prepare();t0=relogio['t']
        with pytest.raises(dt.DeadlineError): t.fetch()
        # deadline EXATO em tempo virtual: started + total_bound_s (.1)
        assert relogio['t']-t0==pytest.approx(.1)
        with pytest.raises(dt.DeadlineWorkerError): t.fetch()
    finally: finish(t)

@pytest.mark.parametrize('worker',[big,invalid,error])
def test_bad_ipc_fixed_error(worker):
    t=dt.DeadlineTransport(cfg(total_bound_s=1),_worker_target=worker)
    try:
        t.prepare()
        with pytest.raises(dt.DeadlineWorkerError): t.fetch()
    finally: finish(t)

@pytest.mark.parametrize('payload',[{'x':float('nan')},{'x':'x'*10000},{'x':1<<100}, {'x':object()}, {1:'x'}])
def test_invalid_request_before_launch(payload):
    t=dt.DeadlineTransport(cfg(),_worker_target=fast)
    try:
        t.prepare()
        with pytest.raises(dt.DeadlineConfigError): t.post_batch(payload)
        assert t._flags[1]==0
    finally: finish(t)

def test_concurrency_rejects_without_wait():
    t=dt.DeadlineTransport(cfg(total_bound_s=.3),_worker_target=hung)
    try:
        t.prepare()
        with ThreadPoolExecutor(max_workers=1) as ex:
            fut=ex.submit(t.fetch)
            end=time.monotonic()+1
            while not t._flags[1] and time.monotonic()<end: time.sleep(.001)
            start=time.monotonic()
            with pytest.raises(dt.DeadlineWorkerError,match='busy'): t.fetch()
            assert time.monotonic()-start<.1
            with pytest.raises(dt.DeadlineError): fut.result(timeout=2)
    finally: finish(t)

class Pending:
    def __init__(self): self.kills=0
    def is_alive(self): return True
    def kill(self): self.kills+=1

def test_pending_child_ref_retained_no_new_worker_or_join():
    t=dt.DeadlineTransport(cfg(),_worker_target=fast)
    child=Pending();t._proc=child
    with pytest.raises(dt.DeadlineWorkerError,match='cleanup_pending'): t.prepare()
    assert not t.close() and t._proc is child
    assert not t.close() and t._proc is child
    assert child.kills==2 and t.cleanup_pending
    t._proc=None

def test_deadline_includes_parent_encode(monkeypatch):
    original=dt._encode
    t=dt.DeadlineTransport(cfg(total_bound_s=.03),_worker_target=fast)
    try:
        t.prepare()
        def slow(*a): time.sleep(.05); return original(*a)
        monkeypatch.setattr(dt,'_encode',slow)
        with pytest.raises(dt.DeadlineError): t.post_batch({})
        assert t._flags[1]==0  # Expiry before launch, no hidden POST.
    finally: finish(t)


def crash(config,req,resp,flags):
    flags[0]=1
    while not flags[1]: time.sleep(.001)
    raise SystemExit(0)


def test_child_crash_fixed_error():
    t=dt.DeadlineTransport(cfg(total_bound_s=1),_worker_target=crash)
    try:
        t.prepare()
        with pytest.raises(dt.DeadlineWorkerError,match='worker_failed'): t.fetch()
    finally: finish(t)


def test_prepare_timeout_retains_handle():
    t=dt.DeadlineTransport(cfg(prepare_wait_s=.01),_worker_target=fast)
    try:
        with pytest.raises(dt.DeadlineWorkerError,match='prepare_failed'): t.prepare()
        assert t._proc is not None
        with pytest.raises(dt.DeadlineWorkerError,match='not_prepared'): t.fetch()
    finally: finish(t)
