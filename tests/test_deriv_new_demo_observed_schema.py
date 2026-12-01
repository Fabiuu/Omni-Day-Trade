"""Observed field types from sanitized host smoke63b4363,20/11 01:22 BRT.
Values below are synthetic, not a replay of account balance or proposal identity.
"""
import pytest
from engine.data.deriv_demo_readonly import DemoReadOnlyError
from test_deriv_new_demo_readonly import Harness


@pytest.mark.asyncio
async def test_observed_newapi_float_balance_and_quote_types():
    h=Harness();s=h.adapter()
    def observed(obj):
        if obj['msg_type']=='balance':
            obj['balance']={'balance':10000.25,'currency':'USD','loginid':'DOT_SYNTHETIC'}
        else:
            obj['proposal']={'id':'synthetic-never-exposed','ask_price':1.0,'payout':1.8}
    h.mutate=observed
    try:
        await s.connect_and_verify()
        balance=await s.balance()
        proposal=await s.proposal(symbol='frxEURUSD',direction='CALL')
        assert balance['response_schema']=={'balance':'float','currency':'str','loginid':'str'}
        assert proposal['response_schema']=={'id':'str','ask_price':'float','payout':'float'}
        assert balance['balance']=='10000.25'
        assert proposal['ask_price']=='1.0' and proposal['payout']=='1.8'
        assert 'DOT_SYNTHETIC' not in str(balance)+str(proposal)+str(h.logs)
        assert 'synthetic-never-exposed' not in str(balance)+str(proposal)+str(h.logs)
        assert balance['can_buy'] is proposal['can_buy'] is False
    finally: await s.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('convert',[int,str,float])
async def test_documented_numeric_types_preserved_without_float_only_assumption(convert):
    h=Harness();s=h.adapter()
    def typed(obj):
        if obj['msg_type']=='balance': obj['balance']['balance']=convert(10000)
        else:
            obj['proposal']['ask_price']=convert(1)
            obj['proposal']['payout']=convert(2)
    h.mutate=typed
    try:
        await s.connect_and_verify()
        assert (await s.balance())['currency']=='USD'
        assert (await s.proposal(symbol='frxEURUSD',direction='PUT'))['can_buy'] is False
    finally: await s.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('value',[True,None,'NaN','Infinity',float('inf')])
async def test_observed_float_does_not_relax_numeric_validation(value):
    h=Harness();s=h.adapter()
    def bad(obj):obj['balance']['balance']=value
    h.mutate=bad
    await s.connect_and_verify()
    with pytest.raises(DemoReadOnlyError): await s.balance()
    assert h.closed==1
