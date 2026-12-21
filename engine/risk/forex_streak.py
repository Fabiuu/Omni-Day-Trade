"""Offline observed-settlement order, not broker order or account authority.

Equal timestamps follow persisted arrival ordinal. Out-of-order
settlements are accepted and the streak is recomputed chronologically.
Not connected to execution or reservations. Setup is explicit and separate.
"""
import re
from decimal import Decimal
from engine.execution.executor import _tx, require_intent_schema
from engine.risk.manager import RiskLimits

VALID_SYMBOLS=('frxEURUSD','frxGBPUSD','frxUSDJPY')
PAUSE_MS=3_600_000
DEFAULT_MAX_CONSECUTIVE=RiskLimits().max_consecutive_losses


def _key(value,name):
    if type(value) is not str or not value or len(value)>128 or value!=value.strip() or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError('invalid_'+name)


def _time(value,name):
    if type(value) is not int or not 0<value<=2**53:raise ValueError('invalid_'+name)


def _profit(value):
    if type(value) not in (Decimal,int,float):raise ValueError('invalid_profit')
    try:d=Decimal(str(value))
    except Exception:raise ValueError('invalid_profit') from None
    if not d.is_finite() or d.copy_abs()>10**9:raise ValueError('invalid_profit')
    return d


def install_streak(conn,session_id):
    _key(session_id,'session_id')
    with _tx(conn):
        require_intent_schema(conn)
        conn.execute('CREATE TABLE IF NOT EXISTS forex_streak_state(session_id TEXT PRIMARY KEY,streak INTEGER NOT NULL CHECK(streak>=0),pause_until_ms INTEGER NOT NULL CHECK(pause_until_ms>=0))')
        conn.execute('CREATE TABLE IF NOT EXISTS forex_streak_events(session_id TEXT NOT NULL,event_id TEXT NOT NULL,symbol TEXT NOT NULL,settled_ms INTEGER NOT NULL,profit TEXT NOT NULL,ordinal INTEGER NOT NULL,PRIMARY KEY(session_id,event_id),UNIQUE(session_id,ordinal))')
        conn.execute('INSERT OR IGNORE INTO forex_streak_state VALUES(?,0,0)',(session_id,))


def _state(conn,session_id):
    row=conn.execute('SELECT streak,pause_until_ms FROM forex_streak_state WHERE session_id=?',(session_id,)).fetchone()
    if row is None:raise ValueError('missing_streak_state')
    if any(type(v) is not int or v<0 for v in row) or row[1]>2**53+PAUSE_MS:raise ValueError('invalid_streak_state')
    return row


def record_settlement(conn,*,session_id,event_id,symbol,settled_ms,profit,extra_symbols=None,forex_symbols=None):
    """Atomic append in observed order. Replay never changes state.

    forex_symbols aditivo (issue 8: universo de 25); default None
    mantem os majors fail-closed, como no _in_tx.
    """
    with _tx(conn):
        return record_settlement_in_tx(conn,session_id=session_id,event_id=event_id,symbol=symbol,settled_ms=settled_ms,profit=profit,extra_symbols=extra_symbols,forex_symbols=forex_symbols)


