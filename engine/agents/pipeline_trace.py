"""Pure, bounded, OFFLINE fixture trace. No transport, storage or live gates.
Complete manifests and expected records are harness assertions, not signatures,
provider proofs, durable uniqueness, restart recovery, or order authority.
"""
from dataclasses import dataclass, field, replace
from functools import wraps
import hashlib
from engine.agents import directional_adapter as ad
from engine.agents import directional_scoreboard as sb

VERSION = 'offline_trace_v2_phase_guard_us_complete100'
FLAGS = ad.FLAGS

class TraceError(ValueError):
    pass

def _public(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except TraceError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError):
            raise TraceError('MALFORMED_TRACE') from None
    return wrapped

def _shape(d, names):
    ad._shape(d, names)

def _integer(v):
    return ad._int(v)

def _identity(v):
    return ad._str(v)

def _canonical(v):
    return ad._bound(v)

def _hash(v):
    return hashlib.sha256((VERSION + '\n' + _canonical(v)).encode('utf8')).hexdigest()

@dataclass(frozen=True)
class EconomicFixture:
    fixture_id: str
    bundles: tuple
    expected_receipts: tuple
    expected_terminals: tuple
    outcomes: tuple
    initial_weights: tuple

@dataclass(frozen=True)
class Expected:
    account: str
    inventories: tuple = ()
    rearms: tuple = ()
    gates: tuple = ()
    acceptances: tuple = ()
    reconciliations: tuple = ()
    receipts: tuple = ()
    economics: tuple = ()

