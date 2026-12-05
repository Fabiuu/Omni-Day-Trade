import json
from dataclasses import replace
from decimal import Decimal

import pytest

from engine.application.forex_demo_dispatch_ledger import (
    snapshot_reserved_demo_intent,
    persist_demo_dry_no_buy,
    persist_demo_unknown,
    persist_demo_buy_receipt,
    persist_demo_corte_no_buy,
    persist_demo_unknown_resolved_no_buy,
    persist_demo_recusa_api_no_buy,
    reconcilia_unknown_opt_in,
)
from engine.data.deriv_demo_reconciliation import parse_demo_buy_receipt
from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.manager import RiskLimits, RiskManager
from test_forex_decision_evidence import NOW
from test_forex_demo_reservation import setup
from test_forex_persistent_reservation import persistent
from engine.risk.forex_persistent_session import load_or_create_risk_context
from engine.application.forex_demo_reservation import prepare_demo_reservation


async def reserved(tmp_path):
    args, con, harness, port, kwargs = setup(tmp_path)
    kwargs = persistent(kwargs)
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    await port.close()
    scope, proposal = con.execute("SELECT scope,proposal_id FROM order_intents").fetchone()
    ref = scope.split(':forex:')[0]
    scopes = {p: ref + ':forex:' + p for p in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')}
    ctx = load_or_create_risk_context(con, pair_scopes=scopes, now_ms=NOW)
    con.execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    con.execute('UPDATE order_intents SET ask_price=2.35 WHERE decision_id=1')
    row = con.execute('SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    return con, ctx, row, proposal, ref


def risk(stake=Decimal('2.35')):
    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                       forex_cfg=ForexCfg(stake, None, None))


def receipt(ref):
    return parse_demo_buy_receipt(json.dumps(dict(req_id=7, msg_type='buy', buy=dict(contract_id=804, buy_price=2.35))),
                                  request_id=7, proposal_id='private-proposal', account_ref=ref, stake=Decimal('2.35'))


@pytest.mark.asyncio
async def test_snapshot_stake_is_explicit_and_validated(tmp_path):
    con, ctx, row, proposal, _ = await reserved(tmp_path)
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    assert binding.stake_usd == Decimal('2.35')
    with pytest.raises(ValueError, match='decision_binding_changed'):
        snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row, proposal_id=proposal, now_ms=NOW)
    with pytest.raises(ValueError, match='decision_binding_changed'):
        snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row, proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('1'))
    for value in (2.35, Decimal('0'), Decimal('NaN')):
        with pytest.raises(ValueError, match='invalid_stake'):
            snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row, proposal_id=proposal, now_ms=NOW, stake_usd=value)
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('transition', [persist_demo_dry_no_buy, persist_demo_unknown, persist_demo_corte_no_buy])
async def test_persist_uses_pinned_stake_and_rejects_decision_mutation(tmp_path, transition):
    con, ctx, row, proposal, ref = await reserved(tmp_path)
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    if transition is persist_demo_unknown:
        call = lambda: transition(con, binding=binding, context=ctx, risk=risk(), now_ms=NOW)
    elif transition is persist_demo_buy_receipt:
        persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(), now_ms=NOW)
        call = lambda: transition(con, binding=binding, context=ctx, receipt=receipt(ref))
    else:
        call = lambda: transition(con, binding=binding, context=ctx, now_ms=NOW)
    assert call() is True
    assert con.execute('SELECT ask_price FROM order_intents').fetchone() == (2.35,)
    expected_state = 'unknown' if transition is persist_demo_unknown else 'bought_unrecorded' if transition is persist_demo_buy_receipt else 'resolved_no_buy'
    assert con.execute('SELECT state FROM order_intents').fetchone() == (expected_state,)
    con.close()

    (tmp_path / 'mutated').mkdir()
    con, ctx, row, proposal, ref = await reserved(tmp_path / 'mutated')
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    if transition is persist_demo_buy_receipt:
        persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(), now_ms=NOW)
    con.execute('UPDATE decisions SET stake=1 WHERE id=1')
    if transition is persist_demo_unknown:
        call = lambda: transition(con, binding=binding, context=ctx, risk=risk(), now_ms=NOW)
    elif transition is persist_demo_buy_receipt:
        call = lambda: transition(con, binding=binding, context=ctx, receipt=receipt(ref))
    else:
        call = lambda: transition(con, binding=binding, context=ctx, now_ms=NOW)
    with pytest.raises(ValueError, match='decision_binding_changed'):
        call()
    con.close()


