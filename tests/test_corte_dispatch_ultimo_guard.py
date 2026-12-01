"""Corte da variante no ULTIMO guard da boundary (kernel, opt-in
corte_ms) + resolucao da reserva sem compra, ponta a ponta com reserva
real, boundary real e relogio falso. Sem corte_ms = legado."""
import sqlite3

import pytest

from engine.application.forex_demo_dispatch_kernel import (
    create_demo_dispatch_kernel)
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from scripts import aceite_1_live_demo as R
from test_deriv_demo_write_boundary import frames, socket
from test_forex_decision_evidence import NOW, fixture
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk


async def _mk(tmp_path, clock, corte_ms):
    con, ctx, binding, ref = await reserved(tmp_path)
    ws = socket()
    args = fixture()
    args.pop('conn').close()
    args['entry_ms'] = NOW
    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=StopWriteBoundary(), ws=ws,
        evidence_provider=lambda *_a: args,
        session_guard=lambda ref, ws: True, utc_ms=clock, request_id=7,
        corte_ms=corte_ms)
    return con, ctx, binding, ws, kernel


def _estados(con):
    return con.execute('SELECT state FROM order_intents').fetchall()


@pytest.mark.asyncio
async def test_corte_no_primeiro_guard_resolve_reserva_sem_compra(tmp_path):
    # relogio == corte (01:00:00): bloqueia; 0 frame; reserva resolvida.
    con, ctx, binding, ws, kernel = await _mk(tmp_path, lambda: NOW, NOW)
    assert _estados(con) == [('intent',)]
    with pytest.raises(ValueError, match='dispatch_corte_atingido'):
        await kernel.dispatch_once()
    assert kernel.dispatch_state == 'refused_pre_send'
    assert ws.transport.sent == []
    ok = R._resolve_corte_sem_compra(
        con, binding=binding, ctx=ctx, now_ms=NOW, extra_syms=None,
        forex_syms=None)
    assert ok is True
    assert _estados(con) == [('resolved_no_buy',)]
    pend = con.execute(
        "SELECT COUNT(*) FROM order_intents WHERE state NOT IN"
        " ('settled','resolved_no_buy','no_signal')").fetchone()[0]
    assert pend == 0
    tabs = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if 'forex_demo_terminal_outbox' in tabs:
        assert con.execute(
            'SELECT COUNT(*) FROM forex_demo_terminal_outbox'
        ).fetchone()[0] == 0
    con.close()


@pytest.mark.asyncio
async def test_um_ms_antes_do_corte_a_compra_sai(tmp_path):
    # relogio em corte-6 s: passa o 1o guard (corte - 5 s) e o final.
    con, ctx, binding, ws, kernel = await _mk(tmp_path, lambda: NOW,
                                              NOW + 6000)
    r = await kernel.dispatch_once()
    assert r['status'] == 'written_unknown_awaiting_receipt'
    assert len(frames(ws)) == 1
    con.close()


@pytest.mark.asyncio
async def test_sem_corte_ms_e_legado(tmp_path):
    con, ctx, binding, ws, kernel = await _mk(tmp_path, lambda: NOW, None)
    r = await kernel.dispatch_once()
    assert r['status'] == 'written_unknown_awaiting_receipt'
    con.close()


@pytest.mark.asyncio
async def test_corte_cruza_entre_guard_e_escrita_nao_escreve(tmp_path):
    # 1a leitura (guard 1) NOW; 2a (persist unknown) NOW; 3a (final
    # guard apos persistir) ja passou do corte: 0 frame; unknown fica
    # persistido (nunca alega no-buy) e vira revisao manual.
    # persistencia lenta simulada (> 5 s): 1o guard em corte-6 s passa,
    # o relogio do persist_unknown e do guard final ja passou do corte.
    seq = iter([NOW, NOW, NOW + 6001, NOW + 6001, NOW + 6001])
    con, ctx, binding, ws, kernel = await _mk(
        tmp_path, lambda: next(seq), NOW + 6000)
    with pytest.raises(Exception):
        await kernel.dispatch_once()
    assert ws.transport.sent == []
    assert kernel.dispatch_state == 'attempted_unknown'
    assert _estados(con) == [('unknown',)]
    con.close()


def test_corte_ms_invalido_recusa_e_helper_ms():
    assert R._corte_dispatch_ms(None) is None
    assert R._corte_dispatch_ms(1.5) == 1500
    assert R._corte_dispatch_ms(-1.0) == 1


def test_resolucao_falha_devolve_false(tmp_path):
    def quebra(*_a, **_k):
        raise ValueError('x')
    assert R._resolve_corte_sem_compra(
        None, binding=None, ctx=None, now_ms=1, extra_syms=None,
        forex_syms=None, resolve=quebra) is False


@pytest.mark.asyncio
async def test_margem_1o_guard_corte_menos_5s_bloqueia_e_resolve(tmp_path):
    from engine.application.forex_demo_dispatch_kernel import (
        MARGEM_CORTE_1O_GUARD_MS)
    assert MARGEM_CORTE_1O_GUARD_MS == 5000
    # relogio em corte-5 s: bloqueia no 1o guard, sem unknown
    con, ctx, binding, ws, kernel = await _mk(tmp_path, lambda: NOW,
                                              NOW + 5000)
    with pytest.raises(ValueError, match='dispatch_corte_atingido'):
        await kernel.dispatch_once()
    assert kernel.dispatch_state == 'refused_pre_send'
    assert ws.transport.sent == []
    assert R._resolve_corte_sem_compra(
        con, binding=binding, ctx=ctx, now_ms=NOW, extra_syms=None,
        forex_syms=None) is True
    assert _estados(con) == [('resolved_no_buy',)]
    con.close()


def test_runner_primeiro_guard_usa_corte_menos_margem():
    assert R._corte_primeiro_guard_s(None) is None
    assert R._corte_primeiro_guard_s(1000.0) == 995.0
    c = R._corte_primeiro_guard_s(1000.0)
    assert R._corte_dispatch_passou(994.0, c) is False   # corte-6 s
    assert R._corte_dispatch_passou(995.0, c) is True    # corte-5 s


@pytest.mark.asyncio
async def test_corte_menos_5_001_s_passa_no_1o_guard(tmp_path):
    # relogio em corte-5,001 s: 1 ms antes do limite do 1o guard, passa.
    con, ctx, binding, ws, kernel = await _mk(tmp_path, lambda: NOW,
                                              NOW + 5001)
    r = await kernel.dispatch_once()
    assert r['status'] == 'written_unknown_awaiting_receipt'
    assert len(frames(ws)) == 1
    con.close()


def test_runner_borda_5_000_bloqueia_5_001_passa():
    c = R._corte_primeiro_guard_s(1000.0)
    assert R._corte_dispatch_passou(1000.0 - 5.001, c) is False
    assert R._corte_dispatch_passou(1000.0 - 5.0, c) is True
