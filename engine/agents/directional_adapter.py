"""Inert offline fixture adapter. Hashes check identity, not authenticity.
No account, persistence, source-TTL verification or execution authority.
"""
from dataclasses import dataclass, field, fields
from decimal import Decimal, Context, localcontext
import hashlib
import json
import re
from functools import wraps
from engine.agents.directional_contract import AGENT_IDS, SCOPE_FIELDS, build_directional_vote
from engine.agents.directional_selection import select, VERSION as SELECT_VERSION
from engine.agents import directional_scoreboard as sb

VERSION = 'offline_adapter_v1_us_mono_utc_ms_grid6_weights12'
INITIAL = 'FINAL_INITIAL_NO_PREVIOUS_CONTRACT'
FINAL = 'FINAL_POST_SETTLEMENT'
PENDING = 'PENDING_PROVISIONAL'
CTX = Context(prec=50)
FLAGS = {'execution_allowed': False, 'purchase_gate': False, 'calibrated': False}

class AdapterError(ValueError):
    pass

def _public(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except AdapterError:
            raise
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, ArithmeticError, AttributeError, RecursionError, UnicodeError):
            raise AdapterError('invalid_public_input') from None
    return call

def _bound(value):
    stack = [(value, 0, frozenset())]
    nodes = chars = 0
    while stack:
        v, depth, parents = stack.pop()
        nodes += 1
        if nodes > 4000 or depth > 8:
            raise AdapterError('bounds')
        t = type(v)
        if t in (dict, list):
            if id(v) in parents:
                raise AdapterError('cycle')
            if len(v) > 4000:
                raise AdapterError('bounds')
            ps = parents | {id(v)}
            if t is dict:
                for k, x in v.items():
                    if type(k) is not str:
                        raise AdapterError('key_type')
                    stack.extend(((k, depth + 1, ps), (x, depth + 1, ps)))
            else:
                stack.extend((x, depth + 1, ps) for x in v)
        elif t is str:
            chars += len(v)
            if chars > 32768:
                raise AdapterError('bounds')
        elif t is int:
            if not -2**53 <= v <= 2**53:
                raise AdapterError('integer_bounds')
        elif t not in (bool, type(None)):
            raise AdapterError('noncanonical_type')
    try:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        if len(text.encode('utf8')) > 32768:
            raise AdapterError('bounds')
        return text
    except (UnicodeError, ValueError, TypeError) as e:
        raise AdapterError('json') from e

def _pairs(items):
    out = {}
    for k, v in items:
        if k in out:
            raise AdapterError('duplicate_json_key')
        out[k] = v
    return out

@_public
def load_json(text):
    """Bounded closed-schema consumers validate the returned JSON further."""
    if type(text) is not str or len(text) > 32768:
        raise AdapterError('json_bounds')
    try:
        if len(text.encode('utf8')) > 32768:
            raise AdapterError('json_bounds')
        out = json.loads(text, object_pairs_hook=_pairs, parse_float=lambda _: _reject('float_json'), parse_constant=lambda _: _reject('constant_json'))
        _bound(out)
        return out
    except (ValueError, RecursionError, UnicodeError) as e:
        raise AdapterError('invalid_json') from e

def _reject(reason):
    raise AdapterError(reason)

def _shape(v, names):
    if type(v) is not dict or set(v) != set(names.split()):
        raise AdapterError('closed_schema')

def _str(v):
    if type(v) is not str or not v or len(v.encode('utf8')) > 128:
        raise AdapterError('identity')
    return v

def _int(v, positive=False):
    if type(v) is not int or not (1 if positive else 0) <= v <= 2**53:
        raise AdapterError('integer')
    return v

def _dec(v, places, lo, hi):
    if type(v) is not str or len(v) > 40 or re.fullmatch(r'(?:0|[1-9][0-9]{0,15})(?:\.[0-9]+)?', v) is None:
        raise AdapterError('decimal')
    with localcontext(CTX):
        d = Decimal(v)
        q = Decimal(1).scaleb(-places)
        if not lo <= d <= hi or d % q:
            raise AdapterError('decimal_grid')
        return format(d.quantize(q), 'f')

def _seconds(us):
    _int(us)
    # V2 takes seconds as int/float. Reject instead of silently losing microseconds.
    x = us / 1000000
    if Decimal(str(x)) * 1000000 != us:
        raise AdapterError('clock_precision_loss')
    return x

def _false(obj):
    if any(type(getattr(obj, k, None)) is not bool or getattr(obj, k) for k in FLAGS):
        raise AdapterError('authority_invariant')

