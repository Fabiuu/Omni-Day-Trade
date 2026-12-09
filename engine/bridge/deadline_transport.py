"""Prepared-worker response deadline experiment. PREPARATORY, NOT WIRED.
Not an end-to-end hard real-time guarantee. Explicit prepare() includes process
creation/allocation and is NOT time-bounded by Python. Once prepared, a request
waits only up to its remaining budget, never waits for child cleanup, and rejects
late responses. DNS/headers/body occur in the child, not the waiting caller.
OS scheduling, Python CPU/GC, allocation and signal syscalls have no hard bound.
No Queue/Pipe framing/unpickle in response path. Single-writer raw shared byte
mailbox publication is tested on Linux spawn, not yet proven on Windows or all
CPU memory models. This experiment does NOT close the operational deadline gate.
POST timeout means unknown remote effect. No retries, no cancellation guarantee.
HMAC key enters private child memory at spawn; never logs/argv/env/repr.
"""
from __future__ import annotations
import json
import math
import multiprocessing as mp
import threading
import time
from dataclasses import dataclass, field
from engine.bridge.https_transport import HttpsTransport, TransportError

MAX_BYTES = 65536
HEADER = 8
class DeadlineError(TransportError): pass
class DeadlineConfigError(TransportError): pass
class DeadlineWorkerError(TransportError): pass

@dataclass(frozen=True)
class DeadlineTransportConfig:
    base_url: str
    key: bytes = field(repr=False)
    device: str
    version: str
    total_bound_s: float
    max_request_bytes: int = 8192
    max_response_bytes: int = 65536
    socket_timeout_s: float = 5.0
    prepare_wait_s: float = 3.0
    def __post_init__(self):
        for x,limit in ((self.total_bound_s,30),(self.socket_timeout_s,30),(self.prepare_wait_s,10)):
            if type(x) not in (int,float) or not math.isfinite(x) or not 0<x<=limit:
                raise DeadlineConfigError('invalid_config')
        for x in (self.max_request_bytes,self.max_response_bytes):
            if type(x) is not int or not 1<=x<=MAX_BYTES: raise DeadlineConfigError('invalid_config')
        if type(self.base_url) is not str or len(self.base_url)>512 or type(self.device) is not str or len(self.device)>64 or type(self.version) is not str or len(self.version)>64:
            raise DeadlineConfigError('invalid_config')
        if type(self.key) is not bytes or not 32<=len(self.key)<=4096:
            raise DeadlineConfigError('invalid_config')
        try:
            # Source-of-truth validation only: builds opener, performs no I/O.
            HttpsTransport(base_url=self.base_url,key=self.key,device=self.device,version=self.version,
                timeout=self.socket_timeout_s,max_request_bytes=self.max_request_bytes,
                max_response_bytes=self.max_response_bytes).close()
        except Exception:
            raise DeadlineConfigError('invalid_config') from None

def _encode(value, cap):
    # Only exact JSON types, bounded node/depth/string/int traversal before dumps.
    stack=[(value,0)];nodes=0;rough=0
    while stack:
        x,depth=stack.pop();nodes+=1
        if nodes>2048 or depth>10: raise DeadlineConfigError('invalid_payload')
        t=type(x)
        if t is dict:
            if len(x)>256: raise DeadlineConfigError('invalid_payload')
            for k,v in x.items():
                if type(k) is not str: raise DeadlineConfigError('invalid_payload')
                stack.extend(((k,depth+1),(v,depth+1)))
        elif t is list:
            if len(x)>256: raise DeadlineConfigError('invalid_payload')
            stack.extend((v,depth+1) for v in x)
        elif t is str:
            if len(x)>cap: raise DeadlineConfigError('invalid_payload')
            rough+=len(x)
        elif t is int:
            if x.bit_length()>64: raise DeadlineConfigError('invalid_payload')
        elif t is float:
            if not math.isfinite(x): raise DeadlineConfigError('invalid_payload')
        elif t not in (bool,type(None)): raise DeadlineConfigError('invalid_payload')
        if rough>cap: raise DeadlineConfigError('invalid_payload')
    data=json.dumps(value,allow_nan=False,separators=(',',':'),ensure_ascii=True).encode('ascii')
    if len(data)>cap: raise DeadlineConfigError('payload_too_large')
    return data

def _publish(buf, flags, value, cap):
    data=_encode(value,cap)
    buf[:HEADER]=len(data).to_bytes(HEADER,'big')
    buf[HEADER:HEADER+len(data)]=data
    flags[2]=1  # Last write publishes completed bounded response.

def _worker(config, request, response, flags):
    transport=None
    try:
        transport=HttpsTransport(base_url=config.base_url,key=config.key,device=config.device,version=config.version,
            timeout=config.socket_timeout_s,max_request_bytes=config.max_request_bytes,max_response_bytes=config.max_response_bytes)
        flags[0]=1
        while not flags[1]: time.sleep(.002)
        n=int.from_bytes(bytes(request[:HEADER]),'big')
        if not 0<n<=config.max_request_bytes: raise ValueError()
        packet=json.loads(bytes(request[HEADER:HEADER+n]))
        method,payload=packet['method'],packet['payload']
        if method=='fetch': result=transport.fetch()
        elif method=='post_acks': result=transport.post_acks(payload)
        elif method=='post_batch': result=transport.post_batch(payload)
        else: raise ValueError()
        _publish(response,flags,result,config.max_response_bytes)
    except BaseException:
        flags[2]=2  # Fixed error only. No exception details across IPC/logs.
    finally:
        if transport is not None: transport.close()