@dataclass(frozen=True)
class Intent:
    intent_id: str
    attempt_id: str
    receipt_digest: str
    generation: int
    kind: str = field(default='HYPOTHETICAL_SEND_ONLY', init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

@dataclass(frozen=True)
class State:
    exposure: str = 'INITIAL_UNKNOWN'
    preparation: str = 'NOT_STARTED'
    stopped: bool = True
    generation: int = 0
    start_us: int = 0
    phase_start_us: int | None = None
    cutoff_us: int = 0
    clock_epoch: str = ''
    phase_id: str | None = None
    snapshot_id: str | None = None
    parent_snapshot_id: str | None = None
    final_receipt: str | None = None
    reserved_receipt: str | None = None
    final_materialization_hash: str | None = None
    reserved_materialization_hash: str | None = None
    active_attempt: str | None = None
    active_contract: str | None = None
    previous_contract: str | None = None
    inventory_id: str | None = None
    inventory_us: int | None = None
    inventory_positions: tuple = ()
    inventory_conflict: bool = False
    reconciliation_id: str | None = None
    application_us: int | None = None
    application_times: tuple = ()
    pending_materialization: tuple = ()
    materialization_conflicts: tuple = ()
    applied_contracts: tuple = ()
    economic_events: tuple = ()
    ledger: tuple = ()
    economic_replay: ad.ReplayBundle | None = None
    decisions: tuple = ()
    contracts: tuple = ()
    attempts: tuple = ()
    intents: tuple = ()
    reason: str = 'INITIAL_BLOCKED'
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

@dataclass(frozen=True)
class Result:
    state: State
    history: tuple
    manifest: str
    events: tuple
    version: str = field(default=VERSION, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

EVENT_PAYLOADS = {
    'inventory': 'fixture_id',
    'analysis_start': 'phase_id snapshot_id parent_snapshot_id',
    'analysis_complete': '',
    'provisional': 'receipt_digest',
    'final': 'receipt_digest',
    'reserve': 'receipt_digest generation gate_fixture',
    'attempt': 'generation',
    'accepted': 'fixture_id',
    'stop': 'generation',
    'rearm': 'fixture_id generation',
    'terminal_apply': 'fixture_id contract',
    'correction': 'fixture_id contract',
    'reconcile': 'fixture_id',
    'crash': '', 'timeout': '', 'lease_expired': '',
    'expiry_or_mtm': '',
    'boundary': 'trace_id',
}

def _events(events, spec):
    if type(events) is not tuple or not 1 <= len(events) <= 100:
        raise TraceError('MALFORMED_TRACE')
    copied = []
    previous_us = spec['start_us']
    previous_utc = None
    for i, raw in enumerate(events):
        e = ad.load_json(_canonical(raw))
        _shape(e, 'seq us utc_ms clock_epoch kind payload')
        if type(e['seq']) is not int or e['seq'] != i:
            raise TraceError('MALFORMED_TRACE')
        _integer(e['us']); _integer(e['utc_ms']); _identity(e['clock_epoch'])
        if type(e['kind']) is not str or e['kind'] not in EVENT_PAYLOADS:
            raise TraceError('MALFORMED_TRACE')
        _shape(e['payload'], EVENT_PAYLOADS[e['kind']])
        for key, value in e['payload'].items():
            if key == 'generation':
                _integer(value)
            elif key == 'parent_snapshot_id' and value is None:
                pass
            else:
                _identity(value)
        if e['clock_epoch'] != spec['clock_epoch'] or not previous_us <= e['us'] <= spec['cutoff_us'] or previous_utc is not None and e['utc_ms'] < previous_utc:
            raise TraceError('MALFORMED_TRACE')
        previous_us, previous_utc = e['us'], e['utc_ms']
        copied.append(e)
    if copied[-1]['kind'] != 'boundary' or copied[-1]['payload']['trace_id'] != spec['trace_id'] or any(e['kind'] == 'boundary' for e in copied[:-1]):
        raise TraceError('INCOMPLETE_TRACE')
    return copied

@_public
def seal(events, *, trace_id, account, start_us, cutoff_us, clock_epoch):
    """Harness helper. Caller supplies the resulting manifest independently.
    Re-sealing a truncated trace is NOT proof of completeness or durable history.
    """
    for v in (trace_id, account, clock_epoch):
        _identity(v)
    _integer(start_us); _integer(cutoff_us)
    if cutoff_us < start_us:
        raise TraceError('MALFORMED_TRACE')
    spec = dict(version=VERSION, trace_id=trace_id, account=account, start_us=start_us, cutoff_us=cutoff_us, clock_epoch=clock_epoch, checkpoint='INITIAL_UNKNOWN_STOPPED_G0', event_count=len(events), final_seq=len(events)-1, final_us=cutoff_us, events_digest='pending')
    copied = _events(events, spec)
    if copied[-1]['us'] != cutoff_us:
        raise TraceError('INCOMPLETE_TRACE')
    # Each event bounded separately, and whole trace <=100*32KiB, no depth boost.
    spec['events_digest'] = hashlib.sha256(''.join(_canonical(e)+'\n' for e in copied).encode('utf8')).hexdigest()
    return _canonical(spec)

def _fixtures(items, names, account):
    if type(items) is not tuple or len(items) > 100:
        raise TraceError('MALFORMED_EXPECTED')
    out = {}
    for raw in items:
        d = ad.load_json(_canonical(raw)); _shape(d, names)
        for k in ('fixture_id', 'account'):
            _identity(d[k])
        if d['account'] != account or d['fixture_id'] in out:
            raise TraceError('MALFORMED_EXPECTED')
        for k, v in d.items():
            if k in ('us', 'generation'):
                _integer(v)
            elif k == 'positions':
                if type(v) is not list or len(v) > 100 or any(type(x) is not str or not x for x in v) or len(set(v)) != len(v):
                    raise TraceError('MALFORMED_EXPECTED')
            elif k not in ('fixture_id', 'account'):
                _identity(v)
        out[d['fixture_id']] = d
    return out

def _expected(expected, spec):
    if type(expected) is not Expected or expected.account != spec['account'] or type(expected.account) is not str:
        raise TraceError('MALFORMED_EXPECTED')
    inv = _fixtures(expected.inventories, 'fixture_id account positions us clock_epoch', expected.account)
    rearms = _fixtures(expected.rearms, 'fixture_id account generation', expected.account)
    gates = _fixtures(expected.gates, 'fixture_id account receipt_digest generation', expected.account)
    accepts = _fixtures(expected.acceptances, 'fixture_id account contract receipt_digest direction attempt_id', expected.account)
    recon = _fixtures(expected.reconciliations, 'fixture_id account contract economic_hash inventory_id', expected.account)
    for v in inv.values():
        if v['clock_epoch'] != spec['clock_epoch'] or not spec['start_us'] <= v['us'] <= spec['cutoff_us']:
            raise TraceError('MALFORMED_EXPECTED')
    receipts = {}
    if type(expected.receipts) is not tuple or len(expected.receipts) > 100:
        raise TraceError('MALFORMED_EXPECTED')
    for receipt in expected.receipts:
        p = ad.revalidate(receipt)
        if receipt.digest in receipts or p['inputs']['trusted']['expected']['account'] != expected.account:
            raise TraceError('MALFORMED_EXPECTED')
        receipts[receipt.digest] = (receipt, p)
    if type(expected.economics) is not tuple or len(expected.economics) > 100:
        raise TraceError('MALFORMED_EXPECTED')
    economics = {}
    for f in expected.economics:
        if type(f) is not EconomicFixture or type(f.fixture_id) is not str or f.fixture_id in economics:
            raise TraceError('MALFORMED_EXPECTED')
        economics[f.fixture_id] = f
    return inv, rearms, gates, accepts, recon, receipts, economics

@_public
def attempt_identity(account, decision_id, receipt_digest, generation):
    """Deterministic inert ID, not a credential or permission."""
    for v in (account, decision_id, receipt_digest):
        _identity(v)
    _integer(generation)
    return _hash(dict(account=account, decision_id=decision_id, receipt_digest=receipt_digest, generation=generation))

@_public
def run_trace(events, *, manifest, expected):
    spec = ad.load_json(manifest)
    _shape(spec, 'version trace_id account start_us cutoff_us clock_epoch checkpoint event_count final_seq final_us events_digest')
    if spec['version'] != VERSION or spec['checkpoint'] != 'INITIAL_UNKNOWN_STOPPED_G0':
        raise TraceError('MALFORMED_MANIFEST')
    for k in ('trace_id', 'account', 'clock_epoch', 'events_digest'):
        _identity(spec[k])
    for k in ('start_us', 'cutoff_us', 'event_count', 'final_seq', 'final_us'):
        _integer(spec[k])
    if manifest != seal(events, trace_id=spec['trace_id'], account=spec['account'], start_us=spec['start_us'], cutoff_us=spec['cutoff_us'], clock_epoch=spec['clock_epoch']):
        raise TraceError('INCOMPLETE_TRACE')
    copied = _events(events, spec)
    inv, rearms, gates, accepts, recon, receipts, economics = _expected(expected, spec)
    state = State(start_us=spec['start_us'], cutoff_us=spec['cutoff_us'], clock_epoch=spec['clock_epoch'])
    history = []
    for event in copied:
        k, p = event['kind'], event['payload']
        changes = {}
        reason = 'OBSERVED'
        def block(code):
            return code
        if k == 'inventory':
            f = inv.get(p['fixture_id'])
            if f is None or f['us'] > event['us']:
                reason = block('INVENTORY_UNVERIFIED')
            elif state.inventory_us is not None and f['us'] < state.inventory_us:
                reason = block('STALE_INVENTORY_IGNORED')
            elif state.inventory_us == f['us'] and tuple(sorted(f['positions'])) != state.inventory_positions:
                changes['inventory_conflict'] = True
                reason = block('INVENTORY_SAME_TIME_CONFLICT')
            else:
                # Track account inventory independently even during OPEN/SETTLING.
                changes.update(inventory_id=f['fixture_id'], inventory_us=f['us'], inventory_positions=tuple(sorted(f['positions'])))
                if state.inventory_conflict:
                    reason = block('INVENTORY_CONFLICT_STICKY')
                elif state.exposure == 'INITIAL_UNKNOWN':
                    changes['exposure'] = 'EXTERNAL_OPEN' if f['positions'] else 'NONE_FIXTURE'
                elif f['positions'] and state.exposure in ('NONE_FIXTURE', 'RESERVED_FIXTURE'):
                    changes['exposure'] = 'EXTERNAL_OPEN'
                    reason = 'EXTERNAL_POSITION_OBSERVED'
                else:
                    reason = block('INVENTORY_CANNOT_RELEASE_EXPOSURE')
        elif k == 'analysis_start':
            if state.preparation != 'NOT_STARTED' and not (state.preparation in ('FINAL', 'PREPARING_NEXT') and state.exposure in ('OPEN_FIXTURE', 'ATTEMPT_UNKNOWN', 'SETTLING_FIXTURE', 'NONE_FIXTURE') and p['parent_snapshot_id'] == state.snapshot_id):
                reason = block('ANALYSIS_ALREADY_STARTED')
            elif state.preparation == 'NOT_STARTED' and event['us'] != state.start_us:
                reason = block('ANALYSIS_START_MISMATCH')
            elif p['snapshot_id'] == p['parent_snapshot_id']:
                reason = block('SNAPSHOT_SELF_PARENT')
            elif state.phase_id == p['phase_id'] and state.snapshot_id != p['snapshot_id']:
                # Reject reuse of CURRENT phase_id under another snapshot
                reason = block('PHASE_ID_REUSED')
            else:
                changes.update(preparation='INITIAL_ANALYSIS' if state.preparation == 'NOT_STARTED' else 'PREPARING_NEXT', phase_id=p['phase_id'], snapshot_id=p['snapshot_id'], parent_snapshot_id=p['parent_snapshot_id'], phase_start_us=event['us'])
        elif k == 'analysis_complete':
            # Initial phase requires analysis_complete with 900s from phase_start_us
            # Subsequent phases (PREPARING_NEXT) also require 900s from their phase_start_us
            if state.phase_start_us is None:
                reason = block('WARMUP_INCOMPLETE')
            elif state.preparation == 'INITIAL_ANALYSIS':
                if event['us'] - state.phase_start_us < 900000000:
                    reason = block('WARMUP_INCOMPLETE')
                else:
                    changes['preparation'] = 'PREPARING_NEXT'
            elif state.preparation == 'PREPARING_NEXT':
                if event['us'] - state.phase_start_us < 900000000:
                    reason = block('PHASE_ANALYSIS_INCOMPLETE')
                else:
                    changes['preparation'] = 'PREPARING_NEXT'
            else:
                # Only accept completion from INITIAL_ANALYSIS or PREPARING_NEXT
                if state.preparation in ('PROVISIONAL', 'FINAL'):
                    reason = block('PHASE_ANALYSIS_INCOMPLETE')
                else:
                    reason = block('WARMUP_INCOMPLETE')
        elif k in ('provisional', 'final'):
            entry = receipts.get(p['receipt_digest'])
            if entry is None:
                reason = block('RECEIPT_NOT_EXPECTED')
            else:
                _, receipt = entry
                t = receipt['inputs']['trusted']
                if t['clock_epoch'] != state.clock_epoch or t['checked_us'] > event['us'] or t['scope']['evidence_asof_ms'] > event['utc_ms'] or (t['phase_id'], t['knowledge_snapshot_id'], t['parent_knowledge_snapshot_id']) != (state.phase_id, state.snapshot_id, state.parent_snapshot_id):
                    reason = block('PHASE_BINDING_MISMATCH')
                # Enforce 900s elapsed for CURRENT phase before accepting provisional/final
                elif state.phase_start_us is None or event['us'] - state.phase_start_us < 900000000:
                    reason = block('PHASE_ANALYSIS_INCOMPLETE')
                elif state.preparation not in ('PREPARING_NEXT', 'PROVISIONAL', 'FINAL'):
                    reason = block('PREPARATION_NOT_READY')
                elif k == 'provisional':
                    if t['phase'] != ad.PENDING:
                        reason = block('NOT_PROVISIONAL_RECEIPT')
                    else:
                        changes.update(preparation='PROVISIONAL', final_receipt=None)
                elif t['phase'] not in (ad.INITIAL, ad.FINAL) or receipt['selection']['result'] not in ('BUY', 'SELL'):
                    reason = block('FINAL_NOT_DIRECTIONAL')
                elif t['phase'] == ad.INITIAL and (state.previous_contract is not None or state.exposure not in ('NONE_FIXTURE', 'INITIAL_UNKNOWN', 'EXTERNAL_OPEN')):
                    reason = block('FINAL_LINEAGE_PENDING')
                elif t['phase'] == ad.FINAL and (state.previous_contract != t['lineage']['previous_contract'] or state.reconciliation_id is None):
                    reason = block('FINAL_LINEAGE_PENDING')
                elif state.pending_materialization or state.materialization_conflicts:
                    reason = block('MATERIALIZATION_PENDING')
                elif state.economic_replay is not None and tuple(tuple(x) for x in t['weights']) != state.economic_replay.replay.weights:
                    reason = block('FINAL_WEIGHTS_NOT_CURRENT')
                else:
                    changes.update(preparation='FINAL', final_receipt=p['receipt_digest'], final_materialization_hash=None if state.economic_replay is None else state.economic_replay.replay.version_hash)
        elif k == 'reserve':
            receipt_id = p['receipt_digest']
            entry = receipts.get(receipt_id)
            if state.inventory_conflict or state.inventory_positions:
                reason = block('INVENTORY_BLOCKED')
            elif state.exposure != 'NONE_FIXTURE':
                reason = block('EXPOSURE_BLOCKED')
            elif state.pending_materialization:
                reason = block('MATERIALIZATION_PENDING')
            elif state.stopped or p['generation'] != state.generation:
                reason = block('STOP_FENCE')
            elif p['gate_fixture'] not in gates or gates[p['gate_fixture']]['receipt_digest'] != receipt_id or gates[p['gate_fixture']]['generation'] != state.generation:
                reason = block('FIXTURE_GATE_BLOCKED')
            elif state.preparation != 'FINAL' or receipt_id != state.final_receipt or entry is None:
                reason = block('FINAL_REQUIRED')
            else:
                t = entry[1]['inputs']['trusted']
                identity = (expected.account, t['scope']['decision_id'])
                if identity in state.decisions and not (state.exposure == 'NONE_FIXTURE' and state.reserved_receipt == receipt_id):
                    reason = block('DECISION_ALREADY_ADMITTED')
                elif event['us'] - t['produced_us'] > t['receipt_ttl_us']:
                    reason = block('RECEIPT_EXPIRED')
                else:
                    changes.update(exposure='RESERVED_FIXTURE', reserved_receipt=receipt_id, reserved_materialization_hash=state.final_materialization_hash, decisions=state.decisions + (identity,))
        elif k == 'attempt':
            if state.inventory_conflict or state.inventory_positions:
                reason = block('INVENTORY_BLOCKED')
            elif state.exposure != 'RESERVED_FIXTURE' or state.reserved_receipt is None:
                reason = block('NO_RESERVED_ATTEMPT')
            elif state.pending_materialization or state.materialization_conflicts:
                reason = block('MATERIALIZATION_PENDING')
            elif state.preparation != 'FINAL' or state.final_receipt != state.reserved_receipt or state.reserved_materialization_hash != (None if state.economic_replay is None else state.economic_replay.replay.version_hash):
                reason = block('RESERVATION_REQUIRES_NEW_FINAL')
            elif state.stopped or p['generation'] != state.generation:
                reason = block('STOP_FENCE')
            else:
                t = receipts[state.reserved_receipt][1]['inputs']['trusted']
                if not 0 <= event['us'] - t['produced_us'] <= t['receipt_ttl_us']:
                    state = replace(state, reason='RECEIPT_EXPIRED')
                    history.append((event['seq'], _canonical(event), state))
                    continue
                ident = attempt_identity(expected.account, t['scope']['decision_id'], state.reserved_receipt, state.generation)
                if ident in state.attempts:
                    reason = block('ATTEMPT_ALREADY_EMITTED')
                else:
                    intent = Intent('intent:'+ident, ident, state.reserved_receipt, state.generation)
                    changes.update(exposure='ATTEMPT_UNKNOWN', active_attempt=ident, attempts=state.attempts+(ident,), intents=state.intents+(intent,))
        elif k == 'accepted':
            f = accepts.get(p['fixture_id'])
            if f is None or state.exposure != 'ATTEMPT_UNKNOWN' or f['attempt_id'] != state.active_attempt or f['receipt_digest'] != state.reserved_receipt:
                reason = block('ACCEPTANCE_UNVERIFIED')
            elif f['contract'] in state.contracts:
                reason = block('CONTRACT_ALREADY_BOUND')
            elif f['direction'] != receipts[state.reserved_receipt][1]['selection']['result']:
                reason = block('ACCEPTANCE_DIRECTION_MISMATCH')
            else:
                changes.update(exposure='OPEN_FIXTURE', active_contract=f['contract'], contracts=state.contracts+(f['contract'],))
        elif k == 'stop':
            changes.update(stopped=True, generation=max(state.generation, p['generation']))
            if p['generation'] <= state.generation:
                reason = block('STOP_STALE_STICKY')
        elif k == 'rearm':
            f = rearms.get(p['fixture_id'])
            if f is None or f['generation'] != p['generation'] or p['generation'] <= state.generation:
                changes['stopped'] = True
                reason = block('REARM_NOT_NEWER')
            else:
                changes.update(stopped=False, generation=p['generation'])
        elif k in ('terminal_apply', 'correction'):
            f = economics.get(p['fixture_id'])
            contract = p['contract']
            known = contract in state.contracts
            is_active = contract == state.active_contract
            if f is None or not known or (k == 'terminal_apply' and not is_active and contract not in state.applied_contracts):
                reason = block('ECONOMIC_BINDING_UNVERIFIED')
            else:
                try:
                    result = ad.replay_set(f.bundles, expected_receipts=f.expected_receipts, expected_terminals=f.expected_terminals, outcomes=f.outcomes, initial_weights=f.initial_weights)
                    def indexed(bundles):
                        out = {}
                        for b in bundles:
                            if b.execution is None:
                                raise ad.AdapterError('nonexecuted_materialization')
                            e = ad.load_json(b.execution)
                            key = (e['account'], e['contract'])
                            if key in out:
                                raise ad.AdapterError('duplicate_materialization_bundle')
                            out[key] = b
                        return out
                    current = indexed(result.bundles)
                    key = (expected.account, contract)
                    if key not in current or any(acc != expected.account or cid not in state.contracts for acc, cid in current):
                        raise ad.AdapterError('unknown_contract_materialization')
                    if state.economic_replay is not None:
                        old = indexed(state.economic_replay.bundles)
                        if any(key not in current or current[key] != value for key, value in old.items()):
                            raise ad.AdapterError('changed_or_lost_prior_snapshot')
                    if is_active and current[key].receipt.digest != state.reserved_receipt:
                        raise ad.AdapterError('active_receipt_mismatch')
                    # All labels and terminal interpretation derive from normalized
                    # canonical outcomes AFTER legacy replay validation, never MTM.
                    normalized_by_contract = {}
                    for row in f.outcomes:
                        rkey = (row['account'], row['contract'])
                        normalized_by_contract.setdefault(rkey, []).append(sb.Event(None, row['revision_id'], row['parent_revision_id'], row['status'], row['realized_profit'], row['fixture_finality'], row['provider_event_utc_ms'], row['applied_utc_ms'], row['external_id'], row['kind'], row['fixture_correction']))
                    canonical_events = {}
                    for ckey in current:
                        ev = sb._canonical(normalized_by_contract.get(ckey, []))
                        if ev.status not in ('won', 'lost') or ev.authenticated_finality is not True or ev.realized_profit is None:
                            raise ad.AdapterError('terminal_interpretation_unverified')
                        canonical_events[ckey] = ev
                    new_events = tuple(_canonical(row) for row in f.outcomes)
                    if state.economic_events and not set(state.economic_events) <= set(new_events):
                        raise ad.AdapterError('lost_prior_revision_history')
                    old_fixture = None if not state.ledger else economics[state.ledger[-1][1]]
                    if old_fixture is not None and f.initial_weights != old_fixture.initial_weights:
                        raise ad.AdapterError('changed_canonical_initial_weights')
                    old_canonical = {}
                    if old_fixture is not None:
                        groups = {}
                        for row in old_fixture.outcomes:
                            ckey = (row['account'], row['contract'])
                            groups.setdefault(ckey, []).append(sb.Event(None, row['revision_id'], row['parent_revision_id'], row['status'], row['realized_profit'], row['fixture_finality'], row['provider_event_utc_ms'], row['applied_utc_ms'], row['external_id'], row['kind'], row['fixture_correction']))
                        old_canonical = {ckey: sb._canonical(rows) for ckey, rows in groups.items()}
                    def economic(ev):
                        return (ev.status, ev.realized_profit, ev.authenticated_finality)
                    changed = tuple(sorted(cid for (acc, cid), ev in canonical_events.items() if (acc, cid) not in old_canonical or economic(ev) != economic(old_canonical[(acc, cid)])))
                    if any(cid != contract for cid in changed):
                        raise ad.AdapterError('unrelated_contract_change')
                    if k == 'terminal_apply' and contract in state.applied_contracts and changed:
                        raise ad.AdapterError('correction_required')
                    h = result.replay.version_hash
                    if not changed:
                        reason = 'ECONOMIC_DUPLICATE'
                    else:
                        pending = tuple(sorted(set(state.pending_materialization) | {contract}))
                        times = dict(state.application_times); times[contract] = event['us']
                        changes.update(materialization_conflicts=tuple(cid for cid in state.materialization_conflicts if cid != contract), economic_replay=result, economic_events=new_events, application_us=event['us'], application_times=tuple(sorted(times.items())), pending_materialization=pending, applied_contracts=tuple(sorted(current_key[1] for current_key in current)), ledger=state.ledger+((contract, f.fixture_id, h),), reconciliation_id=None)
                        changes.update(final_receipt=None, final_materialization_hash=None, preparation='PREPARING_NEXT')
                        if is_active:
                            changes['exposure'] = 'SETTLING_FIXTURE'
                except (ad.AdapterError, ValueError, TypeError, KeyError, IndexError):
                    reason = block('ECONOMIC_CONFLICT')
                    changes.update(materialization_conflicts=tuple(sorted(set(state.materialization_conflicts) | {contract})), pending_materialization=tuple(sorted(set(state.pending_materialization) | {contract})), reconciliation_id=None)
                    changes.update(final_receipt=None, final_materialization_hash=None, preparation='PREPARING_NEXT')
                    if is_active:
                        changes['exposure'] = 'SETTLEMENT_UNKNOWN'
        elif k == 'reconcile':
            f = recon.get(p['fixture_id'])
            inventory = None if f is None else inv.get(f['inventory_id'])
            contract = None if f is None else f['contract']
            application_time = dict(state.application_times).get(contract)
            if f is None or contract in state.materialization_conflicts or contract not in state.pending_materialization or contract not in state.applied_contracts or not state.ledger or f['economic_hash'] != state.ledger[-1][2] or inventory is None or inventory['positions'] or inventory['us'] > event['us'] or application_time is None or inventory['us'] < application_time:
                reason = block('RECONCILIATION_UNVERIFIED')
            elif state.inventory_conflict or (state.inventory_us is not None and (inventory['us'] < state.inventory_us or inventory['us'] == state.inventory_us and tuple(sorted(inventory['positions'])) != state.inventory_positions)):
                reason = block('RECONCILIATION_STALE_INVENTORY')
            elif state.active_contract is not None and state.active_contract != contract:
                # No empty-account claim can clear while another known contract is open.
                reason = block('OTHER_EXPOSURE_PENDING')
            else:
                changes.update(pending_materialization=tuple(cid for cid in state.pending_materialization if cid != contract), inventory_id=inventory['fixture_id'], inventory_us=inventory['us'], inventory_positions=tuple(sorted(inventory['positions'])), reconciliation_id=f['fixture_id'])
                if state.active_contract == contract:
                    changes.update(exposure='NONE_FIXTURE', previous_contract=state.active_contract, active_contract=None, active_attempt=None, reserved_receipt=None, preparation='PREPARING_NEXT', final_receipt=None)
        elif k in ('crash', 'timeout', 'lease_expired'):
            reason = block('NO_NEGATIVE_PROOF_STILL_PENDING')
        elif k == 'expiry_or_mtm':
            reason = block('NOT_TERMINAL_PROOF')
        elif k == 'boundary':
            reason = state.reason  # Completion does not erase the current blocked reason.
        state = replace(state, reason=reason, **changes)
        history.append((event['seq'], _canonical(event), state))
    return Result(state, tuple(history), manifest, tuple(_canonical(e) for e in copied))
