import json
import sqlite3
from decimal import Decimal
import pytest
from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.application.forex_demo_dispatch_ledger import snapshot_reserved_demo_intent,persist_demo_unknown,persist_demo_buy_receipt
from engine.risk.forex_persistent_session import load_or_create_risk_context
from engine.risk.forex_control import set_kill
from engine.data.deriv_demo_reconciliation import parse_demo_buy_receipt
from test_forex_persistent_reservation import persistent
from test_forex_demo_reservation import setup
from test_forex_decision_evidence import NOW
from test_forex_session_net_risk import risk


async def reserved(tmp_path):
    args,con,h,port,kwargs=setup(tmp_path);kwargs=persistent(kwargs)
    await port.connect_and_verify();await prepare_demo_reservation(**kwargs);await port.close()
    scope,proposal=con.execute('SELECT scope,proposal_id FROM order_intents').fetchone()
    ref=scope.split(':forex:')[0];scopes={p:ref+':forex:'+p for p in ('frxEURUSD','frxGBPUSD','frxUSDJPY')}
    ctx=load_or_create_risk_context(con,pair_scopes=scopes,now_ms=NOW)
    row=con.execute('SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    binding=snapshot_reserved_demo_intent(con,context=ctx,symbol=row[2],decision_row=row,proposal_id=proposal,now_ms=NOW,stake_usd=Decimal('1'))
    return con,ctx,binding,ref


def receipt(ref,cid=804):
    return parse_demo_buy_receipt(json.dumps(dict(req_id=7,msg_type='buy',buy=dict(contract_id=cid,buy_price=1))),request_id=7,proposal_id='private-proposal',account_ref=ref)


@pytest.mark.asyncio
async def test_unknown_survives_restart_and_cannot_be_dispatched_twice(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    assert persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW) is True
    con.close();con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('unknown',None)
    with pytest.raises(ValueError,match='fresh_exact_intent'):
        persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW+1)
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='unknown'
    con.close()


@pytest.mark.asyncio
async def test_correlated_receipt_keeps_pair_reserved_and_idempotent(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
    for _ in range(2):assert persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt(ref)) is True
    assert con.execute('SELECT state,contract_id,order_id FROM order_intents').fetchone()==('bought_unrecorded',804,None)
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='orders'").fetchone()[0]==0
    with pytest.raises(ValueError,match='transition_conflict'):
        persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt(ref,805))
    with pytest.raises(ValueError):persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['kill','stale','decision','context','state','clock','durability'])
async def test_unknown_denial_never_transitions_to_dispatchable(mode,tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path);now=NOW
    if mode=='kill':set_kill(con,ctx.control_session_id,NOW,True)
    elif mode=='stale':now+=2000
    elif mode=='decision':con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    elif mode=='context':con.execute('UPDATE forex_risk_sessions SET session_start_ms=session_start_ms+1')
    elif mode=='state':con.execute("UPDATE order_intents SET proposal_id='changed'")
    elif mode=='clock':con.execute("INSERT INTO forex_streak_events VALUES(?,'future','frxEURUSD',?,'-1',1)",(ctx.control_session_id,NOW+1000))
    else:con.execute('PRAGMA synchronous=OFF')
    with pytest.raises(ValueError):persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=now)
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='intent'
    assert con.execute('SELECT contract_id FROM order_intents').fetchone()[0] is None
    con.close()


@pytest.mark.asyncio
async def test_loss_latched_nao_nega_o_unknown(tmp_path):
    # v22x36s (o dono + decisão registrada item 3): na DEMO NAO ha
    # pausa por limite diario - loss_latched=1 gravado NAO nega a
    # transicao intent->unknown; o fluxo segue normal.
    con,ctx,binding,ref=await reserved(tmp_path)
    con.execute('UPDATE forex_control SET loss_latched=1 WHERE session_id=?',(ctx.control_session_id,))
    assert persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW) is True
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='unknown'
    con.close()


@pytest.mark.asyncio
async def test_pause_pre_gravada_nao_nega_o_unknown(tmp_path):
    # v22x36q (o dono + assistente): na DEMO NAO ha pausa por
    # streak - uma pause_until_ms JA gravada (estado legado) NAO nega a
    # transicao intent->unknown; o fluxo segue normal.
    con,ctx,binding,ref=await reserved(tmp_path)
    con.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=? WHERE session_id=?',(NOW+3600000,ctx.control_session_id))
    assert persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW) is True
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='unknown'
    con.close()


@pytest.mark.asyncio
async def test_receipt_cannot_adopt_plain_intent_or_other_account(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    with pytest.raises(ValueError,match='transition_conflict'):
        persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt(ref))
    persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
    with pytest.raises(ValueError,match='binding_mismatch'):
        persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt('dot-'+'e'*32))
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('unknown',None)
    con.close()


@pytest.mark.asyncio
async def test_receipt_rejects_duplicate_contract_on_another_pair(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
    other=next(s for p,s in ctx.pair_scopes if s!=binding.scope)
    con.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id) VALUES('other',?,2,'fixture',1,?,'bought_unrecorded',804)",(other,NOW))
    with pytest.raises(ValueError,match='duplicate_contract'):
        persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt(ref))
    assert con.execute('SELECT state,contract_id FROM order_intents WHERE idempotency_key=?',(binding.key,)).fetchone()==('unknown',None)
    con.close()


# t1c (decisão registrada): dry-dispatch resolve a reserva SEM ordem.
from engine.application.forex_demo_dispatch_ledger import persist_demo_dry_no_buy


@pytest.mark.asyncio
async def test_dry_no_buy_resolves_and_survives_restart(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    assert persist_demo_dry_no_buy(con,binding=binding,context=ctx,now_ms=NOW) is True
    con.close();con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('resolved_no_buy',None)
    con.close()


@pytest.mark.asyncio
async def test_dry_no_buy_conflicts_after_unknown(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
    with pytest.raises(ValueError,match='dry_requires_exact_intent'):
        persist_demo_dry_no_buy(con,binding=binding,context=ctx,now_ms=NOW)
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('unknown',None)
    con.close()


@pytest.mark.asyncio
async def test_dry_no_buy_cannot_be_applied_twice(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path)
    persist_demo_dry_no_buy(con,binding=binding,context=ctx,now_ms=NOW)
    with pytest.raises(ValueError,match='dry_requires_exact_intent'):
        persist_demo_dry_no_buy(con,binding=binding,context=ctx,now_ms=NOW+1)
    con.close()


@pytest.mark.asyncio
async def test_sessao_acima_do_teto_nao_nega_o_unknown(tmp_path):
    # v22x36w (Driver, revisao do 5ff66709): sessao com perda no teto de
    # US$10 - a reserva aprova (v22x36s) e o UNKNOWN pre-BUY TAMBEM
    # passa; sem o filtro no ledger, forex_session_net_loss_limit /
    # reserved_exposure negavam a transicao intent->unknown.
    from test_forex_intent_exposure import seed as raw_seed
    con,ctx,binding,ref=await reserved(tmp_path)
    raw_seed(con,'prior',scope=ref+':forex:frxEURUSD',state='settled',
             profit='-10',epoch=NOW//1000-60,created=NOW-1000)
    assert persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW) is True
    assert con.execute("SELECT state FROM order_intents WHERE idempotency_key='prior'").fetchone()[0]=='settled'
    assert con.execute("SELECT count(*) FROM order_intents WHERE state='unknown'").fetchone()[0]==1
    con.close()
