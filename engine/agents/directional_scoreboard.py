"""Pure OFFLINE replay over trusted normalized fixtures, never a provider adapter.
Flags/pins are fixture assertions, not authentication or evidence verification.
No runtime, persistence, order or account API is called by this module.
"""
from dataclasses import dataclass, field, replace
from decimal import Decimal, Context, localcontext, ROUND_HALF_EVEN
import hashlib
import json
import re
from engine.agents.directional_contract import AGENT_IDS

VERSION = 'offline_scoreboard_v1_clamp_then_quantize12_half_even'
Q = Decimal('0.000000000001')
CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)
FAMILY = 'forex_rise_fall_900_demo'
STATUSES = frozenset(('open', 'expired', 'won', 'lost', 'sold', 'cancelled', 'refund', 'void', 'zero'))

class ScoreboardError(ValueError):
    pass

def _id(v):
    if type(v) is not str or re.fullmatch(r'[A-Za-z0-9_.:/-]{1,128}', v) is None:
        raise ScoreboardError('invalid_identity')

def _integer(v):
    if type(v) is not int or not 0 <= v <= 2**53:
        raise ScoreboardError('invalid_time')

def _decimal(v, *, weight=False):
    # Bounded plain decimal notation, no exponent, NaN or Infinity.
    if type(v) is not str or len(v) > 40 or re.fullmatch(r'-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,12})?', v) is None:
        raise ScoreboardError('invalid_decimal')
    d = Decimal(v)
    if weight and not Decimal('.1') <= d <= Decimal('1'):
        raise ScoreboardError('invalid_weight')
    return d

def _confidence(v):
    if type(v) not in (int, float) or not 0 <= v <= 1:
        raise ScoreboardError('invalid_confidence')
    with localcontext(CTX):
        try:
            d = Decimal(str(v))
            if not d.is_finite() or not 0 <= d <= 1 or d % Decimal('.000001') != 0:
                raise ScoreboardError('invalid_confidence')
        except ArithmeticError:
            raise ScoreboardError('invalid_confidence') from None
    return d.copy_abs() if d == 0 else d

def ema_step(weight, correct):
    """Serialized state in/out; each event clamps THEN quantizes. No DB claim."""
    w = _decimal(weight, weight=True)
    if type(correct) is not bool:
        raise ScoreboardError('invalid_label')
    with localcontext(CTX):
        target = Decimal('1') if correct else Decimal('.1')
        raw = Decimal('.97') * w + Decimal('.03') * target
        return format(max(Decimal('.1'), min(Decimal('1'), raw)).quantize(Q), 'f')

@dataclass(frozen=True)
class Participant:
    agent_id: str
    action: str | None
    confidence: int | float | None
    status: str = 'available'
    fresh: bool = True
    in_policy: bool = True

@dataclass(frozen=True)
class Binding:
    # Supplied by the trusted offline test harness independently of events.
    account: str
    contract: str
    decision: str
    signal: str
    horizon: str
    symbol: str
    executed_direction: str
    original_terminal_time: int
    participants: tuple[Participant, ...]
    weight_version: str
    evidence_pin: str
    endpoint_pin: str
    parser_version: str
    profile: str = FAMILY
    executed: bool = True

@dataclass(frozen=True)
class Event:
    binding: Binding
    revision_id: str
    parent_revision_id: str | None
    status: str
    realized_profit: str | None
    authenticated_finality: bool
    provider_event_time: int
    applied_time: int
    # Transport metadata is never the canonical economic guard.
    external_id: str = 'fixture'
    kind: str = 'fixture'
    authenticated_correction: bool = False

@dataclass(frozen=True)
class Sample:
    contract: str
    agent_id: str
    metric: str
    correct: bool | None
    reason: str
    before: str
    after: str

@dataclass(frozen=True)
class Replay:
    weights: tuple[tuple[str, str], ...]
    samples: tuple[Sample, ...]
    canonical: tuple[tuple[str, str, str], ...]
    counts: tuple[tuple[str, int], ...]
    version_hash: str
    version: str = field(default=VERSION, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)

