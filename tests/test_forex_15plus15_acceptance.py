"""FOREX 15+15 acceptance: integrated offline trace with directional contract,
selection, adapter receipt, pipeline_trace reducer, fixture_archive append/recover.

Base: b657723a898fb0c1dde9bd186a6d3d010304fd1b.
No production changes/wrappers/CLI, no network/accounts/runtime/UI/model/provider.
No pip/install/requirements edits. Uses shared python from ../OmniDayT/.venv/bin/python.
Independent explicit fixtures and literal expected values. No test helper imports.
No sender imports even for spying: inspect import graph/no-I/O instead.
All flags False. sourceTTL False. Synthetic fixtures never provider proof.
Archive RO SQL inspection allowed test-only; recover is NOT rehydration.
Hand-checked EMA literals 12 places independent of source function.
Binding conflict request must otherwise be valid trace.
If source gap/defect, preserve canary and report without editing production.
"""
from copy import deepcopy
from dataclasses import replace, FrozenInstanceError
from decimal import Decimal, Context, localcontext, ROUND_HALF_EVEN
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path

import pytest

from engine.agents import (
    directional_contract as dc,
    directional_selection as ds,
    directional_adapter as da,
    directional_scoreboard as sb,
    pipeline_trace as pt,
    fixture_archive as fa,
)

# ---- Constants ----
ACCOUNT = 'demo1'
EPOCH = 'fixtureboot1'
START = 1000000
READY = 901000000
END = 910000000
SECOND_PAIR = 'frxUSDJPY'

AGENT_IDS = dc.AGENT_IDS
ORIGINAL_9 = AGENT_IDS[:9]
EXTRA_2 = AGENT_IDS[9:]

# Canonical 12-place weight strings (independent literal, NOT from source function)
W_INITIAL = tuple((n, '1.000000000000') for n in AGENT_IDS)

# EMA step hand-checked to 12 places (independent computation)
# ema_step('1.000000000000', False) -> 0.973000000000
# ema_step('0.973000000000', False) -> 0.946810000000
# ema_step('0.946810000000', True)  -> 0.948405700000
EMA_AFTER_1_LOSS = '0.973000000000'
EMA_AFTER_2_LOSS = '0.946810000000'
EMA_AFTER_2_LOSS_1_WIN = '0.948405700000'

# Scope dictionary (frozen in fixtures via deepcopy)
SCOPE = dict(
    broker='deriv',
    asset_class='forex',
    product='options',
    contract_family='rise_fall',
    environment='demo',
    symbol='frxEURUSD',
    duration_s=900,
    decision_id='d1',
    signal_id='s1',
    horizon_id='h1',
    evidence_asof_ms=1000,
    weight_version='w1',
    config_version='c1',
    memory_version='m1',
)

ELIGIBLE_SYMBOLS = frozenset(('frxEURUSD', SECOND_PAIR))

# Trusted input template for directional_adapter.freeze
def trusted_input(*, phase=da.INITIAL, phase_id='phase1', parent_phase_id=None,
                  knowledge_snapshot_id='snap1', parent_knowledge_snapshot_id=None,
                  provisional_digest=None, previous_contract=None, settlement_pin=None,
                  initial_empty_pin='empty_account_fixture',
                  weights=None, clock_epoch=EPOCH, received_us=None, checked_us=None,
                  produced_us=None, validated_utc_ms=1000):
    if weights is None:
        weights = [list(x) for x in W_INITIAL]
    if received_us is None:
        received_us = {n: READY for n in AGENT_IDS}
    if checked_us is None:
        checked_us = READY
    if produced_us is None:
        produced_us = READY
    return dict(
        scope=deepcopy(SCOPE),
        eligible_symbols=['frxEURUSD'],
        weights=weights,
        clock_epoch=clock_epoch,
        received_us=received_us,
        checked_us=checked_us,
        produced_us=produced_us,
        validated_utc_ms=validated_utc_ms,
        receipt_ttl_us=30000000,
        phase=phase,
        phase_id=phase_id,
        parent_phase_id=parent_phase_id,
        knowledge_snapshot_id=knowledge_snapshot_id,
        parent_knowledge_snapshot_id=parent_knowledge_snapshot_id,
        lineage=dict(
            provisional_digest=provisional_digest,
            previous_contract=previous_contract,
            settlement_pin=settlement_pin,
            initial_empty_pin=initial_empty_pin,
        ),
        expected=dict(account=ACCOUNT, environment='demo', profile=sb.FAMILY, currency='USD'),
        source_fixture=True,
        dependencies=[dict(
            id='candles', version='v1', cutoff_utc_ms=1000, pin='fixture_pin',
            publication_utc_ms=None, revision=None, source_ttl_verified=False,
        )],
    )


def records_all_buy(confidence=1.0, action='BUY'):
    return {n: dict(scope=deepcopy(SCOPE), status='available', action=action,
                    confidence=confidence, reason_code=action.lower()) for n in AGENT_IDS}


def receipt(*, phase=da.INITIAL, **kw):
    """Freeze a canonical receipt with all 11 agents BUY at confidence 1.0."""
    t = trusted_input(phase=phase, **kw)
    r = da.freeze(records_all_buy(), trusted=t)
    return r


