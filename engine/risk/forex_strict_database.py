"""Explicit new DEMO risk DB provisioning and strict restart, no host wiring.

The integrator MUST persist the returned receipt independently of this database
and provide it at restart. Keeping both together does not protect against total
loss/replacement. This is identity matching, not backup rollback protection,
account authentication, a buy grant or secret storage. Legacy API unchanged.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import re
import sqlite3
import uuid
from engine.execution.executor import install_intent_schema,require_intent_schema,_tx
from engine.ops.linkguard import is_link
from engine.risk.forex_persistent_session import PersistentRiskContext,load_or_create_risk_context,require_risk_context_in_tx
from engine.risk.forex_streak import _state,_time,VALID_SYMBOLS
from engine.risk.forex_control import MS_PER_DAY


@dataclass(frozen=True)
class RiskProvisionReceipt:
    database_id: str
    context: PersistentRiskContext


_ID_DDL='CREATE TABLE forex_strict_database (singleton INTEGER PRIMARY KEY CHECK(singleton=1),database_id TEXT NOT NULL UNIQUE)'


def _open_existing(path):
    path=Path(path)
    if is_link(path) or not path.is_file():raise ValueError('risk_database_missing_or_symlink_manual_review')
    conn=sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,isolation_level=None,timeout=1)
    conn.execute('PRAGMA synchronous=FULL')
    if conn.execute('PRAGMA synchronous').fetchone()!=(2,):
        conn.close();raise RuntimeError('strict_full_durability_required')
    return conn


def provision_demo_risk_database(*,path,pair_scopes,now_ms):
    """Explicit one-time new file only. Failure leaves a file requiring review.

    Returns a non-secret receipt, never persists that receipt outside the DB.
    Never adopt, repair or delete an existing file, even an empty one.
    """
    _time(now_ms,'now_ms')
    path=Path(path)
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    os.close(fd)
    conn=_open_existing(path)
    try:
        install_intent_schema(conn)
        ctx=load_or_create_risk_context(conn,pair_scopes=pair_scopes,now_ms=now_ms)
        identity=uuid.uuid4().hex
        with _tx(conn):
            conn.execute(_ID_DDL)
            conn.execute('INSERT INTO forex_strict_database VALUES(1,?)',(identity,))
        receipt=RiskProvisionReceipt(identity,ctx)
    finally:conn.close()
    # Verify using the exact same strict restart path. No repair on failure.
    restored=open_demo_risk_database(path=path,receipt=receipt,pair_scopes=pair_scopes,now_ms=now_ms)
    restored.close()
    return receipt


def open_demo_risk_database(*,path,receipt,pair_scopes,now_ms):
    """Strict restore, mode=rw. No DDL, initializers, rollover or resets.

    Receipt must come from an independently retained trusted provisioning
    record, not be re-created from the DB being checked. Restore of an older
    valid snapshot with the same identity is not detected by this boundary.
    Caller owns closing returned connection. Any failed check closes it.
    """
    _time(now_ms,'now_ms')
    if (type(receipt) is not RiskProvisionReceipt or type(receipt.database_id) is not str
            or re.fullmatch('[0-9a-f]{32}',receipt.database_id) is None
            or type(receipt.context) is not PersistentRiskContext
            or type(pair_scopes) is not dict or set(pair_scopes)!=set(VALID_SYMBOLS)):
        raise ValueError('external_risk_provision_receipt_required')
    conn=_open_existing(path)
    try:
        if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('risk_database_integrity_failed')
        with _tx(conn):
            require_intent_schema(conn)
            if conn.execute('SELECT singleton,database_id FROM forex_strict_database').fetchall()!=[(1,receipt.database_id)]:
                raise ValueError('risk_database_identity_changed_manual_review')
            ctx=receipt.context
            require_risk_context_in_tx(conn,ctx,pair_scopes=pair_scopes,session_start_ms=ctx.session_start_ms,control_session_id=ctx.control_session_id)
            if (type(ctx.session_start_ms) is not int or not 0<ctx.session_start_ms<=now_ms
                    or conn.execute('SELECT count(*) FROM forex_risk_sessions').fetchone()!=(1,)
                    or conn.execute('SELECT count(*) FROM forex_risk_ready').fetchone()!=(1,)):
                raise ValueError('strict_risk_context_conflict')
            controls=conn.execute('SELECT session_id,utc_day,kill,loss_latched FROM forex_control').fetchall()
            if (len(controls)!=1 or controls[0][0]!=ctx.control_session_id
                    or any(type(v) is not int for v in controls[0][1:])
                    or not ctx.session_start_ms//MS_PER_DAY<=controls[0][1]<=now_ms//MS_PER_DAY
                    or controls[0][2] not in (0,1) or controls[0][3] not in (0,1)):
                raise ValueError('strict_risk_control_missing_or_invalid')
            if conn.execute('SELECT session_id FROM forex_streak_state').fetchall()!=[(ctx.control_session_id,)]:
                raise ValueError('strict_risk_streak_missing_or_invalid')
            _state(conn,ctx.control_session_id)
            last=conn.execute('SELECT max(settled_ms) FROM forex_streak_events WHERE session_id=?',(ctx.control_session_id,)).fetchone()[0]
            if last is not None and (type(last) is not int or last>now_ms):raise ValueError('strict_risk_clock_rewind')
        return conn
    except BaseException:
        conn.close();raise
