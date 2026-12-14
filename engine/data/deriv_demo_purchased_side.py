"""Collect purchase-side evidence from already-received DEMO envelopes.

This is a pure parser. Account references must come from the verified
transport at each receipt, not from a payload or decision. No active caller.
"""
from engine.data.deriv_demo_reconciliation import (
    DemoSettlementEvidence,
    _envelope,
    _integer,
    parse_demo_buy_receipt,
    parse_demo_poc_settlement,
)


def demo_purchased_side(*, environment, buy_raw, buy_request_id, proposal_id,
                        buy_account_ref, settlement_raw, settlement_request_id,
                        settlement_account_ref, contract_id, reserved_ms,
                        observed_ms, stake, decision_side):
    """Return allowlisted evidence fields; unknown stays absent, never guessed."""
    if environment != 'demo' or buy_account_ref != settlement_account_ref:
        return None
    try:
        buy = parse_demo_buy_receipt(buy_raw, request_id=buy_request_id,
                                     proposal_id=proposal_id,
                                     account_ref=buy_account_ref, stake=stake)
        if buy.contract_id != contract_id:
            return None
        terminal = parse_demo_poc_settlement(
            settlement_raw, request_id=settlement_request_id,
            contract_id=contract_id, account_ref=settlement_account_ref,
            reserved_ms=reserved_ms, observed_ms=observed_ms, stake=stake,
        )
        if type(terminal) is not DemoSettlementEvidence:
            return None
        rawbuy = _envelope(buy_raw, dict(buy=proposal_id,
            price=1 if buy.buy_price == 1 else float(buy.buy_price),
            req_id=buy_request_id), 'buy')
        poc = _envelope(settlement_raw, dict(proposal_open_contract=1,
            contract_id=contract_id, req_id=settlement_request_id),
            'proposal_open_contract')
        transaction = _integer(rawbuy.get('transaction_id'), 'buy_transaction_id')
        corroborated = _integer(poc['transaction_ids'].get('buy'), 'poc_buy_transaction_id')
        side = poc.get('contract_type')
        if transaction != corroborated or type(side) is not str or side not in ('CALL', 'PUT'):
            return None
        if 'contract_type' in rawbuy and rawbuy['contract_type'] != side:
            return None
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
        return None
    return dict(purchased_direction=side, observed_ms=observed_ms,
                buy_transaction_id=transaction,
                divergence=('purchased_side_differs_from_decision'
                            if decision_side in ('CALL', 'PUT') and decision_side != side else None))
