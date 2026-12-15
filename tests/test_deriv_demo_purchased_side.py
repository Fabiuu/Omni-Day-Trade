"""Offline evidence tests. The two envelopes and account refs are synthetic."""
import json
from decimal import Decimal

import pytest

from engine.data.deriv_demo_purchased_side import demo_purchased_side


@pytest.fixture
def case():
    ref = 'dot-' + 'b' * 32
    now = 1800000000000
    buy = dict(req_id=1, msg_type='buy', buy=dict(contract_id=901,
               transaction_id=31, buy_price='1.25'))
    settle = dict(req_id=2, msg_type='proposal_open_contract',
                  proposal_open_contract=dict(contract_id=901, contract_type='CALL',
                      transaction_ids=dict(buy=31, sell=32), status='won', is_sold=1,
                      buy_price='1.25', sell_price='2.00', purchase_time=now // 1000,
                      sell_time=now // 1000 + 900))
    args = dict(environment='demo', buy_request_id=1, proposal_id='fixture',
                buy_account_ref=ref, settlement_request_id=2,
                settlement_account_ref=ref, contract_id=901, reserved_ms=now,
                observed_ms=now + 910000, stake=Decimal('1.25'), decision_side='CALL')
    return buy, settle, args


def project(case):
    buy, settle, args = case
    return demo_purchased_side(buy_raw=json.dumps(buy), settlement_raw=json.dumps(settle), **args)


def test_confirmed_broker_side_only(case):
    assert project(case) == dict(purchased_direction='CALL',
        observed_ms=case[2]['observed_ms'], buy_transaction_id=31, divergence=None)


def test_confirmed_side_diverges_from_decision(case):
    case[1]['proposal_open_contract']['contract_type'] = 'PUT'
    assert project(case) == dict(purchased_direction='PUT',
        observed_ms=case[2]['observed_ms'], buy_transaction_id=31, divergence='purchased_side_differs_from_decision')


@pytest.mark.parametrize('bad_env', ['real', 'paper', None])
def test_non_demo_unavailable(case, bad_env):
    case[2]['environment'] = bad_env
    assert project(case) is None


@pytest.mark.parametrize('failure', [
    'legacy_no_receipt', 'legacy_no_type', 'wrong_account', 'wrong_buy_contract',
    'wrong_poc_contract', 'wrong_tx', 'missing_tx', 'invalid_type',
    'wrong_request', 'pending_settlement', 'conflicting_broker_type',
])
def test_missing_or_uncorroborated_side_unavailable(case, failure):
    buy, settle, args = case
    p = settle['proposal_open_contract']
    if failure == 'legacy_no_receipt': buy.clear()
    if failure == 'legacy_no_type': p.pop('contract_type')
    if failure == 'wrong_account': args['buy_account_ref'] = 'dot-' + 'c' * 32
    if failure == 'wrong_buy_contract': buy['buy']['contract_id'] = 902
    if failure == 'wrong_poc_contract': p['contract_id'] = 902
    if failure == 'wrong_tx': p['transaction_ids']['buy'] = 33
    if failure == 'missing_tx': buy['buy'].pop('transaction_id')
    if failure == 'invalid_type': p['contract_type'] = 'CALL like text'
    if failure == 'wrong_request': settle['req_id'] = 3
    if failure == 'pending_settlement': p.update(is_sold=0, status='open')
    if failure == 'conflicting_broker_type': buy['buy']['contract_type'] = 'PUT'
    assert project(case) is None


def _write(conn, case):
    from engine.data.deriv_demo_purchased_side_store import record_demo_side_proof
    buy, settle, args = case
    return record_demo_side_proof(conn, buy_raw=json.dumps(buy),
                                  settlement_raw=json.dumps(settle), **args)


def _copy(tmp_path):
    import sqlite3
    from engine.data.deriv_demo_purchased_side_store import init_demo_side_proof_schema
    conn = sqlite3.connect(tmp_path / 'isolated-demo.db')
    conn.execute('CREATE TABLE legacy_results (id INTEGER PRIMARY KEY, value TEXT)')
    conn.execute("INSERT INTO legacy_results VALUES (1, 'unchanged')")
    init_demo_side_proof_schema(conn)
    return conn


def test_store_replay_keeps_first_proof_and_does_not_duplicate(tmp_path, case):
    with _copy(tmp_path) as conn:
        case[1]['proposal_open_contract']['contract_type'] = 'PUT'
        assert _write(conn, case) == dict(status='gravado', purchased_direction='PUT',
            alert='purchased_side_differs_from_decision')
        original = case[2]['observed_ms']
        case[2]['observed_ms'] += 10000
        assert _write(conn, case) == dict(status='ja_gravado', purchased_direction='PUT')
        assert conn.execute('''SELECT COUNT(*),purchased_direction,observed_ms
            FROM demo_purchased_side_proof''').fetchone() == (1, 'PUT', original)
        assert conn.execute('SELECT * FROM legacy_results').fetchall() == [(1, 'unchanged')]


@pytest.mark.parametrize('conflict', ['side', 'account', 'transaction'])
def test_store_contract_conflict_never_overwrites(tmp_path, case, conflict):
    with _copy(tmp_path) as conn:
        assert _write(conn, case)['status'] == 'gravado'
        if conflict == 'side':
            case[1]['proposal_open_contract']['contract_type'] = 'PUT'
        elif conflict == 'transaction':
            case[0]['buy']['transaction_id'] = 35
            case[1]['proposal_open_contract']['transaction_ids']['buy'] = 35
        else:
            case[2]['buy_account_ref'] = case[2]['settlement_account_ref'] = 'dot-' + 'd' * 32
        assert _write(conn, case) == dict(status='indisponivel', alert='purchased_side_proof_conflict')
        assert conn.execute('SELECT purchased_direction FROM demo_purchased_side_proof').fetchall() == [('CALL',)]


def test_store_does_not_backfill_without_evidence(tmp_path, case):
    with _copy(tmp_path) as conn:
        case[0]['buy'].pop('transaction_id')
        assert _write(conn, case) == dict(status='indisponivel')
        assert conn.execute('SELECT * FROM demo_purchased_side_proof').fetchall() == []
        assert conn.execute('SELECT * FROM legacy_results').fetchall() == [(1, 'unchanged')]
