import json,sqlite3
from decimal import Decimal
import pytest
from engine.application.forex_demo_terminal import apply_demo_profit_table,install_demo_terminal_outbox
from engine.risk.forex_control import set_kill
from engine.risk.forex_streak import record_settlement
from engine.execution.executor import _tx
from test_forex_demo_dispatch_kernel import setup,buy
from test_forex_session_net_risk import risk
from test_forex_decision_evidence import NOW


def raw(sale='1.80',**changes):
    row=dict(contract_id=804,transaction_id=902,buy_price='1',sell_price=sale,purchase_time=NOW//1000,sell_time=NOW//1000+900)
    row.update(changes)
    return json.dumps(dict(req_id=8,msg_type='profit_table',profit_table=dict(count=1,transactions=[row])))


async def terminal(tmp_path):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    await kernel.dispatch_once();kernel.record_buy_receipt(buy());install_demo_terminal_outbox(con)
    kw=dict(enabled=True,conn=con,binding=binding,context=ctx,risk=risk(),raw=raw(),request_id=8,observed_ms=NOW+910000,session_guard=lambda ref:True)
    return con,ctx,binding,kw


def test_disabled_touches_nothing():assert apply_demo_profit_table(conn=object())['status']=='disabled'


@pytest.mark.asyncio
@pytest.mark.parametrize('sale,status,profit',[('1.80','WIN','.8'),('0','LOSS','-1'),('1','TIE','0')])
async def test_atomic_terminal_idempotent_risk_and_outbox_no_phantom_order(tmp_path,sale,status,profit):
    con,ctx,binding,kw=await terminal(tmp_path);kw['raw']=raw(sale)
    # Existing prior loss makes neutral behavior observable.
    record_settlement(con,session_id=ctx.control_session_id,event_id='prior',symbol=binding.symbol,settled_ms=NOW-1,profit=Decimal('-1'))
    first=apply_demo_profit_table(**kw);again=apply_demo_profit_table(**kw)
    assert first['result']==status and Decimal(first['profit'])==Decimal(profit)
    assert first['replay'] is False and again['replay'] is True
    assert first['memory_json_acknowledged'] is first['purchase_allowed'] is False
    assert con.execute('SELECT count(*) FROM forex_demo_terminal_outbox').fetchone()[0]==1
    assert con.execute('SELECT count(*) FROM forex_streak_events WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==2
    streak=con.execute('SELECT streak FROM forex_streak_state WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]
    assert streak=={'WIN':0,'LOSS':2,'TIE':1}[status]
    with _tx(con):exposure=risk().forex_intent_exposure(con,pair_scopes=dict(ctx.pair_scopes),session_start_ms=ctx.session_start_ms,day_start_ms=NOW//86400000*86400000)
    assert Decimal(exposure['net_pnl_usd'])==Decimal(profit) and exposure['reserved_count']==0
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE name='orders'").fetchone()[0]==0
    assert con.execute('SELECT settle_status FROM order_intents').fetchone()[0]=={'WIN':'won','LOSS':'lost','TIE':'tie'}[status]
    path=con.execute('PRAGMA database_list').fetchone()[2];con.close();con=sqlite3.connect(path,isolation_level=None);kw['conn']=con
    assert apply_demo_profit_table(**kw)['replay'] is True;con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['session','digest_conflict','cid','profit','missing_outbox','streak_missing','wrong_context'])
async def test_conflict_rolls_back_or_preserves_existing_terminal(mode,tmp_path):
    con,ctx,binding,kw=await terminal(tmp_path)
    if mode=='session':kw['session_guard']=lambda ref:False
    elif mode=='digest_conflict':
        apply_demo_profit_table(**kw);kw['raw']=raw('1.90')
    elif mode=='cid':kw['raw']=raw(contract_id=805)
    elif mode=='profit':kw['raw']=raw('-1')
    elif mode=='missing_outbox':con.execute('DROP TABLE forex_demo_terminal_outbox')
    elif mode=='streak_missing':con.execute('DELETE FROM forex_streak_state WHERE session_id=?',(ctx.control_session_id,))
    else:con.execute('UPDATE forex_risk_sessions SET session_start_ms=session_start_ms+1')
    if mode=='cid':
        assert apply_demo_profit_table(**kw)['status']=='pending_settlement'
    else:
        with pytest.raises((ValueError,RuntimeError,sqlite3.Error)):apply_demo_profit_table(**kw)
    expected='settled' if mode=='digest_conflict' else 'bought_unrecorded'
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]==expected
    if mode not in ('missing_outbox','digest_conflict'):
        assert con.execute('SELECT count(*) FROM forex_demo_terminal_outbox').fetchone()[0]==0
    con.close()


@pytest.mark.asyncio
async def test_stop_does_not_block_confirmed_terminal_or_clear_kill(tmp_path):
    con,ctx,binding,kw=await terminal(tmp_path);set_kill(con,ctx.control_session_id,NOW,True)
    assert apply_demo_profit_table(**kw)['status']=='terminal_applied_outbox_pending'
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==1
    con.close()


@pytest.mark.asyncio
async def test_terminal_via_parser_poc_e_replay_consistente(tmp_path):
    # v22x30 (decisão registrada): o MESMO apply atomico aceita o parser da
    # fonte (POC); digest cobre a fonte, entao replay com o MESMO parser
    # e idempotente e o outbox registra a proveniencia real.
    from engine.data.deriv_demo_reconciliation import parse_demo_poc_settlement
    con,ctx,binding,kw=await terminal(tmp_path)
    kw['raw']=json.dumps(dict(req_id=8,msg_type='proposal_open_contract',
        proposal_open_contract=dict(contract_id=804,status='won',is_sold=1,
            buy_price='1',sell_price='1.80',purchase_time=NOW//1000,
            sell_time=NOW//1000+900,transaction_ids=dict(buy=901,sell=902))))
    kw['parser']=parse_demo_poc_settlement
    first=apply_demo_profit_table(**kw);again=apply_demo_profit_table(**kw)
    assert first['result']=='WIN' and first['replay'] is False
    assert again['replay'] is True
    import json as _j
    payload=_j.loads(con.execute('SELECT payload FROM forex_demo_terminal_outbox').fetchone()[0])
    assert payload['settlement']['source']=='Deriv_proposal_open_contract'
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE name='orders'").fetchone()[0]==0
    con.close()
