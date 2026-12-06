"""Issue #64: final_guard nega o buy (EvidenceBindingError) ANTES de qualquer
frame sair -> a reserva DEVE ir para 'resolved_no_buy' na mesma transacao do
desfecho. Caso real 01/12: ciclo frxEURCAD aprovou FALLBACK_FORCADO, a reserva
foi criada, o guard negou (tokei_blocked) e dispatch_refused NAO resolveu a
reserva -> intent suja -> audit fail-closed derrubou o motor (HALT correto).
"""
import asyncio
import sqlite3
import time
from decimal import Decimal
from pathlib import Path

import pytest

from engine.application.forex_demo_dispatch_kernel import DemoDispatchKernel
from engine.application.forex_demo_dispatch_ledger import (
    ReservedDemoIntent, persist_demo_corte_no_buy)
from engine.application.forex_decision_evidence import EvidenceBindingError
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from engine.risk.forex_persistent_session import load_or_create_risk_context

SYMBOL = 'frxEURCAD'
SCOPE = 'dot-' + 'ab' * 16 + ':forex:' + SYMBOL
FOREX = frozenset({SYMBOL})
EPOCH = 1796132640
_STORAGE = Path(__file__).resolve().parents[1] / 'engine' / 'storage'


def _setup(tmp_path):
    conn = sqlite3.connect(tmp_path / 'omni.sqlite', isolation_level=None)
    conn.executescript((_STORAGE / 'schema.sql').read_text())
    conn.executescript((_STORAGE / 'schema_intents.sql').read_text())
    now_ms = int(time.time() * 1000)
    conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
        " VALUES(?,?,?,'{}','DEMO')", (SYMBOL, EPOCH, 'range'))
    conn.execute(
        "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,"
        "stake,reasons,conta) VALUES(1,'CALL',1,900,1,1,'[]','DEMO')")
    ctx = load_or_create_risk_context(conn, pair_scopes={SYMBOL: SCOPE},
                                      now_ms=now_ms, forex_symbols=FOREX)
    key = SCOPE + ':decision:1'
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state) VALUES(?,?,?,?,?,?,'intent')",
        (key, SCOPE, 1, 'proposal1', 1, now_ms))
    dec = conn.execute(
        "SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,"
        "d.duration_s,d.approved,d.stake FROM decisions d"
        " JOIN signals s ON s.id=d.signal_id WHERE d.id=1").fetchone()
    binding = ReservedDemoIntent(key=key, scope=SCOPE, proposal_id='proposal1',
                                 symbol=SYMBOL, decision_row=tuple(dec),
                                 created_ms=now_ms, stake_usd=Decimal('1'))
    return conn, binding, ctx, now_ms, key


def test_persist_corte_no_buy_resolve_reserva(tmp_path):
    """Transicao do ledger: reserva 'intent' -> 'resolved_no_buy' (sem ordem)."""
    conn, binding, ctx, now_ms, key = _setup(tmp_path)
    assert persist_demo_corte_no_buy(conn, binding=binding, context=ctx,
                                     now_ms=now_ms, forex_symbols=FOREX) is True
    row = conn.execute("SELECT state,contract_id FROM order_intents"
                       " WHERE idempotency_key=?", (key,)).fetchone()
    assert row == ('resolved_no_buy', None), f"estado final errado: {row}"
    conn.close()


def test_kernel_dispatch_refused_resolve_reserva(tmp_path):
    """Caminho do kernel (bug #64): EvidenceBindingError do final_guard com a
    boundary NAO usada tem de resolver a reserva na mesma transacao. Antes da
    correcao a reserva ficava 'intent' (suja) e o audit derrubava o motor."""
    conn, binding, ctx, now_ms, key = _setup(tmp_path)
    boundary = StopWriteBoundary()

    async def guard_refused(*, ws, text, final_guard, persist_unknown):
        raise EvidenceBindingError('tokei_blocked')

    boundary.write_once = guard_refused
    kernel = DemoDispatchKernel(
        conn=conn, binding=binding, context=ctx, risk=None, boundary=boundary,
        ws=object(), evidence_provider=lambda now: {},
        session_guard=lambda: None, utc_ms=lambda: now_ms, request_id=7,
        forex_symbols=FOREX)
    with pytest.raises(EvidenceBindingError):
        asyncio.run(kernel.dispatch_once())
    assert boundary.used is False, "nenhum frame pode ter saido"
    row = conn.execute("SELECT state,contract_id FROM order_intents"
                       " WHERE idempotency_key=?", (key,)).fetchone()
    assert row == ('resolved_no_buy', None), \
        f"reserva deve ir para resolved_no_buy, got {row}"
    conn.close()