@dataclass(frozen=True)
class Receipt:
    payload: str
    digest: str
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

@dataclass(frozen=True)
class Bundle:
    receipt: Receipt
    execution: str | None
    terminal: str | None
    version: str = field(default=VERSION, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

@dataclass(frozen=True)
class ReplayBundle:
    bundles: tuple
    replay: sb.Replay
    version: str = field(default=VERSION, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

def _records_ingress(records):
    if type(records) is not dict or len(records) > 11:
        raise AdapterError('records')
    # Preserve raw absence/action/scope/reasons. Validate grid before canonical copy.
    out = {}
    for name, r in records.items():
        if type(name) is not str or name not in AGENT_IDS:
            raise AdapterError('agent_id')
        _shape(r, 'scope status action confidence reason_code')
        c = r['confidence']
        if r['status'] == 'available':
            if type(c) not in (int, float) or not 0 <= c <= 1:
                raise AdapterError('confidence')
            c = _dec('0' if c == 0 else str(c), 6, Decimal(0), Decimal(1))
        elif c is not None:
            raise AdapterError('absence')
        out[name] = dict(r, confidence=c)
    return load_json(_bound(out))

def _trust(t):
    _shape(t, 'scope eligible_symbols weights clock_epoch received_us checked_us produced_us validated_utc_ms receipt_ttl_us phase phase_id parent_phase_id knowledge_snapshot_id parent_knowledge_snapshot_id lineage expected source_fixture dependencies')
    if type(t['scope']) is not dict or set(t['scope']) != SCOPE_FIELDS:
        raise AdapterError('scope_shape')
    scope = t['scope']
    _int(scope['evidence_asof_ms'], True)
    if type(t['eligible_symbols']) is not list or not t['eligible_symbols'] or len(t['eligible_symbols']) > 1000 or any(type(x) is not str or re.fullmatch(r'frx[A-Z]{6}', x) is None or x[3:6] == x[6:] for x in t['eligible_symbols']):
        raise AdapterError('eligible_type')
    if t['eligible_symbols'] != sorted(set(t['eligible_symbols'])):
        raise AdapterError('eligible_order')
    for k in ('phase_id', 'knowledge_snapshot_id'):
        _str(t[k])
    if t['parent_phase_id'] is not None:
        _str(t['parent_phase_id'])
        if t['parent_phase_id'] == t['phase_id']:
            raise AdapterError('phase_self_parent')
    if t['parent_knowledge_snapshot_id'] is not None:
        _str(t['parent_knowledge_snapshot_id'])
        if t['parent_knowledge_snapshot_id'] == t['knowledge_snapshot_id']:
            raise AdapterError('snapshot_self_parent')
    _str(t['clock_epoch'])
    for k in ('checked_us', 'produced_us', 'validated_utc_ms'):
        _int(t[k])
    if t['scope']['evidence_asof_ms'] > t['validated_utc_ms'] or t['produced_us'] > t['checked_us']:
        raise AdapterError('future_evidence_or_production')
    if type(t['receipt_ttl_us']) is not int or t['receipt_ttl_us'] != 30000000 or not 0 <= t['checked_us'] - t['produced_us'] <= t['receipt_ttl_us']:
        raise AdapterError('receipt_ttl')
    _shape(t['expected'], 'account environment profile currency')
    for v in t['expected'].values():
        _str(v)
    if t['expected']['environment'] != 'demo' or t['expected']['profile'] != sb.FAMILY or re.fullmatch('[A-Z]{3}', t['expected']['currency']) is None:
        raise AdapterError('expected_profile')
    if t['source_fixture'] is not True:
        raise AdapterError('fixture_only')
    if type(t['dependencies']) is not list or not 1 <= len(t['dependencies']) <= 11:
        raise AdapterError('dependencies')
    ids = []
    for dep in t['dependencies']:
        _shape(dep, 'id version cutoff_utc_ms pin publication_utc_ms revision source_ttl_verified')
        for k in ('id', 'version', 'pin'):
            _str(dep[k])
        ids.append(dep['id'])
        _int(dep['cutoff_utc_ms'])
        if dep['cutoff_utc_ms'] > t['validated_utc_ms'] or dep['cutoff_utc_ms'] > t['scope']['evidence_asof_ms']:
            raise AdapterError('future_cutoff')
        if dep['publication_utc_ms'] is not None:
            _int(dep['publication_utc_ms'])
            if dep['publication_utc_ms'] > dep['cutoff_utc_ms']:
                raise AdapterError('publication_after_cutoff')
        if dep['revision'] is not None:
            _str(dep['revision'])
        if dep['source_ttl_verified'] is not False:
            raise AdapterError('fixture_no_source_ttl_proof')
    if len(set(ids)) != len(ids) or ids != sorted(ids):
        raise AdapterError('dependency_order')
    line = t['lineage']
    _shape(line, 'provisional_digest previous_contract settlement_pin initial_empty_pin')
    if line['provisional_digest'] is not None:
        if type(line['provisional_digest']) is not str or re.fullmatch('[a-f0-9]{64}', line['provisional_digest']) is None:
            raise AdapterError('lineage')
    if t['phase'] == INITIAL:
        if t['parent_knowledge_snapshot_id'] is not None or t['parent_phase_id'] is not None:
            raise AdapterError('initial_snapshot_parent')
        if line['previous_contract'] is not None or line['settlement_pin'] is not None:
            raise AdapterError('initial_lineage')
        _str(line['initial_empty_pin'])
    elif t['phase'] == FINAL:
        if t['parent_knowledge_snapshot_id'] is None or t['parent_phase_id'] is None or line['provisional_digest'] is None:
            raise AdapterError('final_snapshot_lineage')
        _str(line['previous_contract']); _str(line['settlement_pin'])
        if line['initial_empty_pin'] is not None:
            raise AdapterError('settlement_lineage')
    elif t['phase'] == PENDING:
        _str(line['previous_contract'])
        if line['settlement_pin'] is not None or line['initial_empty_pin'] is not None:
            raise AdapterError('pending_lineage')
    else:
        raise AdapterError('phase')
    if type(t['eligible_symbols']) is not list or t['eligible_symbols'] != sorted(set(t['eligible_symbols'])):
        raise AdapterError('eligible_order')
    if type(t['weights']) is not list or len(t['weights']) != 11:
        raise AdapterError('weights')
    for name, item in zip(AGENT_IDS, t['weights']):
        if type(item) is not list or len(item) != 2 or item[0] != name or type(item[0]) is not str:
            raise AdapterError('weight_order')
        if item[1] != _dec(item[1], 12, Decimal('.1'), Decimal(1)):
            raise AdapterError('weight_not_canonical12')
    if type(t['received_us']) is not dict:
        raise AdapterError('receipts')
    for v in t['received_us'].values():
        _int(v)

def _compute(canonical_records, trusted):
    # All dicts below were already bounded/canonical-copied.
    _trust(trusted)
    records = {}
    for a, r in canonical_records.items():
        _shape(r, 'scope status action confidence reason_code')
        c = r['confidence']
        if r['status'] == 'available':
            if c != _dec(c, 6, Decimal(0), Decimal(1)):
                raise AdapterError('confidence_not_canonical6')
            c = float(c)
        records[a] = dict(r, confidence=c)
    now = _seconds(trusted['checked_us'])
    receipts = {a: _seconds(v) for a, v in trusted['received_us'].items()}
    scope = trusted['scope']
    args = dict(trusted_scope=scope, eligible_symbols=frozenset(trusted['eligible_symbols']), received_mono=receipts, now_mono=now)
    try:
        env = build_directional_vote(records, **args)
        result = select(records, **args, policy_weights=tuple(tuple(x) for x in trusted['weights']), weight_version=scope['weight_version'], config_version=scope['config_version'], memory_version=scope['memory_version'])
    except (TypeError, ValueError, OverflowError, KeyError) as e:
        raise AdapterError('v2_or_selection_rejected') from e
    agents = []
    for e in env.agents:
        if e.id in records:
            age = trusted['checked_us'] - trusted['received_us'][e.id]
            # Reject any float-seconds subtraction that crosses the exact 30s fence.
            if (e.status == 'stale') != (age > 30000000):
                raise AdapterError('clock_boundary_precision')
        else:
            age = None
        agents.append(dict(id=e.id, status=e.status, action=e.action, confidence=None if e.confidence is None else _dec(str(e.confidence), 6, Decimal(0), Decimal(1)), reason=e.reason_code, age_us=age))
    output = {}
    for f in fields(result):
        v = getattr(result, f.name)
        def arrays(x):
            return [arrays(y) for y in x] if type(x) is tuple else x
        output[f.name] = arrays(v)
    output['scores'] = [[k, _dec(v, 18, Decimal(0), Decimal(11))] for k, v in result.scores]
    for k in ('configured_weight_sum', 'margin', 'threshold'):
        output[k] = _dec(getattr(result, k), 18, Decimal(0), Decimal(11))
    return {'version': VERSION, 'selection_version': SELECT_VERSION, 'inputs': {'records': canonical_records, 'trusted': trusted}, 'selection': output, 'agents': agents, 'source_gate': 'FIXTURE_ONLY_NO_SOURCE_TTL_PROOF', **FLAGS}

def _receipt(payload):
    text = _bound(payload)
    return Receipt(text, hashlib.sha256((VERSION + '\n' + text).encode('utf8')).hexdigest())

@_public
def freeze(records, *, trusted):
    """Trusted fixture harness freezes expected account BEFORE execution exists."""
    c = _records_ingress(records)
    t = load_json(_bound(trusted))
    return _receipt(_compute(c, t))

@_public
def revalidate(receipt):
    if type(receipt) is not Receipt:
        raise AdapterError('receipt_type')
    _false(receipt)
    p = load_json(receipt.payload)
    _shape(p, 'version selection_version inputs selection agents source_gate execution_allowed purchase_gate calibrated')
    _shape(p['inputs'], 'records trusted')
    rebuilt = _receipt(_compute(p['inputs']['records'], p['inputs']['trusted']))
    if rebuilt != receipt:
        raise AdapterError('receipt_recomputation_mismatch')
    return p

EXEC_FIELDS = 'version account environment profile currency contract direction symbol duration_s receipt_digest confirmation buy_price total_payout clock_epoch executed_us executed_utc_ms execution_pin execution_allowed purchase_gate calibrated'
TERM_FIELDS = 'version account contract original_terminal_utc_ms clock_epoch ordering_pin evidence_pin endpoint_pin parser_version fixture_finality execution_allowed purchase_gate calibrated'

def _flags_dict(d):
    if any(d[k] is not False for k in FLAGS):
        raise AdapterError('authority_invariant')

def _execution(text, p, digest):
    d = load_json(text)
    _shape(d, EXEC_FIELDS); _flags_dict(d)
    t, s = p['inputs']['trusted'], p['selection']
    if d['version'] != VERSION or d['confirmation'] != 'CONFIRMED_FIXTURE':
        raise AdapterError('unconfirmed_fixture')
    if t['phase'] not in (FINAL, INITIAL) or s['result'] not in ('BUY', 'SELL'):
        raise AdapterError('not_executable_result_or_phase')
    if any(d[k] != t['expected'][k] or type(d[k]) is not str for k in ('account', 'environment', 'profile', 'currency')):
        raise AdapterError('independent_account_profile_mismatch')
    if d['receipt_digest'] != digest or d['direction'] != s['result'] or d['symbol'] != t['scope']['symbol'] or type(d['duration_s']) is not int or d['duration_s'] != 900:
        raise AdapterError('execution_binding_mismatch')
    _str(d['contract']); _str(d['execution_pin'])
    if d['clock_epoch'] != t['clock_epoch'] or type(d['clock_epoch']) is not str:
        raise AdapterError('execution_epoch')
    _int(d['executed_us']); _int(d['executed_utc_ms'])
    if d['executed_us'] < t['checked_us'] or d['executed_us'] - t['produced_us'] > t['receipt_ttl_us'] or d['executed_utc_ms'] < t['validated_utc_ms']:
        raise AdapterError('execution_ttl_or_time')
    for k in ('buy_price', 'total_payout'):
        _dec(d[k], 12, Decimal('.000000000001'), Decimal('9999999999999999'))
    return d

def _terminal(text, e):
    d = load_json(text)
    _shape(d, TERM_FIELDS); _flags_dict(d)
    if d['version'] != VERSION or d['account'] != e['account'] or d['contract'] != e['contract'] or d['fixture_finality'] is not True or d['clock_epoch'] != 'unix_utc_ms_v1':
        raise AdapterError('terminal_binding')
    _int(d['original_terminal_utc_ms'], True)
    if d['original_terminal_utc_ms'] < e['executed_utc_ms']:
        raise AdapterError('terminal_before_execution')
    for k in ('ordering_pin', 'evidence_pin', 'endpoint_pin', 'parser_version'):
        _str(d[k])
    return d

@_public
def bundle(receipt, *, execution=None, terminal=None):
    p = revalidate(receipt)
    et = None if execution is None else _bound(execution)
    tt = None if terminal is None else _bound(terminal)
    if et is not None:
        e = _execution(et, p, receipt.digest)
        if tt is not None:
            _terminal(tt, e)
    elif tt is not None:
        raise AdapterError('terminal_without_execution')
    return Bundle(receipt, et, tt)

EVENT_FIELDS = 'account contract revision_id parent_revision_id status realized_profit fixture_finality provider_event_utc_ms applied_utc_ms external_id kind fixture_correction'

@_public
def replay_set(bundles, *, expected_receipts, expected_terminals, outcomes, initial_weights):
    """Complete fixture set. No durable uniqueness across calls/restarts.
    Expected receipts/terminal pins are supplied independently by trusted harness,
    never selected by outcomes. Returned bundle retains all provenance.
    """
    for items in (bundles, expected_receipts, expected_terminals, outcomes):
        if type(items) is not tuple or len(items) > 100:
            raise AdapterError('set_bounds')
    expected = {}
    for r in expected_receipts:
        revalidate(r)
        if r.digest in expected:
            raise AdapterError('duplicate_expected_receipt')
        expected[r.digest] = r
    term_expected = {}
    for term in expected_terminals:
        text = _bound(term); d = load_json(text)
        _shape(d, TERM_FIELDS)
        _flags_dict(d)
        _str(d['account']); _str(d['contract'])
        key = (d['account'], d['contract'])
        if key in term_expected:
            raise AdapterError('duplicate_expected_terminal')
        term_expected[key] = text
    bindings, accepted, seen_receipts, decisions, contracts = {}, [], {}, {}, {}
    bundle_by_contract = {}
    for b in bundles:
        if type(b) is not Bundle or b.version != VERSION:
            raise AdapterError('bundle_type')
        _false(b)
        p = revalidate(b.receipt)
        if expected.get(b.receipt.digest) != b.receipt:
            raise AdapterError('untrusted_expected_receipt')
        if b.execution is None:
            if b.terminal is not None:
                raise AdapterError('terminal_without_execution')
            accepted.append(b)
            continue
        e = _execution(b.execution, p, b.receipt.digest)
        key = (e['account'], e['contract'])
        t = p['inputs']['trusted']
        decision_key = (e['account'], t['scope']['decision_id'])
        if b.receipt.digest in seen_receipts and seen_receipts[b.receipt.digest] != key or decision_key in decisions and decisions[decision_key] != key or key in contracts and contracts[key] != b.receipt.digest:
            raise AdapterError('set_uniqueness_conflict')
        seen_receipts[b.receipt.digest] = key; decisions[decision_key] = key; contracts[key] = b.receipt.digest
        if b.terminal is None:
            raise AdapterError('missing_terminal_ordering')
        term = _terminal(b.terminal, e)
        if term_expected.get(key) != b.terminal:
            raise AdapterError('independent_terminal_mismatch')
        participants = tuple(sb.Participant(a['id'], a['action'], None if a['confidence'] is None else float(a['confidence']), a['status'], a['status'] != 'stale', a['id'] in p['selection']['effective_policy']) for a in p['agents'])
        scope = t['scope']
        binding = sb.Binding(e['account'], e['contract'], scope['decision_id'], scope['signal_id'], scope['horizon_id'], e['symbol'], e['direction'], term['original_terminal_utc_ms'], participants, scope['weight_version'], term['evidence_pin'], term['endpoint_pin'], term['parser_version'])
        try:
            sb._binding(binding)
        except ValueError as err:
            raise AdapterError('unsupported_legacy_binding_profile') from err
        if key in bindings and (bindings[key] != binding or bundle_by_contract[key] != b):
            raise AdapterError('conflicting_bundle')
        bindings[key] = binding
        bundle_by_contract[key] = b
        accepted.append(b)
    if set(expected) != {b.receipt.digest for b in bundles} or set(term_expected) != set(bindings):
        raise AdapterError('incomplete_expected_set')
    events = []
    for row in outcomes:
        d = load_json(_bound(row)); _shape(d, EVENT_FIELDS)
        _str(d['account']); _str(d['contract'])
        key = (d['account'], d['contract'])
        if key not in bindings:
            raise AdapterError('outcome_without_execution')
        events.append(sb.Event(bindings[key], d['revision_id'], d['parent_revision_id'], d['status'], d['realized_profit'], d['fixture_finality'], d['provider_event_utc_ms'], d['applied_utc_ms'], d['external_id'], d['kind'], d['fixture_correction']))
    try:
        result = sb.replay(tuple(events), expected_bindings=tuple(bindings.values()), initial_weights=initial_weights)
    except ValueError as err:
        raise AdapterError('scoreboard_rejected') from err
    return ReplayBundle(tuple(accepted), result)
