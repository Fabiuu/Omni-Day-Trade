"""Preparatory LOCAL authentication adapter. No HTTP service/relay/domain effects.
A successful call DOES persist a nonce claim, so it is not side-effect-free.
Protocol header and trusted application version are different: current client
signs its configured app version but sends constant X-Contract-Version. Trusted
expected_version supplies that app version. No untrusted header selects it.
Authenticated object JSON is not authorization for commands/orders. Domain
schemas/permissions, hosted durable storage, HTTP raw-header capture and runtime
wiring remain open. No claims about production relay compatibility.
"""
from __future__ import annotations
import json
import math
import re
import time
from dataclasses import dataclass, field
from types import MappingProxyType
from engine.bridge.https_transport import CONTRACT_VERSION, ALLOWED_PATHS, verify_request_signature
from engine.bridge.nonce_store import NonceStore

MAX_BODY_BYTES=262144
MAX_JSON_DEPTH=10
MAX_JSON_NODES=10000
REQUIRED_HEADERS=frozenset(('x-body-hash','x-nonce','x-signature','x-timestamp','x-device','x-contract-version'))
class IngressError(ValueError): pass
class IngressConfigError(IngressError): pass
class IngressProtocolError(IngressError): pass
class IngressAuthError(IngressError): pass
class IngressReplayError(IngressError): pass

@dataclass(frozen=True)
class VerifiedRequest:
    method: str
    path: str
    payload: object = field(repr=False)
    timestamp: int
    device: str
    @property
    def scope(self): return self.path.rsplit('/',1)[-1]

def _number(x,maximum):
    try: return type(x) in (int,float) and math.isfinite(x) and 0<=x<=maximum
    except (OverflowError,ValueError): return False

def _freeze(obj):
    if type(obj) is dict: return MappingProxyType({k:_freeze(v) for k,v in obj.items()})
    if type(obj) is list: return tuple(_freeze(v) for v in obj)
    return obj

def _json(body):
    def pairs(xs):
        out={}
        for k,v in xs:
            if k in out: raise ValueError()
            out[k]=v
        return out
    def constant(_): raise ValueError()
    try: value=json.loads(body.decode('utf-8'),object_pairs_hook=pairs,parse_constant=constant)
    except Exception: raise IngressProtocolError('invalid_json') from None
    if type(value) is not dict: raise IngressProtocolError('invalid_json_object')
    stack=[(value,0)];count=0
    while stack:
        val,depth=stack.pop();count+=1
        if count>MAX_JSON_NODES or depth>MAX_JSON_DEPTH: raise IngressProtocolError('invalid_json_bounds')
        if type(val) is dict:
            for k,v in val.items(): stack.extend(((k,depth+1),(v,depth+1)))
        elif type(val) is list: stack.extend((v,depth+1) for v in val)
        elif type(val) is float and not math.isfinite(val): raise IngressProtocolError('invalid_json_number')
    return _freeze(value)

def _headers(raw):
    # List of raw pairs preserves duplicates. Dict only safe when upstream has
    # not collapsed repeated fields; actual HTTP adapter must use raw pairs.
    if type(raw) is dict: raw=list(raw.items())
    if type(raw) is not list or len(raw)>32: raise IngressProtocolError('invalid_headers')
    out={}
    for pair in raw:
        if type(pair) not in (tuple,list) or len(pair)!=2: raise IngressProtocolError('invalid_headers')
        k,v=pair
        if type(k) is not str or type(v) is not str or not 0<len(k)<=128 or len(v)>4096:
            raise IngressProtocolError('invalid_headers')
        if re.fullmatch(r'[A-Za-z0-9-]+',k) is None or '\r' in v or '\n' in v or '\x00' in v:
            raise IngressProtocolError('invalid_headers')
        k=k.lower()
        if k in out: raise IngressProtocolError('duplicate_header')
        if k.startswith('x-') and k not in REQUIRED_HEADERS: raise IngressProtocolError('unknown_critical_header')
        out[k]=v
    if not REQUIRED_HEADERS<=out.keys(): raise IngressProtocolError('missing_headers')
    return out

def verify_inbound_request(*,method,path,headers,body,key,expected_device,expected_version,
        nonce_store,now=None,max_age_s=60.0,future_skew_s=5.0):
    """Validate then durably claim once. Only exact local NonceStore accepted.
    Header validation/JSON/schema bounds occur BEFORE claim. A malformed or
    unauthenticated request consumes no nonce; valid object consumes even if a
    later domain handler declines/fails. No rollback/refund/retry of that claim.
    """
    if type(key) is not bytes or not 32<=len(key)<=4096 or type(nonce_store) is not NonceStore:
        raise IngressConfigError('invalid_config')
    for s in (expected_device,expected_version):
        if type(s) is not str or re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',s) is None:
            raise IngressConfigError('invalid_config')
    now=time.time() if now is None else now
    if not _number(now,2**53) or not _number(max_age_s,60) or not _number(future_skew_s,5):
        raise IngressConfigError('invalid_clock')
    if type(path) is not str or path not in ALLOWED_PATHS or type(method) is not str or method!=('GET' if path=='/api/pc/poll' else 'POST'):
        raise IngressProtocolError('invalid_route')
    h=_headers(headers)
    if h['x-contract-version']!=CONTRACT_VERSION: raise IngressAuthError('invalid_protocol_version')
    if re.fullmatch(r'[1-9][0-9]{0,15}',h['x-timestamp']) is None: raise IngressProtocolError('invalid_timestamp')
    timestamp=int(h['x-timestamp'])
    if type(body) is not bytes or len(body)>MAX_BODY_BYTES or (method=='GET' and body):
        raise IngressProtocolError('invalid_body')
    payload=None if method=='GET' else _json(body)
    # Trusted app version matches signing context, NOT the protocol header.
    result=verify_request_signature(method,path,timestamp,h['x-nonce'],h['x-body-hash'],h['x-device'],
        expected_version,h['x-signature'],key,body=body,expected_device=expected_device,
        expected_version=expected_version,claim_nonce=nonce_store.claim_nonce,now=now,
        max_age_s=max_age_s,future_skew_s=future_skew_s)
    if result.get('ok') is not True:
        if result.get('reason')=='replay_or_full': raise IngressReplayError('replay_or_full')
        raise IngressAuthError('authentication_failed')
    return VerifiedRequest(method,path,payload,timestamp,expected_device)
