"""Offline persistent controls. Caller supplies isolated DB, not account proof."""
import argparse,json,sqlite3,time
from pathlib import Path
from engine.execution.executor import _tx,require_intent_schema
from engine.risk.forex_streak import _key,_time,_profit

MS_PER_DAY=86_400_000


def install_control(conn,session_id,now_ms):
    _key(session_id,'session_id');_time(now_ms,'now_ms')
    with _tx(conn):
        require_intent_schema(conn)
        conn.execute('CREATE TABLE IF NOT EXISTS forex_control(session_id TEXT PRIMARY KEY,utc_day INTEGER NOT NULL,kill INTEGER NOT NULL CHECK(kill IN(0,1)),loss_latched INTEGER NOT NULL CHECK(loss_latched IN(0,1)))')
        conn.execute('INSERT OR IGNORE INTO forex_control VALUES(?,?,0,0)',(session_id,now_ms//MS_PER_DAY))


def read_control(conn,session_id,now_ms):
    """Caller owns write transaction. UTC rollover clears latch only."""
    _key(session_id,'session_id');_time(now_ms,'now_ms')
    if conn.isolation_level is not None or not conn.in_transaction:raise RuntimeError('caller_transaction_required')
    row=conn.execute('SELECT utc_day,kill,loss_latched FROM forex_control WHERE session_id=?',(session_id,)).fetchone()
    if row is None:raise ValueError('missing_control_state')
    day,kill,latch=row
    if any(type(v) is not int for v in row) or not 0<=day<=2**53//MS_PER_DAY or kill not in (0,1) or latch not in (0,1):raise ValueError('invalid_control_state')
    current=now_ms//MS_PER_DAY
    if current<day:raise ValueError('day_rewind')
    if current>day:
        conn.execute('UPDATE forex_control SET utc_day=?,loss_latched=0 WHERE session_id=?',(current,session_id));day=current;latch=0
    return dict(kill=bool(kill),loss_latched=bool(latch),utc_day=day)


def observe_net(conn,session_id,now_ms,net_pnl_usd,limite_perda_diaria_usd=None):
    amount=_profit(net_pnl_usd)
    limite=None
    if limite_perda_diaria_usd is not None:
        from decimal import Decimal
        if type(limite_perda_diaria_usd) not in (int,float,Decimal):raise ValueError('invalid_limite_perda_diaria_usd')
        try:
            limite=limite_perda_diaria_usd if isinstance(limite_perda_diaria_usd,Decimal) else Decimal(str(limite_perda_diaria_usd))
            if not limite.is_finite() or limite<=0:raise ValueError
        except Exception:raise ValueError('invalid_limite_perda_diaria_usd') from None
    state=read_control(conn,session_id,now_ms)
    if limite is not None and amount<=-limite and not state['loss_latched']:
        conn.execute('UPDATE forex_control SET loss_latched=1 WHERE session_id=?',(session_id,));state['loss_latched']=True
    return state


def set_kill(conn,session_id,now_ms,enabled):
    if type(enabled) is not bool:raise ValueError('invalid_enabled')
    with _tx(conn):
        require_intent_schema(conn)
        state=read_control(conn,session_id,now_ms)
        conn.execute('UPDATE forex_control SET kill=? WHERE session_id=?',(int(enabled),session_id));state['kill']=enabled
        return state


def cli_main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True);parser.add_argument('--session',required=True)
    parser.add_argument('--now-ms',type=int,default=None)
    parser.add_argument('command',choices=('init','kill-on','kill-off','status'))
    args=parser.parse_args();now=args.now_ms if args.now_ms is not None else time.time_ns()//1_000_000
    try:
        uri=Path(args.db).resolve().as_uri()+'?mode=rw'
        conn=sqlite3.connect(uri,uri=True,isolation_level=None,timeout=1)
        try:
            if args.command=='init':install_control(conn,args.session,now)
            elif args.command.startswith('kill-'):set_kill(conn,args.session,now,args.command=='kill-on')
            with _tx(conn):state=read_control(conn,args.session,now)
        finally:conn.close()
        print(json.dumps(state));return 0
    except (ValueError,RuntimeError,sqlite3.Error) as exc:
        print(json.dumps(dict(error=str(exc))));return 1


if __name__=='__main__':raise SystemExit(cli_main())