def execution_dict(r, *, contract='contract1', direction='BUY',
                   buy_price='1', total_payout='1.8',
                   executed_us=READY+4, executed_utc_ms=1001,
                   execution_pin='execution_fixture'):
    return dict(
        version=da.VERSION,
        account=ACCOUNT,
        environment='demo',
        profile=sb.FAMILY,
        currency='USD',
        contract=contract,
        direction=direction,
        symbol='frxEURUSD',
        duration_s=900,
        receipt_digest=r.digest,
        confirmation='CONFIRMED_FIXTURE',
        buy_price=buy_price,
        total_payout=total_payout,
        clock_epoch=EPOCH,
        executed_us=executed_us,
        executed_utc_ms=executed_utc_ms,
        execution_pin=execution_pin,
        **da.FLAGS,
    )


def terminal_dict(*, contract='contract1', original_terminal_utc_ms=901001,
                  ordering_pin='terminal_fixture', evidence_pin='e1',
                  endpoint_pin='ep1', parser_version='parser1'):
    return dict(
        version=da.VERSION,
        account=ACCOUNT,
        contract=contract,
        original_terminal_utc_ms=original_terminal_utc_ms,
        clock_epoch='unix_utc_ms_v1',
        ordering_pin=ordering_pin,
        evidence_pin=evidence_pin,
        endpoint_pin=endpoint_pin,
        parser_version=parser_version,
        fixture_finality=True,
        **da.FLAGS,
    )


def outcome_dict(*, contract='contract1', revision_id='v1',
                 parent_revision_id=None, status='won', realized_profit='0.8',
                 fixture_finality=True, provider_event_utc_ms=901001,
                 applied_utc_ms=901002, external_id='transport', kind='fixture',
                 fixture_correction=False):
    return dict(
        account=ACCOUNT,
        contract=contract,
        revision_id=revision_id,
        parent_revision_id=parent_revision_id,
        status=status,
        realized_profit=realized_profit,
        fixture_finality=fixture_finality,
        provider_event_utc_ms=provider_event_utc_ms,
        applied_utc_ms=applied_utc_ms,
        external_id=external_id,
        kind=kind,
        fixture_correction=fixture_correction,
    )


def economic_fixture(fixture_id, bundles, receipts, terminals, outcomes, initial_weights=W_INITIAL):
    return pt.EconomicFixture(fixture_id, bundles, receipts, terminals, outcomes, initial_weights)


def inventory_dict(fixture_id='inv1', positions=None, us=START):
    return dict(fixture_id=fixture_id, account=ACCOUNT,
                positions=[] if positions is None else positions,
                us=us, clock_epoch=EPOCH)


def expected_context(r=None, *, gates=None, inventories=None, rearms=None,
                     acceptances=None, reconciliations=None, receipts=None, economics=None):
    r = r or receipt()
    attempt_id = pt.attempt_identity(ACCOUNT, 'd1', r.digest, 1)
    return pt.Expected(
        account=ACCOUNT,
        inventories=inventories if inventories is not None else (inventory_dict(),),
        rearms=rearms if rearms is not None else (
            dict(fixture_id='arm1', account=ACCOUNT, generation=1),
            dict(fixture_id='arm2', account=ACCOUNT, generation=2),
        ),
        gates=gates if gates is not None else (
            dict(fixture_id='gate1', account=ACCOUNT, receipt_digest=r.digest, generation=1),
        ),
        acceptances=acceptances if acceptances is not None else (
            dict(fixture_id='accepted1', account=ACCOUNT, contract='contract1',
                 receipt_digest=r.digest, direction='BUY', attempt_id=attempt_id),
        ),
        reconciliations=reconciliations if reconciliations is not None else (),
        receipts=receipts if receipts is not None else (r,),
        economics=economics if economics is not None else (),
    )


def event_dict(kind, us=None, **payload):
    return dict(
        seq=0,
        us=READY+10 if us is None else us,
        utc_ms=3000,
        clock_epoch=EPOCH,
        kind=kind,
        payload=payload,
    )


def base_events(r=None):
    r = r or receipt()
    return [
        event_dict('inventory', START, fixture_id='inv1'),
        event_dict('rearm', START, fixture_id='arm1', generation=1),
        event_dict('analysis_start', START, phase_id='phase1', snapshot_id='snap1', parent_snapshot_id=None),
        event_dict('analysis_complete', READY),
        event_dict('final', READY+1, receipt_digest=r.digest),
    ]


def seal_and_run(events, expected, trace_id='trace1', start_us=START, cutoff_us=END, clock_epoch=EPOCH):
    events = deepcopy(events)
    events.append(event_dict('boundary', cutoff_us, trace_id=trace_id))
    for i, e in enumerate(events):
        e['seq'] = i
    events = tuple(events)
    manifest = pt.seal(events, trace_id=trace_id, account=ACCOUNT,
                       start_us=start_us, cutoff_us=cutoff_us, clock_epoch=clock_epoch)
    return pt.run_trace(events, manifest=manifest, expected=expected)