class DeadlineTransport:
    """Single-use prepared worker. prepare again only after prior child exits.
    No automatic preparation, retries or cleanup waits inside requests. Timeout
    retains process reference until reaped. No claims about remote cancellation.
    Internal injectable worker is trusted test code, never external input.
    """
    def __init__(self,config,*,_worker_target=_worker,_clock=time.monotonic,_sleep=time.sleep):
        if type(config) is not DeadlineTransportConfig: raise DeadlineConfigError('invalid_config')
        self._config=config;self._target=_worker_target;self._ctx=mp.get_context('spawn')
        # _clock/_sleep (opt-in, ordem 00:53): relogio injetavel SO para o
        # wait do deadline de request (_execute) — testes dirigem o tempo em
        # virtual, sem sleep de parede. prepare() segue em relogio real: o
        # budget de readiness espera um filho de verdade. Default = relogio
        # de parede atual (comportamento identico).
        self._clock=_clock;self._sleep=_sleep
        self._lock=threading.Lock();self._proc=None;self._ready=False;self._closed=False
        self._request=self._response=self._flags=None
    @property
    def config(self): return self._config
    @property
    def cleanup_pending(self): return self._proc is not None and self._proc.is_alive() and not self._ready
    def _reap(self):
        if self._proc is None: return True
        if self._proc.is_alive(): return False
        if self._proc.pid is not None: self._proc.join(timeout=0)
        self._proc.close();self._proc=None
        self._request=self._response=self._flags=None
        return True
    def _abort(self):
        self._ready=False
        if self._proc is not None:
            try:
                if self._proc.is_alive(): self._proc.kill()
            except Exception: pass
        # Keep reference/buffers while child may still be alive. Never join here.
    def prepare(self):
        """Explicit lifecycle work, not covered by request deadline.
        Wait after start has prepare_wait_s budget; start/allocation itself can
        block. Do not call on latency-critical event loop or claim full deadline.
        """
        if not self._lock.acquire(False): raise DeadlineWorkerError('busy')
        try:
            if self._closed: raise DeadlineWorkerError('closed')
            if self._ready: return
            if not self._reap(): raise DeadlineWorkerError('cleanup_pending')
            self._request=self._ctx.RawArray('B',HEADER+self._config.max_request_bytes)
            self._response=self._ctx.RawArray('B',HEADER+self._config.max_response_bytes)
            self._flags=self._ctx.RawArray('B',3)
            self._proc=self._ctx.Process(target=self._target,args=(self._config,self._request,self._response,self._flags),daemon=True)
            try: self._proc.start()
            except Exception:
                # start may have created a child before failing: retain handle.
                self._abort();raise DeadlineWorkerError('prepare_failed') from None
            end=time.monotonic()+self._config.prepare_wait_s
            while time.monotonic()<end:
                if self._flags[0]==1:
                    self._ready=True;return
                if self._flags[2] or not self._proc.is_alive(): break
                time.sleep(min(.002,max(0,end-time.monotonic())))
            self._abort();raise DeadlineWorkerError('prepare_failed')
        finally: self._lock.release()
    def _execute(self,method,payload,started):
        if not self._lock.acquire(False): raise DeadlineWorkerError('busy')
        launched=False
        try:
            if self._closed: raise DeadlineWorkerError('closed')
            if not self._ready: raise DeadlineWorkerError('not_prepared')
            deadline=started+self._config.total_bound_s
            data=_encode({'method':method,'payload':payload},self._config.max_request_bytes)
            if self._clock()>=deadline:
                self._abort();raise DeadlineError('deadline_exceeded')
            self._request[:HEADER]=len(data).to_bytes(HEADER,'big')
            self._request[HEADER:HEADER+len(data)]=data
            self._ready=False;launched=True;self._flags[1]=1
            while self._clock()<deadline:
                status=self._flags[2]
                if status:
                    if status!=1: raise DeadlineWorkerError('worker_failed')
                    n=int.from_bytes(bytes(self._response[:HEADER]),'big')
                    if not 0<n<=self._config.max_response_bytes: raise DeadlineWorkerError('invalid_response')
                    try:
                        raw=bytes(self._response[HEADER:HEADER+n])
                        value=json.loads(raw)
                        if type(value) is not dict: raise ValueError()
                        _encode(value,self._config.max_response_bytes)
                    except Exception: raise DeadlineWorkerError('invalid_response') from None
                    if self._clock()>=deadline: raise DeadlineError('deadline_exceeded')
                    return value
                if not self._proc.is_alive(): raise DeadlineWorkerError('worker_failed')
                self._sleep(min(.002,max(0,deadline-self._clock())))
            raise DeadlineError('deadline_exceeded')
        finally:
            if launched: self._abort()
            self._lock.release()
    def fetch(self):
        started=self._clock();return self._execute('fetch',None,started)
    def post_acks(self,results):
        started=self._clock()
        if type(results) is not list: raise DeadlineConfigError('invalid_payload')
        return self._execute('post_acks',results,started)
    def post_batch(self,batch):
        started=self._clock()
        if type(batch) is not dict: raise DeadlineConfigError('invalid_payload')
        return self._execute('post_batch',batch,started)
    def close(self):
        """Signal kill/reap without waiting. Return whether child is gone.
        Retry close later if False; no new worker can be launched in this object.
        """
        if not self._lock.acquire(False): return False
        try:
            self._closed=True;self._abort();return self._reap()
        finally: self._lock.release()
