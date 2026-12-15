"""Opt-in receipt evidence for the already authenticated Forex DEMO runner.

Observation is additive and does not change purchase or terminal decisions.
The default path never writes side evidence.
"""
import hashlib
import json
from dataclasses import asdict
from decimal import Decimal

from engine.data.deriv_demo_purchased_side_store import (
    init_demo_side_proof_schema,
    _record_validated_side_proof,
)
from engine.data.deriv_demo_reconciliation import (
    DemoSettlementEvidence, _envelope, _integer,
    parse_demo_poc_settlement,
)


def side_divergence_cycle_reporter(log_cycle):
    """Adapt the copy projection event to the runner's allowlisted log shape."""
    def report(event):
        if type(event) is dict and event.get('event') == 'purchased_side_differs_from_decision':
            log_cycle(gate_reason='purchased_side_differs_from_decision')

    return report


def observe_demo_side(enabled, session_guard, account_ref, observer, **fields):
    """Best-effort observation only; never influence runner transitions."""
    if enabled is not True:
        return
    try:
        if session_guard(account_ref) is True:
            observer(enabled=True, account_ref=account_ref, **fields)
    except Exception:
        # Never include a broker envelope or an exception message in the log.
        return


def project_forex_demo_side_copy(*, enabled=False, conn=None, report_event=None,
                                 intent_key=None, account_ref=None,
                                 settlement_raw=None, settlement_request_id=None,
                                 observed_ms=None):
    """Join the persisted new buy receipt to the canonical verified POC."""
    if enabled is not True:
        return {'status': 'disabled'}
    unavailable = {'status': 'indisponivel'}
    if not callable(report_event) or type(intent_key) is not str or conn.in_transaction:
        return unavailable
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='demo_buy_receipt_capture'").fetchone() is None:
        return unavailable
    row = conn.execute('''SELECT o.settlement_digest,i.settle_digest,o.payload,
            i.created_ms,c.contract_id,c.account_ref,c.buy_transaction_id,c.stake,c.buy_side
        FROM forex_demo_terminal_outbox o
        JOIN order_intents i ON i.idempotency_key=o.intent_key
        JOIN demo_buy_receipt_capture c ON c.intent_key=o.intent_key
          AND c.contract_id=o.contract_id AND c.proposal_id=i.proposal_id
        WHERE o.intent_key=? AND i.contract_id=o.contract_id AND i.state='settled' ''',
        (intent_key,)).fetchone()
    if not row or row[0] != row[1] or row[5] != account_ref:
        return unavailable
    digest, _, raw_payload, reserved_ms, cid, account, tx, stake, buy_side = row
    try:
        payload = json.loads(raw_payload)
        settlement = parse_demo_poc_settlement(settlement_raw,
            request_id=settlement_request_id, contract_id=cid, account_ref=account,
            reserved_ms=reserved_ms, observed_ms=observed_ms, stake=Decimal(stake))
        if (type(settlement) is not DemoSettlementEvidence or payload['environment'] != 'demo'
                or payload['settlement_digest'] != digest or payload['intent_key'] != intent_key):
            return unavailable
        fields = asdict(settlement)
        for name in ('buy_price', 'sell_price', 'profit'):
            fields[name] = format(fields[name].normalize(), 'f')
        exact_digest = hashlib.sha256(json.dumps(fields, sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        if exact_digest != digest or payload['settlement'] != fields:
            return unavailable
        poc = _envelope(settlement_raw, dict(proposal_open_contract=1,
            contract_id=cid, req_id=settlement_request_id), 'proposal_open_contract')
        side = poc.get('contract_type')
        if (_integer(poc['transaction_ids'].get('buy'), 'poc_buy_transaction_id') != tx
                or type(side) is not str or side not in ('CALL', 'PUT')
                or buy_side is not None and buy_side != side):
            return unavailable
        decision = payload.get('direction')
        proof = dict(purchased_direction=side, observed_ms=observed_ms,
            buy_transaction_id=tx, divergence=('purchased_side_differs_from_decision'
                if decision in ('CALL', 'PUT') and side != decision else None))
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
        return unavailable
    conn.execute('BEGIN IMMEDIATE')
    try:
        init_demo_side_proof_schema(conn)
        result = _record_validated_side_proof(conn, key=cid, account=account, proof=proof)
        conn.execute('COMMIT')
    except BaseException:
        conn.execute('ROLLBACK')
        raise
    if result.get('alert'):
        try:
            report_event({'event': result['alert']})
        except Exception:
            result['log_status'] = 'indisponivel'
    return result


def capture_forex_demo_buy_copy(*, enabled=False, conn=None, environment=None,
                                 intent_key=None, account_ref=None, request_id=None,
                                 buy_raw=None):
    """Capture only a newly received receipt, never reconstruct from old rows.

    The caller must bind the account and request to an authenticated DEMO
    session. The capture is independent of the dispatch kernel transaction.
    """
    if enabled is not True:
        return {'status': 'disabled'}
    if environment != 'demo' or conn.in_transaction:
        return {'status': 'indisponivel'}
    from engine.application.forex_demo_dispatch_ledger import _account_ref
    from engine.data.deriv_demo_reconciliation import parse_demo_buy_receipt

    conn.execute('BEGIN IMMEDIATE')
    try:
        intent = conn.execute('''SELECT scope,proposal_id,ask_price,contract_id
            FROM order_intents WHERE idempotency_key=? AND state='bought_unrecorded' ''',
            (intent_key,)).fetchone()
        candidate = None
        if intent and _account_ref(intent[0]) == account_ref and ':forex:' in intent[0]:
            stake = Decimal(str(intent[2]))
            try:
                buy = parse_demo_buy_receipt(buy_raw, request_id=request_id,
                    proposal_id=intent[1], account_ref=account_ref, stake=stake)
                body = _envelope(buy_raw, dict(buy=intent[1], price=int(stake) if stake == 1 else float(stake),
                    req_id=request_id), 'buy')
                transaction = _integer(body.get('transaction_id'), 'buy_transaction_id')
                buy_side = body.get('contract_type')
                if 'contract_type' in body and (type(buy_side) is not str or buy_side not in ('CALL', 'PUT')):
                    raise ValueError('invalid_optional_buy_side')
                if buy.contract_id == intent[3]:
                    candidate = (buy.contract_id, intent_key, account_ref, intent[1],
                                 request_id, transaction, str(stake), buy_side)
            except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
                pass
        if candidate is None:
            conn.execute('ROLLBACK')
            return {'status': 'indisponivel'}
        conn.execute('''CREATE TABLE IF NOT EXISTS demo_buy_receipt_capture (
            contract_id INTEGER PRIMARY KEY, intent_key TEXT NOT NULL UNIQUE,
            account_ref TEXT NOT NULL, proposal_id TEXT NOT NULL,
            request_id INTEGER NOT NULL, buy_transaction_id INTEGER NOT NULL, stake TEXT NOT NULL,
            buy_side TEXT CHECK(buy_side IS NULL OR buy_side IN ('CALL','PUT')))''')
        inserted = conn.execute('''INSERT INTO demo_buy_receipt_capture VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT DO NOTHING''', candidate).rowcount == 1
        stored = conn.execute('SELECT * FROM demo_buy_receipt_capture WHERE contract_id=?',
            (candidate[0],)).fetchone()
        conn.execute('COMMIT')
    except BaseException:
        conn.execute('ROLLBACK')
        raise
    return {'status': ('gravado' if inserted else 'ja_gravado')
            if stored is not None and tuple(stored) == candidate else 'indisponivel'}
