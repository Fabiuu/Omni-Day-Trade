"""Offline observer for a canonical F16 settlement in the caller's transaction.

Does not write F16/orders or verify broker/account authority. Future execution
hook must call this before committing its own settlement, not after it.
"""
import re
from decimal import Decimal
from engine.risk.forex_control import observe_net,MS_PER_DAY
from engine.risk.forex_streak import record_settlement_in_tx,_key,_time,_profit,VALID_SYMBOLS


def observe_forex_settlement_in_tx(conn,risk,*,control_session_id,pair_scopes,
        session_start_ms,day_start_ms,symbol,idempotency_key,contract_id,digest,observed_ms,
        extra_symbols=None,forex_symbols=None):
    if conn.isolation_level is not None or not conn.in_transaction:
        raise RuntimeError('caller_transaction_required')
    _key(control_session_id,'control_session_id');_key(idempotency_key,'idempotency_key');_time(observed_ms,'observed_ms')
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
    if type(contract_id) is not int or not 0<contract_id<=2**53:raise ValueError('invalid_contract_id')
    if type(digest) is not str or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('invalid_digest')
    # Existing projection validates schema, all three scopes and settlement fields.
    exposure=risk.forex_intent_exposure(conn,pair_scopes=pair_scopes,
        session_start_ms=session_start_ms,day_start_ms=day_start_ms,
        extra_symbols=extra_symbols,forex_symbols=forex_symbols,
        stake_usd=risk.forex_cfg.stake_usd)
    row=conn.execute('SELECT scope,state,contract_id,created_ms,settle_profit,settle_epoch,settle_digest FROM order_intents WHERE idempotency_key=?',(idempotency_key,)).fetchone()
    if row is None:raise ValueError('missing_settlement')
    scope,state,cid,created,profit,epoch,evidence=row
    if scope!=pair_scopes[symbol] or state!='settled' or cid!=contract_id or evidence!=digest:
        raise ValueError('settlement_binding_mismatch')
    if type(profit) is not str or type(epoch) is not int or epoch<=0 or epoch*1000>2**53:
        raise ValueError('invalid_settlement')
    amount=_profit(Decimal(profit));settled_ms=epoch*1000
    if created<session_start_ms or settled_ms<max(session_start_ms,created) or observed_ms<max(created,settled_ms):
        raise ValueError('settlement_window_mismatch')
    if day_start_ms!=observed_ms//MS_PER_DAY*MS_PER_DAY or settled_ms//MS_PER_DAY!=observed_ms//MS_PER_DAY:
        raise ValueError('late_cross_day_settlement')
    # No intermediate commit. Any downstream error must roll back the caller.
    ctrl=observe_net(conn,control_session_id,observed_ms,Decimal(exposure['net_pnl_usd']),
        limite_perda_diaria_usd=risk.forex_cfg.limite_perda_diaria_usd)
    streak=record_settlement_in_tx(conn,session_id=control_session_id,event_id=idempotency_key,
        symbol=symbol,settled_ms=settled_ms,profit=amount,extra_symbols=extra_symbols,
        forex_symbols=forex_symbols)
    return dict(net_pnl_usd=exposure['net_pnl_usd'],control=ctrl,streak=streak)
