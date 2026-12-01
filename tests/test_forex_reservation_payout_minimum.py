from decimal import Decimal
import pytest
from engine.application.forex_demo_reservation import prepare_demo_reservation
from test_forex_demo_reservation import setup


@pytest.mark.asyncio
@pytest.mark.parametrize('payout,minimum,allowed',[(1.74,'1.75',False),(1.75,'1.75',True),
    (1.8,'1.80',True),(1.79,'1.80',False),(1.1,'1.00',True)])
async def test_atomic_reservation_uses_selected_quote_configured_min_not_loose_smoke_rule(tmp_path,payout,minimum,allowed):
    args,con,h,port,kwargs=setup(tmp_path)
    h.mutate=lambda obj:obj['proposal'].update(payout=payout)
    kwargs['min_payout_total']=Decimal(minimum)
    await port.connect_and_verify()
    try:
        if allowed:
            result=await prepare_demo_reservation(**kwargs)
            assert not result['purchase_allowed']
        else:
            with pytest.raises(Exception):await prepare_demo_reservation(**kwargs)
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==int(allowed)
        assert all('buy' not in r for r in h.sockets[0].sent)
    finally:await port.close();con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('value',[None,True,'1.75',Decimal('NaN'),Decimal('Infinity'),Decimal('.99'),Decimal('101')])
async def test_invalid_config_denied_before_quote(tmp_path,value):
    args,con,h,port,kwargs=setup(tmp_path)
    kwargs['min_payout_total']=value
    with pytest.raises(Exception):await prepare_demo_reservation(**kwargs)
    assert h.rest==h.sockets==[] and con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
    con.close()


@pytest.mark.asyncio
async def test_default_is_1_75_and_smoke_public_remains_quote_only(tmp_path):
    args,con,h,port,kwargs=setup(tmp_path)
    h.mutate=lambda obj:obj['proposal'].update(payout=1.1)
    await port.connect_and_verify()
    try:
        # Read-only smoke can inspect a low quote, never turn it into an intent.
        assert (await port.proposal(symbol='frxEURUSD',direction='CALL'))['can_buy'] is False
        with pytest.raises(Exception):await prepare_demo_reservation(**kwargs)
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
    finally:await port.close();con.close()
