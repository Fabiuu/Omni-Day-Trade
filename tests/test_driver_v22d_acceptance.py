"""Driver-owned acceptance, v22d. Offline only, no sockets/accounts/orders.

Run from repo root: python -m pytest -q tests/test_driver_v22d_acceptance.py
Production binder, kernel, STOP boundary, feed and SQLite ledger are exercised.
Only time, provider payloads and transport are fixtures. Do not edit these tests.
The added handoff API is documented in DRIVER_V22D_CONTRACT.md.
"""
import socket as std_socket

import pytest

import scripts.aceite_1_live_demo as runner
import engine.application.forex_demo_dispatch_kernel as kernel_module
from engine.application.forex_decision_evidence import (
    bind_dispatch_evidence, SourceStamp, VOTERS,
)
from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from test_forex_decision_evidence import fixture, NOW
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk
from test_forex_public_feed import ForexPublicFeed, PAIRS, seed
from test_deriv_demo_write_boundary import socket, frames

E = NOW  # Existing fixture is an exact 900s entry boundary.
CYCLE = 'driver-v22d:decision1:anchor100:entry%d' % E
OLD_CYCLE = 'driver-v22d:previous-decision:entry%d' % (E - 900000)


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError('acceptance tests must never connect to a network')
    monkeypatch.setattr(std_socket.socket, 'connect', deny_network)
    monkeypatch.setattr(std_socket.socket, 'connect_ex', deny_network)
    monkeypatch.setattr(std_socket, 'create_connection', deny_network)


def real_snapshot():
    # At E-64 the latest closed M1 candle has OPEN E-180, CLOSE E-120.
    # Candle.epoch means OPEN, not CLOSE. Use the real feed parser/snapshot.
    feed = ForexPublicFeed(PAIRS[0])
    epoch = E // 1000 - 64
    seed(feed, now=epoch, mono=100.0)
    snap = feed.snapshot(epoch, 100.0)
    return feed, snap


def evidence(clock, *, previous=False, missing_epoch=False):
    a = fixture()
    a.pop('conn').close()
    _, snap = real_snapshot()
    last = snap['candle_batch'].closed[-1]
    closed_epoch = last.epoch + last.granularity_s
    receipts = {name: 100.0 + 64.0 * i / (len(VOTERS) - 1)
                for i, name in enumerate(VOTERS)}
    if previous:
        # Recent receipts must NOT launder votes from another cycle.
        receipts = {name: 163.0 for name in VOTERS}
    vote_cycle = OLD_CYCLE if previous else CYCLE
    a.update(
        now_ms=clock['ms'], entry_ms=E, now_mono=clock['mono'],
        candle_asof_ms=clock['ms'], received_mono=receipts,
        cycle_anchor_mono=100.0,
        source_stamps=tuple(
            SourceStamp(name, 'offline-feed:' + name,
                        E + round((receipt - 164.0) * 1000), E + 5000)
            for name, receipt in sorted(receipts.items())),
        cycle_context={
            'cycle_id': vote_cycle,
            'current_cycle_id': CYCLE,
            'anchor_candle_close_epoch': None if missing_epoch else closed_epoch,
            'planned_entry_ms': E,
            'anchor_mono': 100.0,
            'boundary_mono': 164.0,
            'vote_cycle_ids': {name: vote_cycle for name in VOTERS},
        },
    )
    return a


async def kernel_case(tmp_path, clock, *, previous=False, missing_epoch=False):
    con, ctx, binding, _ = await reserved(tmp_path)
    ws = socket()  # Actual websocket protocol over memory-only Wire, no fd.
    calls = []

    def provider(*_a):
        calls.append((clock['ms'], clock['mono']))
        args = evidence(clock, previous=previous, missing_epoch=missing_epoch)
        # Independent source stamps outlive the handoff so a late denial
        # must come from the handoff clock gate, never accidental expiry.
        args['source_stamps'] = tuple(
            SourceStamp(s.role, s.source_ref, s.as_of_ms, E + 60000)
            for s in args['source_stamps'])
        return args

    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=StopWriteBoundary(), ws=ws, evidence_provider=provider,
        session_guard=lambda account, transport: transport is ws,
        utc_ms=lambda: clock['ms'], request_id=7, cycle_id=CYCLE,
    )
    return con, ws, calls, kernel


