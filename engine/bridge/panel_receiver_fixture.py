"""Pure receiver HARNESS state, not durable replay protection or authentication.
No I/O, real clock, storage, relay, UI or action paths. Snapshot seq does not
identify view composition: view_anchor is ALWAYS None. Caller rollback, clock
lies and reinitialization cannot be detected. All current votes remain masked.
"""
import json
import math
import re
from functools import wraps
from engine.bridge import panel_display_age as pda, panel_snapshot as ps

VERSION = 'PANEL_RECEIVER_FIXTURE_V1'
MAX_STATE_BYTES, MAX_STATE_DEPTH, MAX_STATE_NODES = 32768, 14, 16000
MAX_OUTPUT_BYTES, MAX_OUTPUT_DEPTH, MAX_OUTPUT_NODES = 65536, 18, 32000
MAX_CLOCK, MAX_SEQ = 2**53, 2000000000
EVENT_EMPTY, EVENT_REPLAY, EVENT_DUPLICATE = 'EMPTY', 'REPLAY', 'DUPLICATE'
EVENT_ACCEPTED, EVENT_TICK = 'ACCEPTED', 'TICK'
EVENTS = frozenset(('EMPTY','REPLAY','DUPLICATE','ACCEPTED','TICK'))
ERROR_INVALID_INPUT, ERROR_INVALID_CLOCK = 'INVALID_INPUT', 'INVALID_CLOCK'
ERROR_STREAM_MISMATCH, ERROR_EQUIVOCATION = 'STREAM_MISMATCH', 'EQUIVOCATION'
ERROR_LIMIT_EXCEEDED = 'LIMIT_EXCEEDED'
STATE_KEYS = frozenset(('v','expected_boot_id','receiver_epoch','seq_floor',
                       'last_asof_us','original_panel','received_us','transit_upper_us'))
BOOT = re.compile('[A-Za-z0-9_-]{1,64}')
EPOCH = re.compile('[A-Za-z0-9_.-]{1,64}')
class ReceiverError(ValueError):
    """Fixed non-sensitive code only."""

def _fail(code='INVALID_INPUT'):
    raise ReceiverError(code)

def _public(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ReceiverError:
            raise
        except pda.DisplayError as exc:
            _fail(str(exc) if str(exc) in ('INVALID_INPUT','INVALID_CLOCK','LIMIT_EXCEEDED') else 'INVALID_INPUT')
        except (ValueError, TypeError, KeyError, IndexError, AttributeError,
                OverflowError, RecursionError, ArithmeticError, UnicodeError):
            _fail()
    return run

def _json_bound(obj, max_bytes, max_depth, max_nodes):
    """Exact types/key-inclusive budgets BEFORE serialization; cycles rejected."""
    nodes = 0
    def visit(value, depth, parents):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes or depth > max_depth:
            _fail('LIMIT_EXCEEDED')
        typ = type(value)
        if typ in (dict, list):
            if id(value) in parents:
                _fail()
            if len(value) > max_nodes:
                _fail('LIMIT_EXCEEDED')
            parents = parents | {id(value)}
            if typ is dict:
                for key, child in value.items():
                    if type(key) is not str:
                        _fail()
                    visit(key, depth + 1, parents)
                    visit(child, depth + 1, parents)
            else:
                for child in value:
                    visit(child, depth + 1, parents)
        elif typ is str:
            if len(value) > max_bytes:
                _fail('LIMIT_EXCEEDED')
            value.encode('utf8')
        elif typ is int:
            if value.bit_length() > 128:
                _fail('LIMIT_EXCEEDED')
        elif typ is float:
            if not math.isfinite(value):
                _fail()
        elif typ not in (bool, type(None)):
            _fail()
    visit(obj, 0, frozenset())
    size = 0
    for chunk in json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':')).iterencode(obj):
        size += len(chunk.encode('utf8'))
        if size > max_bytes:
            _fail('LIMIT_EXCEEDED')

def _canonical_json(obj):
    # Only after exact-type/shape/size validation. Arrays retain their order;
    # 1 and 1.0 intentionally differ, unlike Python equality.
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))

def _copy(obj):
    return json.loads(_canonical_json(obj))

def _label(value, pattern, code='INVALID_INPUT'):
    if type(value) is not str or pattern.fullmatch(value) is None:
        _fail(code)

def _integer(value, maximum, code='INVALID_INPUT'):
    if type(value) is not int or not 0 <= value <= maximum:
        _fail(code)

def _clock(value):
    _integer(value, MAX_CLOCK, 'INVALID_CLOCK')

def _panel(panel):
    # The owning validator bounds original types/size before serialization.
    if ps.validate_panel_snapshot(panel) is not None:
        _fail()
    _label(panel['snapshot']['boot_id'], BOOT)
    _integer(panel['snapshot']['seq'], MAX_SEQ)

