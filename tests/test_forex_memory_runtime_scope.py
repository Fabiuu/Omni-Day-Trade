"""Forex vs synthetic_index asset class isolation in verified memory scope.

Tests that _verified_scope, _evidence, and _contract_evidence correctly
derive and enforce asset_class from symbol (frx prefix = forex, otherwise
synthetic_index). Real persisted proof join, not helper-only.
"""
import json
import sqlite3

import pytest

from engine.agents.memory import AgentMemoryStore
from engine.agents.memory_ledger import MemoryLedger
from engine.agents.memory_runtime import (mark_verified_journal_outcomes,
                                          verified_settleable_ids,
                                          link_verified_outcomes_to_ledger, _verified_scope)
from engine.models import Vote
from engine.ops.demo_guard import demo_account_ref

# Reuse fixtures and constants from test_memory_p0_isolation
TEST_KEY = b'p0-test-local-key-32bytes-padded!'
EVAL_SCOPE = dict(broker='deriv', asset_class='synthetic_index', product='options',
                  contract_family='rise_fall', symbol='R_100', environment='demo',
                  duration_s=60)
DECIDED = 1_700_000_000


def _decision(store, signal_id, scope, *, ts=DECIDED):
    """scope is a dict"""
    store.store_decision(signal_id=signal_id, symbol=scope['symbol'], direction='CALL',
                         regime='trend', vote=Vote('favor', True, 0.8, 'test'),
                         scope=json.dumps(scope, sort_keys=True), decided_ts=ts)


def _proof(store, signal_id, contract_id, *, won=True, duration=60, symbol='R_100'):
    """Evidência persistida de contrato DEMO confirmado (decisions/orders/
    signals/journal consistentes), como faz o caminho real de settlement."""
    eval_scope = dict(EVAL_SCOPE, symbol=symbol, duration_s=duration)
    store.conn.execute('INSERT INTO signals VALUES(?,?)', (int(signal_id), symbol))
    store.conn.execute('INSERT INTO decisions VALUES(?,?)', (int(signal_id) + 1000, int(signal_id)))
    store.conn.execute('INSERT INTO orders VALUES(?,?,?,?)',
                       (int(signal_id) + 1000, contract_id, 'won' if won else 'lost', duration))
    result = dict(contract_id=contract_id, won=won, epoch_close=DECIDED + duration,
                  evaluation_scope=eval_scope,
                  source_adapter_origin='deriv_demo_broker',
                  account_ref=demo_account_ref('VRTC9999', TEST_KEY))
    store.conn.execute('INSERT INTO journal VALUES(?,?,?,?)',
                       (int(signal_id), (DECIDED + duration + 10) * 1000, 'result',
                        json.dumps(result)))
    store.conn.commit()


@pytest.fixture
def store(tmp_path):
    s = AgentMemoryStore(sqlite3.connect(tmp_path / "mem.sqlite"), clock=lambda: 1_700_000_400)
    s.conn.executescript(
        'CREATE TABLE decisions(id INTEGER, signal_id INTEGER);'
        'CREATE TABLE orders(decision_id INTEGER, contract_id INTEGER, status TEXT, duration_s INTEGER);'
        'CREATE TABLE signals(id INTEGER, symbol TEXT);'
        "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');"
        'CREATE TABLE journal(id INTEGER, ts INTEGER, kind TEXT, payload TEXT);')
    return s


@pytest.mark.parametrize("symbol,asset_class,accepted", [
    ("R_100", "synthetic_index", True),
    ("frxEURUSD", "forex", True),
    ("R_100", "forex", False),
    ("frxEURUSD", "synthetic_index", False),
])
def test_verified_scope_asset_class_isolation(store, symbol, asset_class, accepted):
    """Verified scope accepts matching symbol/asset_class, rejects mismatched."""
    # Build scope from EVAL_SCOPE with actual symbol and tested class + provenance
    scope = dict(EVAL_SCOPE, symbol=symbol, asset_class=asset_class,
                 provenance_class='confirmed_demo_contract')

    assert _verified_scope(scope) is accepted

    # Store decision with this scope
    _decision(store, '1', scope)

    # Create proof with the same symbol
    _proof(store, '1', 777, symbol=symbol)

    # Edit journal result evaluation_scope to scope WITHOUT provenance, commit
    eval_scope_no_prov = dict(scope)
    eval_scope_no_prov.pop('provenance_class', None)
    store.conn.execute(
        "UPDATE journal SET payload = json_set(payload, '$.evaluation_scope', json(?)) WHERE id = 1",
        (json.dumps(eval_scope_no_prov),))
    store.conn.commit()

    # MemoryLedger sameconn clock 1700000500; capture_decision op1 same scope
    ledger = MemoryLedger(store.conn, clock=lambda: 1_700_000_500)
    ledger.capture_decision(operation_id='1', scope=scope, snapshot={'direction': 'CALL'},
                            votes=[], decided_ts=DECIDED)

    # Assert mark_verified_journal_outcomes result ['1'] for accepted else []
    marked = mark_verified_journal_outcomes(store, limit=1)
    assert marked == (['1'] if accepted else [])

    # verified_settleable_ids same
    settleable = verified_settleable_ids(store, limit=1)
    assert settleable == (['1'] if accepted else [])

    # link_verified_outcomes_to_ledger same
    linked = link_verified_outcomes_to_ledger(store, ledger, limit=1)
    assert linked == (['1'] if accepted else [])

    # rerun link[] always
    linked2 = link_verified_outcomes_to_ledger(store, ledger, limit=1)
    assert linked2 == []


