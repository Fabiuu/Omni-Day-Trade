"""Pure OFFLINE fixture-bounded display projection. Never telemetry or authority.
Receiver anchors/transit bounds are harness assertions, not verified live facts.
No network, clocks, disk, commands or runtime hookup. Source facts stay historical.
"""
from decimal import Decimal
from fractions import Fraction
from functools import wraps
import json
import math
import re
from engine.bridge import panel_snapshot as ps, agent_view as av

VERSION = 'PANEL_DISPLAY_AGE_V1'
MAX_BYTES = 32768
MAX_NODES = 16000
MAX_DEPTH = 14
MAX_CLOCK = 2**53
MAX_AGE = 10**12
MAX_BITS = 2048
S_UNKNOWN, S_STALE, S_WITHIN, S_MISSING = 'UNKNOWN', 'STALE', 'WITHIN_BOUND_FIXTURE', 'UNAVAILABLE'
FLAGS = dict(display_only=True, read_only=True, actions_enabled=False, execution_allowed=False, purchase_gate=False, calibrated=False)
SNAP_KEYS = {'status','age_lower_s','age_upper_s','current_engine_state'}
AGENT_KEYS = {'id','status','age_lower_s','age_upper_s','current_status','current_vote','current_confidence','current_reason_code'}
ANCHOR_KEYS = {'expected_epoch','observed_epoch','received_us','asof_us','transit_upper_us'}
EPOCH = re.compile(r'[A-Za-z0-9_.-]{1,64}')
AGE_TEXT = re.compile(r'(0|[1-9][0-9]{0,12})(?:\.([0-9]{1,5}[1-9]|[1-9]))?')

class DisplayError(ValueError):
    """Fixed non-sensitive code only."""


def _fail(code='INVALID_INPUT'):
    raise DisplayError(code)


def _public(fn):
    @wraps(fn)
    def run(*a,**kw):
        try:
            return fn(*a,**kw)
        except DisplayError:
            raise
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,RecursionError,ArithmeticError,UnicodeError):
            _fail()
    return run


def _json_bound(obj):
    """Exact original types, including keys, before serialization/conversion."""
    nodes=0
    def visit(value,depth,parents):
        nonlocal nodes
        nodes+=1
        if nodes>MAX_NODES or depth>MAX_DEPTH:_fail('LIMIT_EXCEEDED')
        typ=type(value)
        if typ in (dict,list):
            if id(value) in parents:_fail()
            parents=parents|{id(value)}
            if len(value)>MAX_NODES:_fail('LIMIT_EXCEEDED')
            if typ is dict:
                for k,v in value.items():
                    if type(k) is not str:_fail()
                    visit(k,depth+1,parents);visit(v,depth+1,parents)
            else:
                for v in value:visit(v,depth+1,parents)
        elif typ is str:
            if len(value)>MAX_BYTES:_fail('LIMIT_EXCEEDED')
            value.encode('utf8')
        elif typ is int:
            if value.bit_length()>128:_fail('LIMIT_EXCEEDED')
        elif typ is float:
            if not math.isfinite(value):_fail()
        elif typ not in (bool,type(None)):_fail()
    visit(obj,0,frozenset())
    size=0;chunks=[]
    for chunk in json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':')).iterencode(obj):
        size+=len(chunk.encode('utf8'))
        if size>MAX_BYTES:_fail('LIMIT_EXCEEDED')
        chunks.append(chunk)
    return ''.join(chunks)


def _original(panel):
    # Original panel validator has its own tighter bounds and closed schema.
    _json_bound(panel)
    if ps.validate_panel_snapshot(panel) is not None:_fail()


def _fraction(value):
    if type(value) not in (int,float):_fail()
    if type(value) is float and not math.isfinite(value):_fail()
    # Decimal parsing only. Fraction performs ALL comparisons and arithmetic.
    answer=Fraction(Decimal(str(value)))
    return _age_bound(answer)