def test_initial_analysis_cutoff_exact_900s():
    """One microsecond early -> WARMUP_INCOMPLETE; inclusive 900s -> PREPARING_NEXT."""
    r = receipt()
    # 899999999 us -> WARMUP_INCOMPLETE
    es = base_events(r)[:3] + [event_dict('analysis_complete', START + 899999999)]
    x = seal_and_run(es, expected_context(r))
    s = x.history[-2][2]
    assert s.preparation == 'INITIAL_ANALYSIS'
    assert s.reason == 'WARMUP_INCOMPLETE'

    # 900000000 us -> PREPARING_NEXT
    es = base_events(r)[:3] + [event_dict('analysis_complete', START + 900000000)]
    x = seal_and_run(es, expected_context(r))
    s = x.history[-2][2]
    assert s.preparation == 'PREPARING_NEXT'
    assert s.reason == 'OBSERVED'


def test_before_attempt_all_flags_false():
    """Before attempt: no executable binding; all flags False."""
    r = receipt()
    es = base_events(r)
    x = seal_and_run(es, expected_context(r))
    # Check final state before boundary
    s = x.history[-2][2]
    assert s.exposure == 'NONE_FIXTURE'
    assert s.preparation == 'FINAL'
    assert s.final_receipt == r.digest
    assert s.final_materialization_hash is None
    assert s.intents == ()
    assert s.decisions == ()
    # All flags False on all objects
    assert s.execution_allowed is False
    assert s.purchase_gate is False
    assert s.calibrated is False
    for _, _, state in x.history:
        assert state.execution_allowed is False
        assert state.purchase_gate is False
        assert state.calibrated is False
    assert x.state.execution_allowed is False
    assert x.state.purchase_gate is False
    assert x.state.calibrated is False


def test_reserve_attempt_accepted_open_fixture():
    """Reserve -> Attempt -> Accepted -> OPEN_FIXTURE."""
    r = receipt()
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
    ]
    x = seal_and_run(es, expected_context(r))
    s = x.history[-2][2]
    assert s.exposure == 'OPEN_FIXTURE'
    assert s.active_contract == 'contract1'
    assert s.contracts == ('contract1',)
    assert len(s.intents) == 1
    assert len(s.attempts) == 1
    assert s.decisions == ((ACCOUNT, 'd1'),)
    # Flags remain False
    assert s.execution_allowed is False
    assert s.purchase_gate is False
    assert s.calibrated is False


def test_timeout_crash_lease_expiry_expiry_mtm_do_not_clear_exposure():
    """Timeout/crash/lease_expired/expiry_or_mtm do not clear exposure or finalize settlement."""
    r = receipt()
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
    ]
    for kind in ('timeout', 'crash', 'lease_expired', 'expiry_or_mtm'):
        x = seal_and_run(es + [event_dict(kind, READY+5)], expected_context(r))
        s = x.history[-2][2]
        assert s.exposure == 'OPEN_FIXTURE'
        assert s.reason == ('NO_NEGATIVE_PROOF_STILL_PENDING' if kind != 'expiry_or_mtm' else 'NOT_TERMINAL_PROOF')


def test_terminal_apply_settling_reconcile_none():
    """Terminal application alone leaves SETTLING; no reconciliation -> no next admission."""
    r = receipt()
    f = economic_fixture('eco1',
                         (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                         (r,), (terminal_dict(),), (outcome_dict(),))
    c = expected_context(r, economics=(f,),
                        inventories=(inventory_dict(), inventory_dict('after', us=READY+6)),
                        reconciliations=())
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
        event_dict('terminal_apply', READY+5, fixture_id='eco1', contract='contract1'),
    ]
    x = seal_and_run(es, c)
    s = x.history[-2][2]
    assert s.exposure == 'SETTLING_FIXTURE'
    assert s.reason == 'OBSERVED'
    assert s.reconciliation_id is None
    assert len(s.ledger) == 1
    assert s.ledger[0][0] == 'contract1'
    assert s.ledger[0][1] == 'eco1'


def test_no_balance_delta_inference():
    """No balance delta inference; reconciliation requires explicit fixture."""
    r = receipt()
    f = economic_fixture('eco1',
                         (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                         (r,), (terminal_dict(),), (outcome_dict(),))
    rep = da.replay_set(f.bundles, expected_receipts=f.expected_receipts,
                        expected_terminals=f.expected_terminals, outcomes=f.outcomes,
                        initial_weights=f.initial_weights)
    # Try reconciliation with wrong economic_hash (simulating balance delta inference)
    c = expected_context(r, economics=(f,),
                        inventories=(inventory_dict(), inventory_dict('after', us=READY+6)),
                        reconciliations=(dict(fixture_id='recon', account=ACCOUNT, contract='contract1',
                                              economic_hash='wrong_hash', inventory_id='after'),))
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
        event_dict('terminal_apply', READY+5, fixture_id='eco1', contract='contract1'),
        event_dict('reconcile', READY+6, fixture_id='recon'),
    ]
    x = seal_and_run(es, c)
    s = x.history[-2][2]
    assert s.reason == 'RECONCILIATION_UNVERIFIED'
    assert s.exposure == 'SETTLING_FIXTURE'


