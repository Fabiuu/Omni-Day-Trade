"""Composed local proofs: actual 17.4 frame bytes + temporary F16 database.
No broker, auth, live sources, UI or account authority; all input is fixture.
"""
import asyncio
import json
import pytest
from engine.data.deriv_demo_write_boundary import StopWriteBoundary,WriteBoundaryError
from engine.application.forex_demo_dispatch_ledger import persist_demo_unknown,persist_demo_buy_receipt
from engine.risk.forex_control import set_kill,read_control
from engine.execution.executor import _tx
from test_forex_demo_dispatch_ledger import reserved,receipt
from test_deriv_demo_write_boundary import socket,frames
from test_forex_session_net_risk import risk
from test_forex_decision_evidence import NOW


@pytest.mark.asyncio
@pytest.mark.parametrize('stop_at',['before','after_unknown','after_write'])
async def test_composed_stop_unknown_and_real_frame_order(tmp_path,stop_at):
    con,ctx,binding,ref=await reserved(tmp_path);ws=socket();boundary=StopWriteBoundary();events=[]
    def stop():
        boundary.stop(persist_stop=lambda:set_kill(con,ctx.control_session_id,NOW,True))
        events.append('stop_ack')
    def final():
        with _tx(con):state=read_control(con,ctx.control_session_id,NOW)
        return not state['kill']
    def unknown():
        assert ws.transport.sent==[]
        assert persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
        events.append('unknown_committed')
        if stop_at=='after_unknown':stop()
        return True
    if stop_at=='before':stop()
    payload=json.dumps(dict(buy='fixture-proposal',price=1,req_id=7))
    if stop_at=='after_write':
        assert await boundary.write_once(ws=ws,text=payload,final_guard=final,persist_unknown=unknown)=='written_unreconciled'
        stop()
        assert len(ws.transport.sent)==1 and json.loads(frames(ws)[0].data)==dict(buy='fixture-proposal',price=1,req_id=7)
        assert events==['unknown_committed','stop_ack']
        # STOP must not prevent saving the already-returned receipt.
        assert persist_demo_buy_receipt(con,binding=binding,context=ctx,receipt=receipt(ref))
        expected=('bought_unrecorded',804)
    else:
        with pytest.raises(WriteBoundaryError):
            await boundary.write_once(ws=ws,text=payload,final_guard=final,persist_unknown=unknown)
        assert ws.transport.sent==[]
        expected=('intent',None) if stop_at=='before' else ('unknown',None)
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==expected
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==1
    con.close()


@pytest.mark.asyncio
async def test_composed_drain_cancel_leaves_unknown_across_reopen(tmp_path):
    import sqlite3
    con,ctx,binding,ref=await reserved(tmp_path);ws=socket();ws.paused=True;boundary=StopWriteBoundary()
    task=asyncio.create_task(boundary.write_once(ws=ws,text='fixture-one',final_guard=lambda:True,
        persist_unknown=lambda:persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)))
    await asyncio.sleep(0);assert len(ws.transport.sent)==1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    con.close();con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('unknown',None)
    with pytest.raises(ValueError,match='fresh_exact_intent'):
        persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW+1)
    assert len(ws.transport.sent)==1
    con.close()


@pytest.mark.asyncio
async def test_composed_database_write_failure_sends_zero_bytes(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path);ws=socket();boundary=StopWriteBoundary()
    con.execute('PRAGMA query_only=ON')
    with pytest.raises(Exception):
        await boundary.write_once(ws=ws,text='fixture-never',final_guard=lambda:True,
            persist_unknown=lambda:persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW))
    assert ws.transport.sent==[] and con.execute('SELECT state FROM order_intents').fetchone()[0]=='intent'
    con.close()


@pytest.mark.asyncio
async def test_composed_other_risk_kill_during_persistence_prevents_write(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path);ws=socket();boundary=StopWriteBoundary()
    def final():
        with _tx(con):return not read_control(con,ctx.control_session_id,NOW)['kill']
    def unknown():
        result=persist_demo_unknown(con,binding=binding,context=ctx,risk=risk(),now_ms=NOW)
        set_kill(con,ctx.control_session_id,NOW,True)
        return result
    with pytest.raises(WriteBoundaryError,match='guard_denied_after_persistence'):
        await boundary.write_once(ws=ws,text='fixture-never',final_guard=final,persist_unknown=unknown)
    assert ws.transport.sent==[] and con.execute('SELECT state FROM order_intents').fetchone()[0]=='unknown'
    con.close()