def _age_bound(value):
    if value<0 or value>MAX_AGE or max(value.numerator.bit_length(),value.denominator.bit_length())>MAX_BITS:
        _fail('LIMIT_EXCEEDED')
    return value


def _anchor(a):
    if a is None:return None
    if type(a) is not dict or set(a)!=ANCHOR_KEYS:_fail('INVALID_CLOCK')
    for key in ('expected_epoch','observed_epoch'):
        if type(a[key]) is not str or EPOCH.fullmatch(a[key]) is None:_fail('INVALID_CLOCK')
    if a['expected_epoch']!=a['observed_epoch']:_fail('INVALID_CLOCK')
    for key in ('received_us','asof_us','transit_upper_us'):
        v=a[key]
        if v is None and key=='transit_upper_us':continue
        if type(v) is not int or not 0<=v<=MAX_CLOCK:_fail('INVALID_CLOCK')
    if a['asof_us']<a['received_us']:_fail('INVALID_CLOCK')
    return (Fraction(a['asof_us']-a['received_us'],1000000),None if a['transit_upper_us'] is None else Fraction(a['transit_upper_us'],1000000))


def _age(age,anchor):
    initial=_fraction(age)  # Validate even when an absent anchor hides progress.
    if anchor is None:return S_UNKNOWN,None,None
    low=_age_bound(initial+anchor[0]);high=None if anchor[1] is None else _age_bound(low+anchor[1])
    status=S_STALE if low>30 else S_WITHIN if high is not None and high<=30 else S_UNKNOWN
    return status,low,high


def _text(age,upper=False):
    if age is None:return None
    n,d=age.numerator*1000000,age.denominator
    micros=n//d+(1 if upper and n%d else 0)
    sec,frac=divmod(micros,1000000)
    return str(sec) if not frac else str(sec)+'.'+str(frac).zfill(6).rstrip('0')


def _bounds(row):
    values=[]
    for key in ('age_lower_s','age_upper_s'):
        text=row[key]
        if text is None:values.append(None);continue
        if type(text) is not str or len(text)>20 or AGE_TEXT.fullmatch(text) is None:_fail()
        value=Fraction(Decimal(text))
        if value>MAX_AGE:_fail()
        values.append(value)
    low,high=values
    if high is not None and (low is None or high<low):_fail()
    return low,high


def _status_bounds(status,low,high):
    if status==S_WITHIN and (low is None or high is None or high>30):_fail()
    if status==S_UNKNOWN and low is not None:
        if low>30 or high is not None and high<=30:_fail()
    # STALE lower may format to30 for exact30+submicro, or be caused globally.


@_public
def project_display(original_panel, snapshot_anchor=None, view_anchor=None):
    _original(original_panel)
    snap_anchor=_anchor(snapshot_anchor);agent_anchor=_anchor(view_anchor)
    # Copy once after validation. No mutable aliases to input or caller clocks.
    original=json.loads(_json_bound(original_panel))
    status,low,high=_age(original['snapshot']['acq_age_s'],snap_anchor)
    snapshot=dict(status=status,age_lower_s=_text(low),age_upper_s=_text(high,True),current_engine_state=original['snapshot'].get('engine_state','UNKNOWN') if status==S_WITHIN else 'UNKNOWN')
    source={a['id']:a for a in original['agent_view']['agents']};agents=[]
    for ident in av.AGENT_IDS:
        old=source[ident]
        if old['status']=='unavailable':local=S_MISSING;lo=hi=None
        else:
            local,lo,hi=_age(old['age'],agent_anchor)
            if old['status']=='stale':local=S_STALE
            if status==S_STALE:local=S_STALE
            elif status==S_UNKNOWN and local==S_WITHIN:local=S_UNKNOWN
        within=local==S_WITHIN
        agents.append(dict(id=ident,status=local,age_lower_s=_text(lo),age_upper_s=_text(hi,True),current_status=old['status'] if within else 'stale' if local==S_STALE else 'unavailable',current_vote=old['vote'] if within else None,current_confidence=old['confidence'] if within else None,current_reason_code=old['reason_code'] if within else 'unknown'))
    output=dict(v=VERSION,original_panel=original,display=dict(snapshot=snapshot,agents=agents),**FLAGS)
    error=validate_panel_display_age(output)
    if error is not None:_fail(error)
    return output