def test_correction_replaces_outcome_replays_ema_from_original_weights():
    """Correction replaces outcome, replays EMA from original weights, no double counting."""
    r = receipt()
    f = economic_fixture('eco1',
                         (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                         (r,), (terminal_dict(),), (outcome_dict(status='won', realized_profit='0.8'),))
    # Correction: loss
    loss = outcome_dict(revision_id='v2', parent_revision_id='v1', status='lost',
                        realized_profit='-1', fixture_correction=True)
    corrected = economic_fixture('eco2',
                                 (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                                 (r,), (terminal_dict(),),
                                 (outcome_dict(status='won', realized_profit='0.8'), loss))
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
        event_dict('terminal_apply', READY+5, fixture_id='eco1', contract='contract1'),
        event_dict('correction', READY+6, fixture_id='eco2', contract='contract1'),
    ]
    c = expected_context(r, economics=(f, corrected))
    x = seal_and_run(es, c)
    s = x.history[-2][2]
    assert s.exposure == 'SETTLING_FIXTURE'
    assert len(s.ledger) == 2
    # Check EMA replay: original weight 1.0 -> loss -> 0.973000000000
    # Note: canonical EMA replays from original initial weights over original terminal order
    assert s.economic_replay is not None
    assert s.economic_replay.bundles == f.bundles  # bundles unchanged
    assert s.economic_replay.replay.canonical == ((ACCOUNT, 'contract1', 'lost'),)
    # Verify exact weight string (hand-checked)
    assert s.economic_replay.replay.weights[0][1] == EMA_AFTER_1_LOSS
    assert len(s.economic_replay.replay.samples) == 11


def test_transport_duplicate_not_another_outcome():
    """Transport duplicate varying event IDs/kind/time is not another canonical outcome."""
    r = receipt()
    f = economic_fixture('eco1',
                         (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                         (r,), (terminal_dict(),), (outcome_dict(),))
    # Duplicate with different transport IDs
    dup = outcome_dict(revision_id='v2', external_id='transport2', kind='fixture2',
                       provider_event_utc_ms=901003, applied_utc_ms=901004)
    corrected = economic_fixture('eco2',
                                 (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                                 (r,), (terminal_dict(),), (outcome_dict(), dup))
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
        event_dict('terminal_apply', READY+5, fixture_id='eco1', contract='contract1'),
        event_dict('correction', READY+6, fixture_id='eco2', contract='contract1'),
    ]
    c = expected_context(r, economics=(f, corrected))
    x = seal_and_run(es, c)
    s = x.history[-2][2]
    # Should be ECONOMIC_DUPLICATE
    assert s.reason == 'ECONOMIC_DUPLICATE'
    assert s.pending_materialization == ('contract1',)


def test_correction_pending_conflicted_blocks_materialization_and_admission():
    """Correction pending/conflicted blocks materialization and next admission; old hash cannot clear."""
    r = receipt()
    f = economic_fixture('eco1',
                         (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                         (r,), (terminal_dict(),), (outcome_dict(status='won', realized_profit='0.8'),))
    # Unverified correction (fixture_correction=False)
    bad = outcome_dict(revision_id='v2', parent_revision_id='v1', status='lost',
                       realized_profit='-1', fixture_correction=False)
    bad_fixture = economic_fixture('bad', (da.bundle(r, execution=execution_dict(r), terminal=terminal_dict()),),
                                   (r,), (terminal_dict(),), (outcome_dict(status='won', realized_profit='0.8'), bad))
    # Try to clear with old reconcile hash
    rep = da.replay_set(f.bundles, expected_receipts=f.expected_receipts,
                        expected_terminals=f.expected_terminals, outcomes=f.outcomes,
                        initial_weights=f.initial_weights)
    c = expected_context(r, economics=(f, bad_fixture),
                        inventories=(inventory_dict(), inventory_dict('lateempty', us=READY+80)),
                        reconciliations=(dict(fixture_id='fakeclear', account=ACCOUNT, contract='contract1',
                                              economic_hash=rep.replay.version_hash, inventory_id='lateempty'),))
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+3, generation=1),
        event_dict('accepted', READY+4, fixture_id='accepted1'),
        event_dict('terminal_apply', READY+5, fixture_id='eco1', contract='contract1'),
        event_dict('correction', READY+6, fixture_id='bad', contract='contract1'),
        event_dict('reconcile', READY+80, fixture_id='fakeclear'),
    ]
    x = seal_and_run(es, c)
    s = x.history[-2][2]
    assert s.reason == 'RECONCILIATION_UNVERIFIED'
    assert s.pending_materialization == ('contract1',)
    assert s.materialization_conflicts == ('contract1',)
    assert s.ledger == (('contract1', 'eco1', rep.replay.version_hash),)


def test_stale_reservation_fail_closed():
    """Stale reservation (receipt expired) is fail-closed; no automatic cancel/rearm."""
    r = receipt()
    # Reserve at READY+2, attempt after receipt TTL (30s = 30000000us)
    es = base_events(r) + [
        event_dict('reserve', READY+2, receipt_digest=r.digest, generation=1, gate_fixture='gate1'),
        event_dict('attempt', READY+30000001, generation=1),
    ]
    c = expected_context(r)
    # Extend boundary
    events = deepcopy(es)
    events.append(event_dict('boundary', READY+40000000, trace_id='late'))
    for i, e in enumerate(events):
        e['seq'] = i
    events = tuple(events)
    manifest = pt.seal(events, trace_id='late', account=ACCOUNT, start_us=START, cutoff_us=READY+40000000, clock_epoch=EPOCH)
    x = pt.run_trace(events, manifest=manifest, expected=c)
    s = x.history[-2][2]
    assert s.exposure == 'RESERVED_FIXTURE'
    assert s.intents == ()
    assert s.reason == 'RECEIPT_EXPIRED'


def test_confidence_zero_original_excluded_from_quorum():
    """Confidence 0 original agent excluded from quorum; fewer than 6 => WAIT (NO_TRADE_QUORUM)."""
    records = records_all_buy()
    for i in range(5):  # Only 5 positive confidence in original 9
        records[ORIGINAL_9[i]]['confidence'] = 0.0
        records[ORIGINAL_9[i]]['reason_code'] = 'buy'
    t = trusted_input()
    r = da.freeze(records, trusted=t)
    p = da.revalidate(r)
    assert p['selection']['result'] == 'NO_TRADE_QUORUM'
    assert p['selection']['quorum_count'] == 4


def test_alpha_03_error_target_10_current_clamp_quantization():
    """Alpha .03, error target .1, current clamp quantization exercised through real modules."""
    # This is tested via scoreboard EMA step
    # ema_step clamps to [0.1, 1.0] then quantizes to 12 places half-even
    assert sb.ema_step('0.100000000000', False) == '0.100000000000'  # floor clamp
    assert sb.ema_step('1.000000000000', True) == '1.000000000000'    # ceiling clamp
    # Half-even boundaries
    assert sb.ema_step('0.100000000050', False) == '0.100000000048'
    assert sb.ema_step('0.100000000150', False) == '0.100000000146'


def test_extra_confidence_zero_removes_both_extras_to_policy_9():
    """Extra confidence 0 removes BOTH extras to policy 9."""
    records = records_all_buy()
    records[EXTRA_2[0]]['confidence'] = 0.0
    t = trusted_input()
    r = da.freeze(records, trusted=t)
    p = da.revalidate(r)
    assert p['selection']['removed_extras'] == list(EXTRA_2)
    assert len(p['selection']['effective_policy']) == 9


def test_no_silent_discard_of_sources():
    """No other source or memory silently discarded."""
    # All 11 agents present in receipt agents list
    records = records_all_buy()
    t = trusted_input()
    r = da.freeze(records, trusted=t)
    p = da.revalidate(r)
    assert len(p['agents']) == 11
    agent_ids = [a['id'] for a in p['agents']]
    assert agent_ids == list(AGENT_IDS)



# New helpers are explicit source-schema construction, never other-test imports.
def opened_events(r):
    return base_events(r)+[event_dict('reserve',READY+2,receipt_digest=r.digest,generation=1,gate_fixture='gate1'),event_dict('attempt',READY+3,generation=1),event_dict('accepted',READY+4,fixture_id='accepted1')]

def phase2_receipt(*,when,phase=da.PENDING,weights=W_INITIAL,symbol='frxEURUSD',provisional_digest=None):
    t=trusted_input(phase=phase,phase_id='phase2',parent_phase_id='phase1',knowledge_snapshot_id='snap2',parent_knowledge_snapshot_id='snap1',previous_contract='contract1',initial_empty_pin=None,settlement_pin='settled_fixture' if phase==da.FINAL else None,provisional_digest=provisional_digest,received_us={n:when for n in AGENT_IDS},checked_us=when,produced_us=when,weights=[list(x) for x in weights])
    t['scope'].update(decision_id='d2',signal_id='s2',horizon_id='h2',symbol=symbol)
    t['eligible_symbols']=['frxEURUSD',SECOND_PAIR]
    records=records_all_buy()
    for row in records.values():row['scope']=deepcopy(t['scope'])
    return da.freeze(records,trusted=t)

def phase2_start(when=READY+5):
    return event_dict('analysis_start',when,phase_id='phase2',snapshot_id='snap2',parent_snapshot_id='snap1')

def test_phase2_waited_900s_provisional_is_fixture_schedule_not_guard():
    r=receipt();at=READY+5+900000000;p=phase2_receipt(when=at)
    es=opened_events(r)+[phase2_start(),event_dict('provisional',at,receipt_digest=p.digest)]
    x=seal_and_run(es,expected_context(r,receipts=(r,p)),cutoff_us=at+1)
    assert x.history[-2][2].preparation=='PROVISIONAL'
    assert x.history[-2][2].exposure=='OPEN_FIXTURE'
    assert len(x.state.intents)==1

# Old-source proof is preserved outside the candidate; same valid scenario now blocks.
def test_old_source_valid_canary_now_regresses_to_early_block():
    r = receipt()
    at = READY + 6
    p = phase2_receipt(when=at)
    x = seal_and_run(opened_events(r) + [phase2_start(), event_dict('provisional', at, receipt_digest=p.digest)], expected_context(r, receipts=(r, p)))
    # Same fixture ran successfully on old source, but violated the required guard.
    assert x.history[-2][2].preparation == 'PREPARING_NEXT'
    assert x.history[-2][2].reason == 'PHASE_ANALYSIS_INCOMPLETE'
    assert x.history[-2][2].exposure == 'OPEN_FIXTURE'


def test_next_phase_does_not_become_provisional_before_900s():
    r=receipt();at=READY+6;p=phase2_receipt(when=at)
    x=seal_and_run(opened_events(r)+[phase2_start(),event_dict('provisional',at,receipt_digest=p.digest)],expected_context(r,receipts=(r,p)))
    # Literal required guard expectation, now directly passing without xfail.
    assert x.history[-2][2].preparation=='PREPARING_NEXT'
    assert x.history[-2][2].reason=='PHASE_ANALYSIS_INCOMPLETE'

@pytest.mark.parametrize('symbol',['frxEURUSD',SECOND_PAIR])
def test_open_account_blocks_second_symbol_and_decision(symbol):
    r=receipt();at=READY+5+900000000;p=phase2_receipt(when=at,symbol=symbol)
    x=seal_and_run(opened_events(r)+[phase2_start(),event_dict('provisional',at,receipt_digest=p.digest),event_dict('reserve',at+1,receipt_digest=p.digest,generation=1,gate_fixture='gate1')],expected_context(r,receipts=(r,p)),cutoff_us=at+2)
    s=x.history[-2][2]
    assert (s.exposure,s.preparation,s.reason,len(s.intents))==('OPEN_FIXTURE','PROVISIONAL','EXPOSURE_BLOCKED',1)

def test_empty_inventory_cannot_clear_attempt_unknown():
    r=receipt();es=opened_events(r)[:-1]+[event_dict('inventory',READY+4,fixture_id='empty')]
    c=expected_context(r,inventories=(inventory_dict(),inventory_dict('empty',us=READY+4)))
    x=seal_and_run(es,c);s=x.history[-2][2]
    assert (s.exposure,s.reason,len(s.intents))==('ATTEMPT_UNKNOWN','INVENTORY_CANNOT_RELEASE_EXPOSURE',1)

@pytest.mark.parametrize('sell_conf,expected,margin',[('.7','BUY','.45'),('.700001','NO_TRADE_MARGIN','.4499985'),('1','NO_TRADE_TIE','0')])
def test_margin_exact_inclusive_10percent_and_tie(sell_conf,expected,margin):
    records=records_all_buy()
    for i,n in enumerate(AGENT_IDS):
        if i<6:records[n].update(action='BUY' if i<3 else 'SELL',confidence=1.0 if i<3 else float(sell_conf),reason_code='buy' if i<3 else 'sell')
        else:records[n]=dict(scope=deepcopy(SCOPE),status='unavailable',action=None,confidence=None,reason_code='timeout')
    p=da.revalidate(da.freeze(records,trusted=trusted_input(weights=[[n,'0.500000000000'] for n in AGENT_IDS])))
    assert p['selection']['result']==expected
    assert Decimal(p['selection']['margin'])==Decimal(margin)
    assert Decimal(p['selection']['threshold'])==Decimal('.45')
    assert p['selection']['quorum_count']==6

@pytest.mark.parametrize('mode,size',[('eleven',11),('nine',9),('zero',9)])
def test_effective_policy_no_universe_quorum_confusion(mode,size):
    records=records_all_buy()
    if mode=='nine':
        for n in EXTRA_2:records[n]=dict(scope=deepcopy(SCOPE),status='unavailable',action=None,confidence=None,reason_code='timeout')
    if mode=='zero':records[EXTRA_2[0]]['confidence']=0.0
    p=da.revalidate(da.freeze(records,trusted=trusted_input()))
    assert p['selection']['result']=='BUY'
    assert p['selection']['quorum_count']==9  # ALWAYS original9 only, never11
    assert len(p['selection']['effective_policy'])==size
    assert p['selection']['removed_extras']==([] if size==11 else list(EXTRA_2))
    if mode=='zero':assert [EXTRA_2[0],ds.EXTRA_ZERO_CONFIDENCE] in p['selection']['fallback_reasons']
    assert p['source_gate']=='FIXTURE_ONLY_NO_SOURCE_TTL_PROOF'
    assert p['execution_allowed'] is False and p['purchase_gate'] is False and p['calibrated'] is False

def test_hand_checked_ema_three_steps():
    # Independently: .97*1+.03*.1=.973;
    # .97*.973+.003=.94681; .97*.94681+.03=.9484057.
    a=sb.ema_step('1.000000000000',False);assert a=='0.973000000000'
    b=sb.ema_step(a,False);assert b=='0.946810000000'
    assert sb.ema_step(b,True)=='0.948405700000'

@pytest.mark.parametrize('status,profit,expected',[('lost','-1','1.000000000000'),('won','0.8','0.973000000000')])
def test_wait_credit_requires_executed_outcome(status,profit,expected):
    b=sb.Binding(ACCOUNT,'c1','d1','s1','h1','frxEURUSD','BUY',10,
        tuple(sb.Participant(n,'WAIT',1.0,'available',True,True) for n in AGENT_IDS),'w1','e1','ep1','parser1')
    empty=sb.replay((),expected_bindings=(b,),initial_weights=W_INITIAL)
    assert empty.weights==W_INITIAL and empty.samples==() and empty.canonical==()
    rep=sb.replay((sb.Event(b,'v1',None,status,profit,True,11,12),),expected_bindings=(b,),initial_weights=W_INITIAL)
    assert all(s.correct is (status=='lost') for s in rep.samples if s.metric=='wait_avoidance')
    assert dict(rep.counts)['directional_scored']==0
    assert rep.weights==tuple((n,expected) for n in AGENT_IDS)

UUID='9edb146b-cc12-443d-898a-937a048771af'
def archive_inputs(result):
    # Result.events is serialized provenance; append expects original dicts.
    return tuple(da.load_json(e) for e in result.events)

def archive_put(path,result,context,commit='c1',head=(0,'')):
    return fa.append(str(path),ledger_uuid=UUID,account=ACCOUNT,commit_id=commit,
        previous_sequence=head[0],previous_hash=head[1],events=archive_inputs(result),manifest=result.manifest,expected=context)

def ro(path):
    return sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)