def _state(state):
    _json_bound(state, MAX_STATE_BYTES, MAX_STATE_DEPTH, MAX_STATE_NODES)
    if type(state) is not dict or set(state) != STATE_KEYS:
        _fail()
    if type(state['v']) is not str or state['v'] != VERSION:
        _fail()
    _label(state['expected_boot_id'], BOOT)
    _label(state['receiver_epoch'], EPOCH)
    _integer(state['seq_floor'], MAX_SEQ)
    for key in ('last_asof_us','received_us','transit_upper_us'):
        if state[key] is not None:
            _clock(state[key])
    panel = state['original_panel']
    if panel is None:
        if state['received_us'] is not None or state['transit_upper_us'] is not None:
            _fail()
    else:
        _panel(panel)
        if panel['snapshot']['boot_id'] != state['expected_boot_id']:
            _fail('STREAM_MISMATCH')
        if panel['snapshot']['seq'] <= state['seq_floor']:
            _fail()
        if state['last_asof_us'] is None or state['received_us'] is None:
            _fail()
        if state['received_us'] > state['last_asof_us']:
            _fail('INVALID_CLOCK')

@_public
def new_receiver(expected_boot_id, receiver_epoch, seq_floor):
    _label(expected_boot_id, BOOT)
    _label(receiver_epoch, EPOCH)
    _integer(seq_floor, MAX_SEQ)
    result = dict(v=VERSION,expected_boot_id=expected_boot_id,receiver_epoch=receiver_epoch,
                  seq_floor=seq_floor,last_asof_us=None,original_panel=None,
                  received_us=None,transit_upper_us=None)
    _state(result)
    return result

def _project(state):
    return pda.project_display(state['original_panel'],snapshot_anchor=dict(
        expected_epoch=state['receiver_epoch'],observed_epoch=state['receiver_epoch'],
        received_us=state['received_us'],asof_us=state['last_asof_us'],
        transit_upper_us=state['transit_upper_us']),view_anchor=None)

@_public
def receive_step(state, panel, now_us, transit_upper_us=None, *, observed_epoch):
    _state(state)
    _label(observed_epoch, EPOCH, 'INVALID_CLOCK')
    if observed_epoch != state['receiver_epoch']:
        _fail('INVALID_CLOCK')
    _clock(now_us)
    if state['last_asof_us'] is not None and now_us < state['last_asof_us']:
        _fail('INVALID_CLOCK')
    if transit_upper_us is not None:
        _clock(transit_upper_us)
    if panel is not None:
        _panel(panel)  # Malformed replay is never ignored.
        if panel['snapshot']['boot_id'] != state['expected_boot_id']:
            _fail('STREAM_MISMATCH')
    old = state['original_panel']
    if panel is None:
        event = EVENT_EMPTY if old is None else EVENT_TICK
    elif panel['snapshot']['seq'] <= state['seq_floor'] or old is not None and panel['snapshot']['seq'] < old['snapshot']['seq']:
        event = EVENT_REPLAY
    elif old is not None and panel['snapshot']['seq'] == old['snapshot']['seq']:
        if _canonical_json(panel) != _canonical_json(old):
            _fail('EQUIVOCATION')
        event = EVENT_DUPLICATE
    else:
        event = EVENT_ACCEPTED
    if event != EVENT_ACCEPTED and transit_upper_us is not None:
        _fail()
    # ALL validation above precedes even the isolated copy/update.
    result = _copy(state)
    result['last_asof_us'] = now_us
    if event == EVENT_ACCEPTED:
        result.update(original_panel=_copy(panel),received_us=now_us,transit_upper_us=transit_upper_us)
    _state(result)
    display = None if result['original_panel'] is None else _project(result)
    wrapper = dict(state=result,event=event,display=display)
    _json_bound(wrapper, MAX_OUTPUT_BYTES, MAX_OUTPUT_DEPTH, MAX_OUTPUT_NODES)
    return wrapper

def validate_receiver_state(state):
    """Shape/coherence only, not provenance, first receipt or rollback proof."""
    try:
        _state(state)
        return None
    except ReceiverError as exc:
        return str(exc)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        return 'INVALID_INPUT'

def validate_receiver_output(output):
    """Recompute from supplied state, not historical transition/authentication.
    Event compatibility cannot prove whether a frame was actually received.
    A caller can forge consistent state+display or roll back to prior state.
    """
    try:
        _json_bound(output, MAX_OUTPUT_BYTES, MAX_OUTPUT_DEPTH, MAX_OUTPUT_NODES)
        if type(output) is not dict or set(output) != {'state','event','display'}:
            return 'INVALID_INPUT'
        _state(output['state'])
        state,event,display = output['state'],output['event'],output['display']
        if type(event) is not str or event not in EVENTS or state['last_asof_us'] is None:
            return 'INVALID_INPUT'
        cached = state['original_panel'] is not None
        if event == EVENT_EMPTY and cached or event in (EVENT_TICK,EVENT_DUPLICATE,EVENT_ACCEPTED) and not cached:
            return 'INVALID_INPUT'
        if event == EVENT_ACCEPTED and state['received_us'] != state['last_asof_us']:
            return 'INVALID_INPUT'
        if not cached:
            return None if display is None else 'INVALID_INPUT'
        if pda.validate_panel_display_age(display) is not None:
            return 'INVALID_INPUT'
        if _canonical_json(display) != _canonical_json(_project(state)):
            return 'INVALID_INPUT'
        return None
    except ReceiverError as exc:
        return str(exc)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        return 'INVALID_INPUT'
