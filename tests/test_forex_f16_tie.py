from decimal import Decimal
import pytest
from engine.execution.executor import _tx
from engine.risk.forex_streak import record_settlement
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk
from test_forex_decision_evidence import NOW


@pytest.mark.asyncio
@pytest.mark.parametrize('profit',['0','0.0','-0','0E-20'])
async def test_f16_tie_zero_is_neither_win_nor_loss_and_no_net_change(tmp_path,profit):
    con,ctx,binding,ref=await reserved(tmp_path)
    con.execute("UPDATE order_intents SET state='settled',settle_profit=?,settle_status='tie',settle_epoch=?,settle_digest=?",(profit,NOW//1000,'a'*64))
    with _tx(con):
        state=risk().forex_intent_exposure(con,pair_scopes=dict(ctx.pair_scopes),session_start_ms=ctx.session_start_ms,day_start_ms=NOW//86400000*86400000)
    assert Decimal(state['net_pnl_usd'])==0 and state['reserved_count']==0
    record_settlement(con,session_id=ctx.control_session_id,event_id='loss',symbol=binding.symbol,settled_ms=NOW,profit=Decimal('-1'))
    record_settlement(con,session_id=ctx.control_session_id,event_id='tie',symbol=binding.symbol,settled_ms=NOW+1,profit=Decimal(profit))
    assert con.execute('SELECT streak,pause_until_ms FROM forex_streak_state WHERE session_id=?',(ctx.control_session_id,)).fetchone()==(1,0)
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('profit',['1','-1','0.0001','NaN','Infinity','bad'])
async def test_f16_tie_nonzero_or_invalid_profit_remains_fail_closed(tmp_path,profit):
    con,ctx,binding,ref=await reserved(tmp_path)
    con.execute("UPDATE order_intents SET state='settled',settle_profit=?,settle_status='tie',settle_epoch=?,settle_digest=?",(profit,NOW//1000,'a'*64))
    with pytest.raises(ValueError):
        with _tx(con):risk().forex_intent_exposure(con,pair_scopes=dict(ctx.pair_scopes),session_start_ms=ctx.session_start_ms,day_start_ms=NOW//86400000*86400000)
    con.close()