def economic_chain(r):
    bundle=da.bundle(r,execution=execution_dict(r),terminal=terminal_dict())
    won=outcome_dict();loss=outcome_dict(revision_id='v2',parent_revision_id='v1',status='lost',realized_profit='-1',fixture_correction=True)
    f=economic_fixture('eco1',(bundle,),(r,),(terminal_dict(),),(won,))
    corr=economic_fixture('eco2',(bundle,),(r,),(terminal_dict(),),(won,loss))
    rep=da.replay_set(corr.bundles,expected_receipts=corr.expected_receipts,expected_terminals=corr.expected_terminals,outcomes=corr.outcomes,initial_weights=W_INITIAL)
    # Economic expected is independent literal; hash below only binds reconciliation.
    assert rep.replay.weights==tuple((n,'0.973000000000') for n in AGENT_IDS)
    return f,corr,rep

def test_integrated_current_weights_post_correction_final_and_archive(tmp_path):
    r=receipt();f,corr,rep=economic_chain(r)
    at=READY+5+900000000  # fixed P2 start + exactly 900s, not TTL extension
    p=phase2_receipt(when=at+0)
    final=phase2_receipt(when=at+4,phase=da.FINAL,weights=tuple((n,'0.973000000000') for n in AGENT_IDS),provisional_digest=p.digest)
    c=expected_context(r,receipts=(r,p,final),economics=(f,corr),inventories=(inventory_dict(),inventory_dict('after',us=at+3)),reconciliations=(dict(fixture_id='recon',account=ACCOUNT,contract='contract1',economic_hash=rep.replay.version_hash,inventory_id='after'),))
    es=opened_events(r)+[phase2_start(),event_dict('provisional',at+0,receipt_digest=p.digest),event_dict('terminal_apply',at+1,fixture_id='eco1',contract='contract1'),event_dict('correction',at+2,fixture_id='eco2',contract='contract1'),event_dict('reconcile',at+3,fixture_id='recon'),event_dict('final',at+4,receipt_digest=final.digest)]
    x=seal_and_run(es,c,cutoff_us=at+5)
    states=[h[2] for h in x.history]
    assert [(s.exposure,s.preparation) for s in states[7:]]==[
        ('OPEN_FIXTURE','FINAL'),('OPEN_FIXTURE','PREPARING_NEXT'),('OPEN_FIXTURE','PROVISIONAL'),
        ('SETTLING_FIXTURE','PREPARING_NEXT'),('SETTLING_FIXTURE','PREPARING_NEXT'),
        ('NONE_FIXTURE','PREPARING_NEXT'),('NONE_FIXTURE','FINAL'),('NONE_FIXTURE','FINAL')]
    s=states[-2]
    assert s.final_receipt==final.digest and s.final_materialization_hash==rep.replay.version_hash
    assert s.economic_replay.replay.canonical==((ACCOUNT,'contract1','lost'),)
    assert s.economic_replay.replay.weights==tuple((n,'0.973000000000') for n in AGENT_IDS)
    assert len(s.contracts)==len(s.intents)==1 and len(s.ledger)==2
    assert s.pending_materialization==() and s.reconciliation_id=='recon'
    # P2 waited exactly900s with fresh provisional/final receipts. Negative boundary
    # tests separately prove the reducer guard, not source coverage or live readiness.
    path=tmp_path/'archive.sqlite';fa.initialize(str(path),ledger_uuid=UUID,account=ACCOUNT)
    a=archive_put(path,x,c);assert a.status=='APPEND_OK'
    recovered=fa.recover(str(path),ledger_uuid=UUID,account=ACCOUNT)
    assert recovered.status=='HISTORY_ONLY' and recovered.admission_blocked
    assert not recovered.execution_allowed and not recovered.purchase_gate and not recovered.calibrated
    before=path.read_bytes()
    with ro(path) as db:
        db.execute('PRAGMA query_only=ON')
        req,res=db.execute('SELECT request,result FROM commits WHERE seq=1').fetchone()
        checkpoint=db.execute('SELECT body FROM checkpoints WHERE seq=1').fetchone()[0]
        # Roundtrip is not independent economics verification or rehydration.
        assert fa._load(res,fa.MAX_RESULT)==x
        assert fa._load(checkpoint,fa.MAX_RESULT)==x.state
        assert len(fa._load(req,fa.MAX_REQUEST)['events'])==len(x.events)
        assert db.execute('SELECT count(*) FROM contracts').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM attempts').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM commits').fetchone()[0]==1
    assert path.read_bytes()==before
    assert recovered.rollback_detection=='ROLLBACK_DETECTION_UNSUPPORTED'

