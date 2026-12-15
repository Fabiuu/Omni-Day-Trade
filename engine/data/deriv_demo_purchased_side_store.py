"""Additive SQLite side-evidence store for the opt-in DEMO observation.

No startup schema change, network access, or legacy backfill.
"""
from engine.data.deriv_demo_purchased_side import demo_purchased_side


def init_demo_side_proof_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS demo_purchased_side_proof (
        contract_id INTEGER PRIMARY KEY,
        account_ref TEXT NOT NULL,
        buy_transaction_id INTEGER NOT NULL CHECK(buy_transaction_id > 0),
        purchased_direction TEXT NOT NULL CHECK(purchased_direction IN ('CALL','PUT')),
        observed_ms INTEGER NOT NULL CHECK(observed_ms > 0),
        divergence TEXT CHECK(divergence IS NULL OR
            divergence = 'purchased_side_differs_from_decision')
    )''')


def record_demo_side_proof(conn, **broker_envelopes):
    """Persist only parsed broker evidence; existing proof is never overwritten.

    Commits are the caller's responsibility. First evidence arrival is stable
    across replays. No identifier or broker payload is returned to the logger.
    """
    proof = demo_purchased_side(**broker_envelopes)
    if proof is None:
        return {'status': 'indisponivel'}
    return _record_validated_side_proof(conn, key=broker_envelopes['contract_id'],
        account=broker_envelopes['buy_account_ref'], proof=proof)


def _record_validated_side_proof(conn, *, key, account, proof):
    side = proof['purchased_direction']
    transaction = proof['buy_transaction_id']
    observed = proof['observed_ms']
    divergence = proof['divergence']
    inserted = conn.execute('''INSERT INTO demo_purchased_side_proof
        (contract_id,account_ref,buy_transaction_id,purchased_direction,observed_ms,divergence)
        VALUES (?,?,?,?,?,?) ON CONFLICT(contract_id) DO NOTHING''',
        (key, account, transaction, side, observed, divergence)).rowcount == 1
    row = conn.execute('''SELECT account_ref,buy_transaction_id,purchased_direction,divergence
        FROM demo_purchased_side_proof WHERE contract_id=?''', (key,)).fetchone()
    if row is None or tuple(row) != (account, transaction, side, divergence):
        return {'status': 'indisponivel', 'alert': 'purchased_side_proof_conflict'}
    result = {'status': 'gravado' if inserted else 'ja_gravado',
              'purchased_direction': side}
    if inserted and divergence:
        result['alert'] = divergence
    return result