def _binding(b):
    if type(b) is not Binding:
        raise ScoreboardError('invalid_binding')
    for v in (b.account, b.contract, b.decision, b.signal, b.horizon, b.weight_version, b.evidence_pin, b.endpoint_pin, b.parser_version):
        _id(v)
    if type(b.symbol) is not str or re.fullmatch(r'frx[A-Z]{6}', b.symbol) is None or b.symbol[3:6] == b.symbol[6:]:
        raise ScoreboardError('invalid_symbol')
    if b.profile != FAMILY or type(b.profile) is not str or b.executed_direction not in ('BUY', 'SELL') or type(b.executed_direction) is not str:
        raise ScoreboardError('invalid_profile')
    _integer(b.original_terminal_time)
    if b.original_terminal_time == 0 or type(b.executed) is not bool:
        raise ScoreboardError('invalid_execution')
    if type(b.participants) is not tuple or len(b.participants) != len(AGENT_IDS):
        raise ScoreboardError('invalid_participants')
    for name, p in zip(AGENT_IDS, b.participants):
        if type(p) is not Participant or p.agent_id != name or type(p.agent_id) is not str:
            raise ScoreboardError('invalid_participants')
        if type(p.fresh) is not bool or type(p.in_policy) is not bool or type(p.status) is not str:
            raise ScoreboardError('invalid_participant_flags')
        if p.status == 'available':
            if type(p.action) is not str or p.action not in ('BUY', 'SELL', 'WAIT'):
                raise ScoreboardError('invalid_action')
            _confidence(p.confidence)
        elif p.status in ('unavailable', 'stale'):
            if p.action is not None or p.confidence is not None:
                raise ScoreboardError('invalid_absence')
        else:
            raise ScoreboardError('invalid_status')
    if any(not p.in_policy for p in b.participants[:9]):
        raise ScoreboardError('original_policy_mismatch')
    extras = b.participants[9:]
    # A scoreboard cannot silently train extras that selection would remove.
    if any(p.status != 'available' or not p.fresh or _confidence(p.confidence) == 0 for p in extras):
        if any(p.in_policy for p in extras):
            raise ScoreboardError('extra_policy_mismatch')
    elif not all(p.in_policy for p in extras):
        raise ScoreboardError('extra_policy_mismatch')

def _event(e, expected):
    if type(e) is not Event:
        raise ScoreboardError('invalid_event')
    _binding(e.binding)
    key = (e.binding.account, e.binding.contract)
    if key not in expected or e.binding != expected[key]:
        raise ScoreboardError('binding_mismatch')
    _id(e.revision_id)
    if e.parent_revision_id is not None:
        _id(e.parent_revision_id)
    _id(e.external_id)
    _id(e.kind)
    _integer(e.provider_event_time)
    _integer(e.applied_time)
    if type(e.status) is not str or e.status not in STATUSES or type(e.authenticated_finality) is not bool:
        raise ScoreboardError('invalid_outcome')
    if type(e.authenticated_correction) is not bool:
        raise ScoreboardError('invalid_correction_proof')
    if e.parent_revision_id is not None:
        if not e.authenticated_correction or not e.authenticated_finality or e.status in ('open', 'expired'):
            raise ScoreboardError('unverified_successor')
    elif e.authenticated_correction:
        raise ScoreboardError('correction_without_parent')
    profit = None if e.realized_profit is None else _decimal(e.realized_profit)
    if e.status in ('won', 'lost'):
        if not e.authenticated_finality or profit is None:
            raise ScoreboardError('unverified_terminal')
        if profit == 0 or (e.status == 'won') != (profit > 0):
            raise ScoreboardError('contradictory_profit')
    return key

def _semantic(e):
    # Arrival/transport differences cannot manufacture a second training event.
    profit = None if e.realized_profit is None else _decimal(e.realized_profit)
    return (e.binding, e.status, profit, e.authenticated_finality, e.authenticated_correction)

def _canonical(group):
    revisions = {}
    for e in group:
        old = revisions.get(e.revision_id)
        if old is not None and (_semantic(old), old.parent_revision_id) != (_semantic(e), e.parent_revision_id):
            raise ScoreboardError('revision_conflict')
        revisions[e.revision_id] = e
    roots = [e for e in revisions.values() if e.parent_revision_id is None]
    if not roots:
        raise ScoreboardError('unknown_parent_or_cycle')
    if any(_semantic(e) != _semantic(roots[0]) for e in roots):
        raise ScoreboardError('original_conflict')
    if len(roots) > 1:
        # Equivalent duplicate originals may collapse, but ambiguous branch aliases cannot.
        if any(e.parent_revision_id is not None for e in revisions.values()):
            raise ScoreboardError('ambiguous_root_alias')
        return min(roots, key=lambda e: e.revision_id)
    current = roots[0]
    visited = {current.revision_id}
    while True:
        children = [e for e in revisions.values() if e.parent_revision_id == current.revision_id]
        if len(children) > 1:
            raise ScoreboardError('conflicting_branch')
        if not children:
            break
        current = children[0]
        if current.revision_id in visited:
            raise ScoreboardError('revision_cycle')
        visited.add(current.revision_id)
    if len(visited) != len(revisions):
        raise ScoreboardError('unknown_parent_or_cycle')
    return current