def record_settlement_in_tx(conn,*,session_id,event_id,symbol,settled_ms,profit,extra_symbols=None,forex_symbols=None):
    """Core mutation logic. Caller MUST have started BEGIN IMMEDIATE on a connection
    with isolation_level=None. No commit/rollback/DDL here. Validates state, then mutates."""
    if conn.isolation_level is not None:
        raise RuntimeError('record_settlement_in_tx requires autocommit connection (isolation_level=None)')
    if not conn.in_transaction:
        raise RuntimeError('record_settlement_in_tx requires active transaction (caller must BEGIN IMMEDIATE)')
    _key(session_id,'session_id');_key(event_id,'event_id');_time(settled_ms,'settled_ms')
    # Opt-in Driver v15 (ensaios em sintetico 24/7): extra_symbols ADITIVO;
    # default None mantem VALID_SYMBOLS forex exato (fail-closed).
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS
                    and re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is not None
                    for s in extra_symbols))):raise ValueError('invalid_symbol')
    # v22x37b: forex_symbols ADITIVO (universo 25, namespace frx
    # disjunto das majors); default None = legado fail-closed.
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS
                    and re.fullmatch(r'frx[A-Za-z0-9_]{1,29}',s) is not None
                    for s in forex_symbols))):raise ValueError('invalid_symbol')
    if (type(symbol) is not str
            or (symbol not in VALID_SYMBOLS
                and not (type(extra_symbols) is frozenset
                         and symbol in extra_symbols)
                and not (type(forex_symbols) is frozenset
                         and symbol in forex_symbols))):raise ValueError('invalid_symbol')
    amount=_profit(profit)
    require_intent_schema(conn)
    streak,pause=_state(conn,session_id)
    old=conn.execute('SELECT symbol,settled_ms,profit FROM forex_streak_events WHERE session_id=? AND event_id=?',(session_id,event_id)).fetchone()
    if old:
        if old[:2]!=(symbol,settled_ms) or _profit(Decimal(old[2]))!=amount:raise ValueError('event_mismatch')
        return dict(streak=streak,pause_until_ms=pause)
    last=conn.execute('SELECT settled_ms,ordinal FROM forex_streak_events WHERE session_id=? ORDER BY ordinal DESC LIMIT 1',(session_id,)).fetchone()
    # Liquidacao fora de ordem (reconciliacao tardia de contrato antigo
    # apos evento mais novo ja gravado) NAO pode rejeitar: a rejeicao
    # deterministica travava o startup-drain para sempre e o contrato
    # nunca liquidava no banco local. Aceita e recomputa a streak na
    # ordem cronologica de settled_ms (ordinal desempata), abaixo.
    # v22x36q (o dono + decisão registrada): na DEMO NAO ha pausa
    # automatica por sequencia de perdas - a streak segue contando para
    # estatistica, mas pause_until_ms NUNCA e armado (uma pausa ja
    # gravada fica inerte: a reserva nao a aplica - ver manager.py).
    # So o STOP/PARAR TUDO do dono para.
    conn.execute('INSERT INTO forex_streak_events VALUES(?,?,?,?,?,?)',(session_id,event_id,symbol,settled_ms,str(amount),last[1]+1 if last else 1))
    # Recomputo cronologico completo: identico ao incremental quando os
    # eventos chegam em ordem; correto quando um evento antigo entra
    # depois de um mais novo. Reset pos-pausa historico preservado.
    streak=0;prev_ms=None
    for ev_ms,ev_profit in conn.execute(
            'SELECT settled_ms,profit FROM forex_streak_events'
            ' WHERE session_id=? ORDER BY settled_ms,ordinal',(session_id,)):
        if pause and ev_ms>=pause and (prev_ms is None or prev_ms<pause):
            streak=0
        ev_amount=_profit(Decimal(ev_profit))
        if ev_amount<0:streak+=1
        elif ev_amount>0:streak=0
        prev_ms=ev_ms
    conn.execute('UPDATE forex_streak_state SET streak=?,pause_until_ms=? WHERE session_id=?',(streak,pause,session_id))
    return dict(streak=streak,pause_until_ms=pause)


def read_streak(conn,session_id,now_ms):
    _key(session_id,'session_id');_time(now_ms,'now_ms')
    with _tx(conn):
        require_intent_schema(conn)
        streak,pause=_state(conn,session_id)
        last=conn.execute('SELECT max(settled_ms) FROM forex_streak_events WHERE session_id=?',(session_id,)).fetchone()[0]
        if last is not None and now_ms<last:raise ValueError('clock_before_settlement')
        return dict(streak=streak,pause_until_ms=pause,paused=now_ms<pause)