@_public
def _validate(output):
    _json_bound(output)
    if type(output) is not dict or set(output)!={'v','original_panel','display',*FLAGS}:_fail()
    if type(output['v']) is not str or output['v']!=VERSION:_fail()
    if any(output[k] is not value for k,value in FLAGS.items()):_fail()
    _original(output['original_panel'])
    display=output['display']
    if type(display) is not dict or set(display)!={'snapshot','agents'}:_fail()
    snapshot=display['snapshot']
    if type(snapshot) is not dict or set(snapshot)!=SNAP_KEYS:_fail()
    if type(snapshot['status']) is not str or snapshot['status'] not in (S_UNKNOWN,S_STALE,S_WITHIN):_fail()
    lo,hi=_bounds(snapshot);_status_bounds(snapshot['status'],lo,hi)
    source_snapshot=output['original_panel']['snapshot']
    source_age=_fraction(source_snapshot['acq_age_s'])
    if lo is not None and lo<_floor_age(source_age):_fail()
    if hi is not None and hi<source_age:_fail()
    if snapshot['status']==S_STALE and (lo is None or lo<30 or hi is not None and hi<=30):_fail()
    expected_state=source_snapshot.get('engine_state','UNKNOWN') if snapshot['status']==S_WITHIN else 'UNKNOWN'
    if type(snapshot['current_engine_state']) is not str or snapshot['current_engine_state']!=expected_state:_fail()
    rows=display['agents']
    if type(rows) is not list or len(rows)!=len(av.AGENT_IDS):_fail()
    sources={a['id']:a for a in output['original_panel']['agent_view']['agents']}
    for i,row in enumerate(rows):
        if type(row) is not dict or set(row)!=AGENT_KEYS:_fail()
        if type(row['id']) is not str or row['id']!=av.AGENT_IDS[i]:_fail()
        state=row['status'];old=sources[row['id']]
        if type(state) is not str or state not in (S_UNKNOWN,S_STALE,S_WITHIN,S_MISSING):_fail()
        lo,hi=_bounds(row)
        if not (state==S_UNKNOWN and snapshot['status']==S_UNKNOWN):_status_bounds(state,lo,hi)
        elif lo is not None and lo>30:_fail()
        if old['status']=='unavailable':
            if state!=S_MISSING or lo is not None or hi is not None:_fail()
        else:
            if state==S_MISSING:_fail()
            source_age=_fraction(old['age'])
            if lo is not None and lo<_floor_age(source_age):_fail()
            if hi is not None and hi<source_age:_fail()
            if old['status']=='stale' and state!=S_STALE:_fail()
            if snapshot['status']==S_STALE and state!=S_STALE:_fail()
            if snapshot['status']==S_UNKNOWN and state==S_WITHIN:_fail()
        expected=(old['status'],old['vote'],old['confidence'],old['reason_code']) if state==S_WITHIN else ('stale' if state==S_STALE else 'unavailable',None,None,'unknown')
        for key,value in zip(('current_status','current_vote','current_confidence','current_reason_code'),expected):
            if type(row[key]) is not type(value) or row[key]!=value:_fail()
    return None


def _floor_age(age):
    return Fraction((age.numerator*1000000)//age.denominator,1000000)


def validate_panel_display_age(output):
    """Closed shape and conservative cross-field checks, NOT anchor attestation.
    Original clocks are deliberately not in the display envelope. This cannot
    prove arithmetic/provenance without them, authenticate payload, or stop a
    caller resetting anchors. Recompute with original independent inputs instead.
    """
    try:return _validate(output)
    except DisplayError as exc:return str(exc)
