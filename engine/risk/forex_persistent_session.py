"""Explicit isolated-DB startup binding. No client/auth/order/automatic restart.

Preserves the first risk window and control identity per verified account scopes.
Caller must obtain scopes from the Session's verified HMAC boundary, not labels.
"""
from dataclasses import dataclass
import hashlib
import json
import re
from engine.execution.executor import _tx,require_intent_schema
from engine.risk.forex_control import install_control
from engine.risk.forex_streak import install_streak,VALID_SYMBOLS,_time


@dataclass(frozen=True)
class PersistentRiskContext:
    control_session_id: str
    session_start_ms: int
    pair_scopes: tuple


DDL='''CREATE TABLE IF NOT EXISTS forex_risk_sessions(
    account_binding TEXT PRIMARY KEY,
    control_session_id TEXT NOT NULL UNIQUE,
    session_start_ms INTEGER NOT NULL,
    pair_scopes_json TEXT NOT NULL)'''


def load_or_create_risk_context(conn,*,pair_scopes,now_ms,extra_symbols=None,forex_symbols=None):
    """Explicit startup only, autocommit isolated database. Never reset controls.

    Existing unresolved/settled intents without this context require manual
    migration, not a guessed new session that hides previous losses.

    Opt-in Driver v15 (ensaios em sintetico 24/7): extra_symbols ADITIVO
    aceita escopos 'conta:synthetic_index:<simbolo>' com os MESMOS controles
    (conta dot-32hex verificada, conta unica, binding canonico, IN dinamico
    com cardinalidade exata). Default None: namespace :forex: puro.
    v22w (decisão registrada, via main): o escopo do risk context e o universo
    que o seletor REALMENTE carregou - subconjunto NAO-VAZIO de
    VALID_SYMBOLS (antes: conjunto completo exato). Par candidato ausente
    que nao e o operado segue com aviso no caller; o operado ausente
    continua bloqueando (o par da decisao esta sempre no universo).
    Conta unica, escopo bem-formado e binding canonico inalterados.
    """
    _time(now_ms,'now_ms')
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS
                    and re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is not None
                    for s in extra_symbols))):
        raise ValueError('verified_dot_pair_scopes_required')
    # v22x37b (fix B complemento): forex_symbols ADITIVO (universo 25,
    # namespace frx, disjunto de VALID_SYMBOLS); default None = legado
    # byte-identico. Escopo frx segue ':forex:' (NUNCA sintetico).
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS
                    and re.fullmatch(r'frx[A-Za-z0-9_]{1,29}',s) is not None
                    for s in forex_symbols))):
        raise ValueError('verified_dot_pair_scopes_required')
    _fx = frozenset() if forex_symbols is None else forex_symbols
    _ex = frozenset() if extra_symbols is None else extra_symbols
    # v22w (decisão registrada): subconjunto nao-vazio de VALID_SYMBOLS;
    # cada escopo segue 'conta:forex:par' bem-formado; conta unica e
    # as demais checagens (binding, sessao, latch) ficam intactas.
    allowed = set(VALID_SYMBOLS) | set(_ex) | set(_fx)
    if (type(pair_scopes) is not dict or not pair_scopes
            or not set(pair_scopes) <= allowed
            or any(type(v) is not str or re.fullmatch(
                r'dot-[0-9a-f]{32}:' + ('forex' if sym in VALID_SYMBOLS or sym in _fx else 'synthetic_index') + ':' + sym,
                v) is None for sym, v in pair_scopes.items())):
        raise ValueError('verified_dot_pair_scopes_required')
    account={v.split(':')[0] for v in pair_scopes.values()}
    if len(account)!=1:raise ValueError('mixed_account_scopes')
    scope_values=tuple(pair_scopes.values())
    scope_in='IN ('+','.join('?'*len(scope_values))+')'
    canonical=json.dumps(pair_scopes,sort_keys=True,separators=(',',':'))
    binding=hashlib.sha256(canonical.encode()).hexdigest()
    sid='forex-'+binding
    if conn.isolation_level is not None or conn.in_transaction:
        raise RuntimeError('isolated_autocommit_startup_required')
    conn.execute('PRAGMA synchronous=FULL')
    if conn.execute('PRAGMA synchronous').fetchone()[0]!=2:
        raise RuntimeError('full_durability_required')
    with _tx(conn):
        require_intent_schema(conn)
        conn.execute(DDL)
        conn.execute('CREATE TABLE IF NOT EXISTS forex_risk_ready(account_binding TEXT PRIMARY KEY)')
        ready=conn.execute('SELECT 1 FROM forex_risk_ready WHERE account_binding=?',(binding,)).fetchone() is not None
        row=conn.execute('SELECT control_session_id,session_start_ms,pair_scopes_json FROM forex_risk_sessions WHERE account_binding=?',(binding,)).fetchone()
        if conn.execute('SELECT 1 FROM forex_risk_sessions WHERE account_binding<>? LIMIT 1',(binding,)).fetchone() is not None:
            raise ValueError('isolated_account_binding_changed_manual_review')
        if row is None:
            if ready:raise ValueError('persistent_risk_context_missing_manual_review')
            old=conn.execute('SELECT 1 FROM order_intents WHERE scope '+scope_in+' LIMIT 1',scope_values).fetchone()
            if old is not None:raise ValueError('existing_intents_require_context_migration')
            row=(sid,now_ms,canonical)
            conn.execute('INSERT INTO forex_risk_sessions VALUES(?,?,?,?)',(binding,*row))
        if (row[0]!=sid or type(row[1]) is not int or not 0<row[1]<=now_ms
                or row[2]!=canonical):
            raise ValueError('persistent_risk_context_conflict')
        if tuple(conn.execute('SELECT control_session_id,session_start_ms,pair_scopes_json FROM forex_risk_sessions WHERE account_binding=?',(binding,)).fetchone())!=tuple(row):
            raise RuntimeError('risk_context_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
        raise RuntimeError('risk_context_integrity_failed')
    if ready:
        with _tx(conn):
            control=conn.execute('SELECT utc_day,kill,loss_latched FROM forex_control WHERE session_id=?',(sid,)).fetchone()
            streak=conn.execute('SELECT streak,pause_until_ms FROM forex_streak_state WHERE session_id=?',(sid,)).fetchone()
            if control is None or streak is None:
                raise ValueError('persistent_risk_state_missing_manual_review')
        return PersistentRiskContext(sid,row[1],tuple(sorted(pair_scopes.items())))
    with _tx(conn):
        if conn.execute('SELECT 1 FROM order_intents WHERE scope '+scope_in+' LIMIT 1',scope_values).fetchone() is not None:
            raise ValueError('incomplete_risk_startup_with_intents_manual_review')
    # Both initializers INSERT OR IGNORE and never clear kill/latch/streak/pause.
    # If startup was interrupted, these steps resume using the original window.
    install_control(conn,sid,row[1])
    install_streak(conn,sid)
    with _tx(conn):
        conn.execute('INSERT OR IGNORE INTO forex_risk_ready VALUES(?)',(binding,))
    return PersistentRiskContext(sid,row[1],tuple(sorted(pair_scopes.items())))


def require_risk_context_in_tx(conn,context,*,pair_scopes,session_start_ms,control_session_id):
    """Exact persisted risk window check inside the actual reservation write lock."""
    if not conn.in_transaction or conn.isolation_level is not None:
        raise RuntimeError('caller_transaction_required')
    if (type(context) is not PersistentRiskContext or type(pair_scopes) is not dict
            or context.pair_scopes!=tuple(sorted(pair_scopes.items()))
            or context.session_start_ms!=session_start_ms
            or context.control_session_id!=control_session_id):
        raise ValueError('persistent_risk_context_binding_mismatch')
    canonical=json.dumps(pair_scopes,sort_keys=True,separators=(',',':'))
    binding=hashlib.sha256(canonical.encode()).hexdigest()
    rows=conn.execute('SELECT control_session_id,session_start_ms,pair_scopes_json FROM forex_risk_sessions WHERE account_binding=?',(binding,)).fetchall()
    if (rows!=[(control_session_id,session_start_ms,canonical)]
            or control_session_id!='forex-'+binding
            or conn.execute('SELECT 1 FROM forex_risk_ready WHERE account_binding=?',(binding,)).fetchone() is None):
        raise ValueError('persistent_risk_context_changed_before_reservation')