@pytest.mark.parametrize('version',['signal_id','horizon_id','weight_version','config_version','memory_version'])
def test_valid_trace_binding_conflict_after_archive(version,tmp_path):
    r=receipt();c=expected_context(r);x=seal_and_run(opened_events(r),c)
    path=tmp_path/'archive.sqlite';fa.initialize(str(path),ledger_uuid=UUID,account=ACCOUNT)
    a=archive_put(path,x,c);assert a.status=='APPEND_OK'
    trusted=trusted_input();trusted['scope'][version]='changed'
    raw=records_all_buy()
    for row in raw.values():row['scope']=deepcopy(trusted['scope'])
    r2=da.freeze(raw,trusted=trusted);c2=expected_context(r2)
    x2=seal_and_run(opened_events(r2),c2,trace_id='different')
    assert x2.history[-2][2].exposure=='OPEN_FIXTURE' # request valid independently
    reply=archive_put(path,x2,c2,'c2',(1,a.commit_hash))
    assert reply.status=='BLOCKED_BINDING_CONFLICT'
    with ro(path) as db:assert db.execute('SELECT count(*) FROM commits').fetchone()[0]==1
    assert fa.recover(str(path),ledger_uuid=UUID,account=ACCOUNT).sequence==1

def test_exact_archive_retry_after_later_commit(tmp_path):
    r=receipt();c=expected_context(r);x=seal_and_run(opened_events(r),c)
    path=tmp_path/'archive.sqlite';fa.initialize(str(path),ledger_uuid=UUID,account=ACCOUNT)
    a=archive_put(path,x,c);y=seal_and_run(opened_events(r),c,trace_id='second')
    b=archive_put(path,y,c,'c2',(1,a.commit_hash));assert b.status=='APPEND_OK'
    dup=archive_put(path,x,c) # EXACT original previous head, not later head.
    assert dup.status=='IDEMPOTENT_EXISTING' and dup.sequence==1 and dup.commit_hash==a.commit_hash
    with ro(path) as db:
        assert db.execute('SELECT count(*) FROM commits').fetchone()[0]==2
        assert db.execute('SELECT count(*) FROM attempts').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM marker_refs').fetchone()[0]==2