def bind(clock, **kwargs):
    a = evidence(clock, **kwargs)
    con = fixture()['conn']
    try:
        bound = bind_dispatch_evidence(conn=con, **a)
        return bound
    finally:
        con.close()


@pytest.mark.asyncio
async def test_01_real_feed_epoch_and_64s_collection_dispatch_E_plus_0_2_pass(tmp_path):
    _, snap = real_snapshot()
    assert snap['snapshot_status'] == 'available'
    last = snap['candle_batch'].closed[-1]
    assert last.granularity_s == 60
    assert last.epoch == E // 1000 - 180
    assert runner._candle_close_epoch(snap) == last.epoch + 60
    clock = {'ms': E + 200, 'mono': 164.2}
    a = evidence(clock)
    stamps = runner._stamps(a['records'], E + 200,
                            received_mono=a['received_mono'],
                            mono_anchor=164.2, candle_expires_ms=E + 5000)
    assert abs(min(s.as_of_ms for s in stamps) - (E - 64000)) <= 1
    assert all(s.expires_ms >= E + 5000 for s in stamps)
    bound = bind(clock)
    assert bound.direction == 'CALL'
    assert not bound.execution_allowed and not bound.purchase_allowed
    con, ws, calls, kernel = await kernel_case(tmp_path, clock)
    try:
        result = await kernel.dispatch_once()
        assert result['status'] == 'written_unknown_awaiting_receipt'
        assert len(frames(ws)) == 1  # Simulated memory frame, never a real order.
        assert len(calls) >= 2  # Both guards around UNKNOWN persistence ran.
        assert con.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert len(frames(ws)) == 1
    finally:
        con.close()


@pytest.mark.asyncio
async def test_02_dispatch_E_plus_20s_blocked_by_binder_and_kernel(tmp_path):
    clock = {'ms': E + 20000, 'mono': 184.0}
    # Keep generic source evidence valid so the +5s gate, not stale data,
    # owns the refusal. No production gate is mocked or replaced.
    a = evidence(clock)
    a['source_stamps'] = tuple(
        SourceStamp(s.role, s.source_ref, s.as_of_ms, E + 60000)
        for s in a['source_stamps'])
    con = fixture()['conn']
    try:
        with pytest.raises(ValueError):
            bind_dispatch_evidence(conn=con, **a)
    finally:
        con.close()
    con, ws, calls, kernel = await kernel_case(tmp_path, clock)
    try:
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_03_previous_cycle_with_recent_receipts_blocked(tmp_path):
    clock = {'ms': E + 200, 'mono': 164.2}
    with pytest.raises(ValueError):
        bind(clock, previous=True)
    con, ws, calls, kernel = await kernel_case(tmp_path, clock, previous=True)
    try:
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_04_missing_anchor_epoch_fail_closed(tmp_path):
    clock = {'ms': E + 200, 'mono': 164.2}
    with pytest.raises(ValueError):
        bind(clock, missing_epoch=True)
    con, ws, calls, kernel = await kernel_case(tmp_path, clock, missing_epoch=True)
    try:
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()


@pytest.mark.asyncio
async def test_05_plus5s_rechecked_after_UNKNOWN_before_last_write(tmp_path, monkeypatch):
    clock = {'ms': E + 200, 'mono': 164.2}
    con, ws, calls, kernel = await kernel_case(tmp_path, clock)
    original = kernel_module.persist_demo_unknown
    persisted = []

    def delayed_persistence(*args, **kwargs):
        assert ws.transport.sent == []
        result = original(*args, **kwargs)
        persisted.append(result)
        # First final_guard passed within +5s. SQLite work then takes time.
        # The SECOND real guard must deny the frame, not a runner precheck.
        clock.update(ms=E + 5200, mono=169.2)
        return result

    monkeypatch.setattr(kernel_module, 'persist_demo_unknown', delayed_persistence)
    try:
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert persisted == [True]  # Reached the actual race point.
        assert len(calls) >= 2
        assert calls[0][0] == E + 200 and calls[-1][0] == E + 5200
        assert ws.transport.sent == []
        assert con.execute('SELECT state FROM order_intents').fetchone()[0] == 'unknown'
        with pytest.raises(ValueError):
            await kernel.dispatch_once()
        assert ws.transport.sent == []
    finally:
        con.close()
