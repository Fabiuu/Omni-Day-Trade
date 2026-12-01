import asyncio,sqlite3,threading
import pytest
from engine.application.forex_demo_owner_stop import create_demo_stop_command
from engine.data.deriv_demo_write_boundary import StopWriteBoundary,WriteBoundaryError
from engine.risk.forex_control import set_kill
from test_forex_demo_dispatch_ledger import reserved
from test_deriv_demo_write_boundary import socket,frames
from test_forex_decision_evidence import NOW


def command(conn,ctx,boundary):
    # Ledger fixture intentionally installs only risk/intent tables. UI owner DB also has journal.
    conn.execute('CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,ts INTEGER NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL)')
    return create_demo_stop_command(enabled=True,boundary=boundary,conn=conn,control_session_id=ctx.control_session_id,utc_ms=lambda:NOW)


def test_stop_off_does_not_touch_dependencies_and_strict_boolean():
    assert create_demo_stop_command(conn=object(),boundary=object()) is None
    with pytest.raises(ValueError):create_demo_stop_command(enabled=1)


@pytest.mark.asyncio
async def test_owner_stop_after_await_blocks_actual_frame_and_persists_reopen(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);b=StopWriteBoundary();ws=socket();stop=command(con,ctx,b)
    ready=asyncio.Event()
    async def writer():
        await ready.wait()
        return await b.write_once(ws=ws,text='never',final_guard=lambda:True,persist_unknown=lambda:True)
    task=asyncio.create_task(writer());await asyncio.sleep(0)
    result=await stop();ready.set()
    with pytest.raises(WriteBoundaryError,match='stopped'):await task
    assert result['persistent_kill'] is True and result['purchase_allowed'] is False
    assert ws.transport.sent==[]
    assert con.execute("SELECT count(*) FROM journal WHERE kind='forex_owner_stop'").fetchone()[0]==1
    con.close();con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==1
    con.close()


@pytest.mark.asyncio
async def test_existing_persisted_kill_is_loaded_into_same_write_boundary(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);set_kill(con,ctx.control_session_id,NOW,True)
    b=StopWriteBoundary();ws=socket();stop=command(con,ctx,b)
    with pytest.raises(WriteBoundaryError,match='stopped'):
        await b.write_once(ws=ws,text='never',final_guard=lambda:True,persist_unknown=lambda:True)
    assert ws.transport.sent==[];con.close()


@pytest.mark.asyncio
async def test_persistence_failure_raises_no_ack_but_local_latch_blocks_bytes(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);b=StopWriteBoundary();ws=socket();stop=command(con,ctx,b)
    con.execute('PRAGMA query_only=ON')
    with pytest.raises(sqlite3.Error):await stop()
    with pytest.raises(WriteBoundaryError,match='stopped'):
        await b.write_once(ws=ws,text='never',final_guard=lambda:True,persist_unknown=lambda:True)
    assert ws.transport.sent==[]
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==0
    con.close()


@pytest.mark.asyncio
async def test_stop_after_write_does_not_claim_retraction_and_repeat_stays_stopped(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);b=StopWriteBoundary();ws=socket();stop=command(con,ctx,b)
    assert await b.write_once(ws=ws,text='already-written',final_guard=lambda:True,persist_unknown=lambda:True)=='written_unreconciled'
    result=await stop();again=await stop()
    assert result==again and result['orders_retracted'] is False
    assert len(frames(ws))==1 and len(ws.transport.sent)==1
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==1
    con.close()


@pytest.mark.asyncio
async def test_foreign_loop_refused_no_false_ack_or_sqlite_cross_thread_use(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);b=StopWriteBoundary();stop=command(con,ctx,b)
    def other():
        with pytest.raises(RuntimeError,match='same_owner_loop'):asyncio.run(stop())
    thread=threading.Thread(target=other);thread.start();thread.join(2)
    assert not thread.is_alive()
    assert con.execute('SELECT kill FROM forex_control WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]==0
    assert (await stop())['stopped'] is True;con.close()


@pytest.mark.asyncio
async def test_missing_control_or_non_full_db_refused_without_creating_or_resetting(tmp_path):
    con,ctx,_,_=await reserved(tmp_path);b=StopWriteBoundary()
    con.execute('PRAGMA synchronous=NORMAL')
    with pytest.raises(ValueError,match='full_durability'):command(con,ctx,b)
    con.execute('PRAGMA synchronous=FULL');con.execute('DELETE FROM forex_control')
    with pytest.raises(ValueError,match='existing_control'):command(con,ctx,b)
    assert con.execute('SELECT count(*) FROM forex_control').fetchone()[0]==0
    con.close()