@pytest.mark.asyncio
async def test_unknown_rejects_risk_stake_mismatch(tmp_path):
    con, ctx, row, proposal, _ = await reserved(tmp_path)
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    with pytest.raises(ValueError, match='stake_binding_mismatch'):
        persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(Decimal('3')), now_ms=NOW)
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('transition', [
    persist_demo_dry_no_buy,
    persist_demo_unknown,
    persist_demo_buy_receipt,
    persist_demo_corte_no_buy,
    persist_demo_unknown_resolved_no_buy,
    persist_demo_recusa_api_no_buy,
    reconcilia_unknown_opt_in,
])
async def test_each_persist_uses_direct_binding_stake_pin(tmp_path, transition):
    con, ctx, row, proposal, ref = await reserved(tmp_path)
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    assert binding.stake_usd == Decimal('2.35')

    # Move transitions that require UNKNOWN to that state with the valid pin.
    if transition in (persist_demo_buy_receipt, persist_demo_unknown_resolved_no_buy,
                      persist_demo_recusa_api_no_buy, reconcilia_unknown_opt_in):
        persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(Decimal('2.35')), now_ms=NOW)

    def invoke(candidate):
        if transition is persist_demo_unknown:
            return transition(con, binding=candidate, context=ctx, risk=risk(Decimal('2.35')), now_ms=NOW)
        if transition is persist_demo_buy_receipt:
            return transition(con, binding=candidate, context=ctx, receipt=receipt(ref))
        if transition is persist_demo_unknown_resolved_no_buy:
            return transition(con, binding=candidate, context=ctx, now_ms=NOW,
                proof={'status':'no_buy_proven','no_buy_proven':True,
                       'evidence':{'reserved_ms':NOW,'candidatos_portfolio':0,'candidatos_profit_table':0}})
        if transition is persist_demo_recusa_api_no_buy:
            return transition(con, binding=candidate, context=ctx, now_ms=NOW,
                              recusa={'codigo':'GenericError','classe':'ErroApi','contract_id':None})
        if transition is reconcilia_unknown_opt_in:
            observed = NOW + 1000000
            portfolio = json.dumps(dict(req_id=7, msg_type='portfolio',
                echo_req=dict(portfolio=1, req_id=7), portfolio=dict(contracts=[])))
            profit = json.dumps(dict(req_id=8, msg_type='profit_table',
                echo_req=dict(profit_table=1, date_from=NOW // 1000 - 60,
                    limit=500, offset=0, sort='DESC', req_id=8),
                profit_table=dict(transactions=[], count=0)))
            return transition(con, binding=candidate, context=ctx, now_ms=observed,
                portfolio_raw=portfolio, portfolio_request_id=7,
                profit_raw=profit, profit_request_id=8,
                env={'ODT_RECONCILIA_UNKNOWN':'1'})
        return transition(con, binding=candidate, context=ctx, now_ms=NOW)

    prior_state = con.execute('SELECT state FROM order_intents').fetchone()[0]
    result = invoke(binding)
    assert result == (dict(status='resolved_no_buy', motivo='sem_contrato_nas_duas_leituras')
                      if transition is reconcilia_unknown_opt_in else True)
    con.close()

    for value in (Decimal('1'), Decimal('3')):
        isolated = tmp_path / str(value)
        isolated.mkdir()
        con, ctx, row, proposal, ref = await reserved(isolated)
        binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
            proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
        if transition in (persist_demo_buy_receipt, persist_demo_unknown_resolved_no_buy,
                          persist_demo_recusa_api_no_buy, reconcilia_unknown_opt_in):
            persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(Decimal('2.35')), now_ms=NOW)
        altered = replace(binding, stake_usd=value)
        before = con.execute('SELECT state,ask_price FROM order_intents').fetchone()
        failure = ('stake_binding_mismatch' if transition is persist_demo_unknown else
                   'unknown_resolution_requires_exact_unknown' if transition is persist_demo_unknown_resolved_no_buy else
                   'unknown_resolution_requires_exact_unknown' if transition is reconcilia_unknown_opt_in else
                   'recusa_api_requires_exact_unknown' if transition is persist_demo_recusa_api_no_buy else
                   'receipt_transition_conflict' if transition is persist_demo_buy_receipt else
                   'decision_binding_changed')
        with pytest.raises(ValueError, match=failure):
            invoke(altered)
        assert con.execute('SELECT state,ask_price FROM order_intents').fetchone() == before
        con.close()