@pytest.mark.parametrize('mode',['truncated','wrong_manifest','malformed'])
def test_bad_trace_does_not_commit_or_change_history(mode,tmp_path):
    r=receipt();c=expected_context(r);x=seal_and_run(opened_events(r),c)
    path=tmp_path/'archive.sqlite';fa.initialize(str(path),ledger_uuid=UUID,account=ACCOUNT)
    a=archive_put(path,x,c);events=archive_inputs(x);manifest=x.manifest
    if mode=='truncated':events=events[:-1]
    elif mode=='wrong_manifest':
        d=da.load_json(manifest);d['events_digest']='0'*64;manifest=da._bound(d)
    else:events[0]['payload']['extra']=True
    with pytest.raises(fa.LedgerError,match='^INVALID_INPUT$'):
        fa.append(str(path),ledger_uuid=UUID,account=ACCOUNT,commit_id='c2',previous_sequence=1,previous_hash=a.commit_hash,events=events,manifest=manifest,expected=c)
    assert fa.recover(str(path),ledger_uuid=UUID,account=ACCOUNT).sequence==1
    with ro(path) as db:assert db.execute('SELECT count(*) FROM commits').fetchone()[0]==1

def test_import_surface_does_not_reach_sender_or_network():
    import ast
    # Source inspection only; do not import live senders to spy on them.
    for module in (dc,ds,da,sb,pt,fa):
        tree=ast.parse(Path(module.__file__).read_text());imports=[]
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):imports.extend(a.name for a in node.names)
            elif isinstance(node,ast.ImportFrom):imports.append(node.module or '')
        assert not any(n.startswith(('engine.execution','engine.orchestrator','websockets','httpx','requests','socket','subprocess')) for n in imports)
    tree=ast.parse(Path(__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('test_')


def test_old_calculation_version_archive_rejected_without_mutation(tmp_path,monkeypatch):
    path=tmp_path/'old-calculation.sqlite'
    # Produces an empty historical-version fixture archive, not a migrated current one.
    with monkeypatch.context() as m:
        m.setattr(pt,'VERSION','offline_trace_v1_us_complete100')
        assert fa.initialize(str(path),ledger_uuid=UUID,account=ACCOUNT).status=='INIT_OK'
    before=path.read_bytes()
    with pytest.raises(fa.LedgerError,match='^IDENTITY_MISMATCH$'):
        fa.recover(str(path),ledger_uuid=UUID,account=ACCOUNT)
    assert path.read_bytes()==before
    with ro(path) as db:
        assert db.execute('SELECT calculation_version FROM meta').fetchone()==('offline_trace_v1_us_complete100|'+da.VERSION,)
