"""Opt-in owner-loop STOP command for a future dedicated DEMO UI/session.

No HTTP endpoint, legacy /stop mutation, server, UI, client or transport wiring.
The caller must dispatch this command onto the SAME owner event loop/thread as
all writes. Remote/multi-process UI routing and authentication are NOT solved.
"""
import asyncio
import json
import sqlite3
import threading
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from engine.risk.forex_control import set_kill
from engine.execution.executor import _tx,require_intent_schema
from engine.risk.forex_streak import _time,_key


class DemoOwnerStop:
    def __init__(self,*,boundary,conn,control_session_id,utc_ms):
        if type(boundary) is not StopWriteBoundary or type(conn) is not sqlite3.Connection or not callable(utc_ms):
            raise ValueError('explicit_stop_owner_boundary_db_clock_required')
        _key(control_session_id,'control_session_id')
        if conn.isolation_level is not None or conn.in_transaction:
            raise ValueError('stop_autocommit_idle_db_required')
        if conn.execute('PRAGMA synchronous').fetchone()[0]!=2:raise ValueError('stop_full_durability_required')
        require_intent_schema(conn)
        row=conn.execute('SELECT kill FROM forex_control WHERE session_id=?',(control_session_id,)).fetchone()
        if row is None or row[0] not in (0,1):raise ValueError('stop_existing_control_required')
        self._thread=threading.get_ident();self._loop=asyncio.get_running_loop()
        self._boundary=boundary;self._conn=conn;self._session=control_session_id;self._clock=utc_ms
        # Never clear a persisted kill when installing the owner callback.
        if row[0]==1:boundary.stop(persist_stop=lambda:None)

    async def __call__(self):
        if threading.get_ident()!=self._thread or asyncio.get_running_loop() is not self._loop:
            raise RuntimeError('stop_requires_same_owner_loop')
        def persist():
            # Executed inside the transport's STOP/write lock after in-memory
            # latch. Failure still blocks local bytes, but must not report ACK.
            now=self._clock();_time(now,'now_ms')
            state=set_kill(self._conn,self._session,now,True)
            row=self._conn.execute('SELECT kill FROM forex_control WHERE session_id=?',(self._session,)).fetchone()
            if state['kill'] is not True or row is None or row[0]!=1:raise RuntimeError('stop_persistence_unconfirmed')
            with _tx(self._conn):
                self._conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',(now,'forex_owner_stop',
                    json.dumps(dict(environment='demo',stopped=True,persistent_kill=True,orders_retracted=False,
                        execution_allowed=False,purchase_allowed=False),sort_keys=True,separators=(',',':'))))
        self._boundary.stop(persist_stop=persist)
        return dict(stopped=True,persistent_kill=True,environment='demo',orders_retracted=False,
            execution_allowed=False,purchase_allowed=False)


def create_demo_stop_command(*,enabled=False,**kwargs):
    if type(enabled) is not bool:raise ValueError('strict_stop_flag_required')
    if not enabled:return None
    return DemoOwnerStop(**kwargs)