def replay(events, *, expected_bindings, initial_weights):
    """Recompute from complete history, never apply a checkpoint and history twice.

    All expected bindings/weights are trusted test-harness input. Authentication
    flags cannot establish provider authenticity; this function stays offline.
    Full history and snapshots must be retained by a future durable caller.
    """
    if type(events) is not tuple or len(events) > 10000 or type(expected_bindings) is not tuple or len(expected_bindings) > 10000:
        raise ScoreboardError('input_bounds')
    if type(initial_weights) is not tuple or len(initial_weights) != len(AGENT_IDS):
        raise ScoreboardError('invalid_weights')
    weights = {}
    for name, item in zip(AGENT_IDS, initial_weights):
        if type(item) is not tuple or len(item) != 2 or item[0] != name:
            raise ScoreboardError('invalid_weights')
        d = _decimal(item[1], weight=True)
        with localcontext(CTX):
            weights[name] = format(d.quantize(Q), 'f')
    expected = {}
    for b in expected_bindings:
        _binding(b)
        key = (b.account, b.contract)
        if key in expected:
            raise ScoreboardError('duplicate_binding')
        expected[key] = b
    if len({b.account for b in expected_bindings}) > 1:
        raise ScoreboardError('cross_account_replay')
    groups = {}
    for e in events:
        key = _event(e, expected)
        groups.setdefault(key, []).append(replace(e, binding=expected[key]))
    outcomes = [_canonical(g) for g in groups.values()]
    outcomes.sort(key=lambda e: (e.binding.original_terminal_time, e.binding.contract))
    samples = []
    counts = {'contracts': len(outcomes), 'directional_scored': 0, 'directional_correct': 0, 'wait_scored': 0, 'wait_correct': 0, 'unscored': 0, 'configured_universe': len(outcomes) * len(AGENT_IDS), 'configured_effective': 0, 'fallback_contracts': 0, 'available': 0, 'eligible': 0, 'executed': 0}
    for e in outcomes:
        b = e.binding
        counts['executed'] += int(b.executed)
        counts['configured_effective'] += sum(p.in_policy for p in b.participants)
        if not b.participants[9].in_policy:
            counts['fallback_contracts'] += 1
            for p in b.participants[9:]:
                cause = p.status if p.status != 'available' else 'stale' if not p.fresh else 'confidence_zero' if _confidence(p.confidence) == 0 else None
                if cause is not None:
                    key = 'fallback:' + cause
                    counts[key] = counts.get(key, 0) + 1
        for p in b.participants:
            counts['available'] += int(p.status == 'available')
            reason = ''
            if not b.executed: reason = 'no_executed_contract'
            elif e.status not in ('won', 'lost'): reason = 'non_scorable_outcome'
            elif not p.in_policy: reason = 'removed_from_policy'
            elif p.status != 'available': reason = p.status
            elif not p.fresh: reason = 'stale'
            elif _confidence(p.confidence) == 0: reason = 'confidence_zero'
            eligible = p.in_policy and p.status == 'available' and p.fresh and _confidence(p.confidence) > 0
            counts['eligible'] += int(eligible)
            before = weights[p.agent_id]
            metric, correct = 'unscored', None
            if not reason:
                if p.action == 'WAIT':
                    metric, correct = 'wait_avoidance', e.status == 'lost'
                elif p.action == b.executed_direction:
                    metric, correct = 'directional_accuracy', e.status == 'won'
                else:
                    reason = 'unverified_counterfactual'
            if correct is not None:
                weights[p.agent_id] = ema_step(before, correct)
                prefix = 'wait' if metric == 'wait_avoidance' else 'directional'
                counts[prefix + '_scored'] += 1
                counts[prefix + '_correct'] += int(correct)
            else:
                counts['unscored'] += 1
                counts['unscored:' + reason] = counts.get('unscored:' + reason, 0) + 1
            samples.append(Sample(b.contract, p.agent_id, metric, correct, reason, before, weights[p.agent_id]))
    canonical = tuple((e.binding.account, e.binding.contract, e.status) for e in outcomes)
    with localcontext(CTX):
        canonical_initial = tuple((name, format(_decimal(value, weight=True).quantize(Q), 'f')) for name, value in initial_weights)
    state = (VERSION, canonical_initial, tuple((e.binding, e.status, format(_decimal(e.realized_profit).normalize(context=CTX), 'f') if e.realized_profit is not None else None) for e in outcomes), tuple(samples), tuple(weights.items()))
    # This is a state checksum, NOT a proof/evidence digest.
    # Canonical chain traversal is quadratic in revisions, bounded by input limit.
    # repr is deterministic here: only validated fixed dataclasses and ordered tuples.
    digest = hashlib.sha256(repr(state).encode('utf-8')).hexdigest()
    return Replay(tuple(weights.items()), tuple(samples), canonical, tuple(sorted(counts.items())), digest)
