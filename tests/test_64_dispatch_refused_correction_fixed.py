"""Issue #64: dispatch_refused (final guard nega buy) -> resolved_no_buy.

Reproduz o incidente real frxEURCAD:1796132640:1796132700 com
EvidenceBindingError('tokei_blocked') no bind_dispatch_evidence, agora com a
forma v22w/v22x37 do risk context (dot-32hex real, frxEURCAD declarado no
universo forex_symbols, schema instalado pelo motor, contexto criado
ANTES do intent).

O que cada teste prova:
- test_dispatch_refused_resolved_no_buy: com a forma vigente, o corte sem
  compra resolve a reserva para resolved_no_buy (terminal) na mesma
  transacao duravel.
- test_forma_antiga_recusada: as formas PRE-v22w seguem RECUSADAS
  (fail-closed): dot nao-hex, extra_symbols fora de frozenset e intent
  criado antes do contexto levantam ValueError - nenhuma e aceita
  silenciosamente.
"""
import hashlib
import sqlite3
import tempfile
import time
from decimal import Decimal
from pathlib import Path

import pytest

SYMBOL = 'frxEURCAD'
EPOCH = 1796132640


def _db():
    f = tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False)
    f.close()
    conn = sqlite3.connect(f.name, isolation_level=None)
    return conn, Path(f.name)


def _tabelas_runner(conn):
    conn.execute('CREATE TABLE signals(id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, epoch INTEGER NOT NULL)')
    conn.execute('''CREATE TABLE decisions(id INTEGER PRIMARY KEY,
        signal_id INTEGER NOT NULL, direction TEXT NOT NULL,
        payout INTEGER NOT NULL, duration_s INTEGER NOT NULL,
        approved INTEGER NOT NULL, stake INTEGER NOT NULL)''')


def _scope_real():
    # dot-32hex REAL: a conta verificada e sempre um dot hex de 32 chars
    dot = 'dot-' + hashlib.sha256(b'conta-demo-teste').hexdigest()[:32]
    return f'{dot}:forex:{SYMBOL}'


def test_dispatch_refused_resolved_no_buy():
    from engine.application.forex_demo_dispatch_ledger import (
        ReservedDemoIntent, persist_demo_corte_no_buy)
    from engine.execution.executor import install_intent_schema
    from engine.risk.forex_persistent_session import load_or_create_risk_context

    conn, path = _db()
    try:
        now_ms = int(time.time() * 1000)
        install_intent_schema(conn)
        _tabelas_runner(conn)

        scope = _scope_real()
        pair_scopes = {SYMBOL: scope}
        # v22x37b: frxEURCAD (fora do trio legado) via forex_symbols;
        # v22w: contexto PRIMEIRO, intent depois (ordem vigente)
        fx = frozenset({SYMBOL})
        ctx = load_or_create_risk_context(conn, pair_scopes=pair_scopes,
                                          now_ms=now_ms, forex_symbols=fx)

        conn.execute('INSERT INTO signals VALUES (1, ?, ?)', (SYMBOL, EPOCH))
        conn.execute('INSERT INTO decisions VALUES (1, 1, "CALL", 1, 900, 1, 1)')
        key = f'{scope}:decision:1'
        conn.execute('''INSERT INTO order_intents
            (idempotency_key, scope, decision_id, proposal_id, ask_price,
             created_ms, state)
            VALUES (?, ?, 1, "test_proposal", 1, ?, "intent")''',
                     (key, scope, now_ms))

        row = (1, 1, SYMBOL, EPOCH, 'CALL', 1, 900, 1, 1)
        binding = ReservedDemoIntent(key=key, scope=scope,
                                     proposal_id='test_proposal',
                                     symbol=SYMBOL, decision_row=row,
                                     created_ms=now_ms, stake_usd=Decimal('1'))

        result = persist_demo_corte_no_buy(conn, binding=binding, context=ctx,
                                           now_ms=now_ms, forex_symbols=fx)
        assert result is True, 'persist_demo_corte_no_buy deve retornar True'
        got = conn.execute(
            'SELECT state, contract_id FROM order_intents WHERE idempotency_key=?',
            (key,)).fetchone()
        assert got == ('resolved_no_buy', None), f'got {got}'
    finally:
        conn.close()
        path.unlink()


def test_forma_antiga_recusada():
    """Formas PRE-v22w continuam RECUSADAS (fail-closed), nunca aceitas."""
    from engine.execution.executor import install_intent_schema
    from engine.risk.forex_persistent_session import load_or_create_risk_context

    now_ms = int(time.time() * 1000)

    # 1) dot nao-hex (literal da versao antiga deste teste)
    conn, path = _db()
    try:
        install_intent_schema(conn)
        with pytest.raises(ValueError, match='verified_dot_pair_scopes_required'):
            load_or_create_risk_context(
                conn,
                pair_scopes={SYMBOL: 'dot-abc123def456ghi789jkl012mno345pqr:forex:frxEURCAD'},
                now_ms=now_ms)
    finally:
        conn.close()
        path.unlink()

    # 2) extra_symbols fora de frozenset (forma solta pre-v15)
    conn, path = _db()
    try:
        install_intent_schema(conn)
        legado = 'frxEURUSD'
        scope_legado = _scope_real().replace(SYMBOL, legado)
        with pytest.raises(ValueError, match='verified_dot_pair_scopes_required'):
            load_or_create_risk_context(
                conn, pair_scopes={legado: scope_legado},
                now_ms=now_ms, extra_symbols=['1HZ100V'])
    finally:
        conn.close()
        path.unlink()

    # 3) intent criado ANTES do contexto (ordem antiga): migracao manual
    #    obrigatoria, nunca contexto novo por suposicao
    conn, path = _db()
    try:
        install_intent_schema(conn)
        legado = 'frxEURUSD'
        scope = _scope_real().replace(SYMBOL, legado)
        conn.execute('''INSERT INTO order_intents
            (idempotency_key, scope, decision_id, proposal_id, ask_price,
             created_ms, state)
            VALUES (?, ?, 1, "p", 1, ?, "intent")''',
                     (f'{scope}:decision:1', scope, now_ms))
        with pytest.raises(ValueError,
                           match='existing_intents_require_context_migration'):
            load_or_create_risk_context(
                conn, pair_scopes={legado: scope}, now_ms=now_ms)
    finally:
        conn.close()
        path.unlink()


if __name__ == '__main__':
    test_dispatch_refused_resolved_no_buy()
    test_forma_antiga_recusada()
