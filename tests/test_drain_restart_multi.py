"""Restart com contratos em aberto (assistente item 2): o drain de
boot reconcilia TODOS os bought_unrecorded - inclusive o que VENCEU com o
motor fora - sem duplicar resultado; uma 2a subida nao reprocessa nada.
Fixtures do harness test_aceite1_fixes_driver.py (padrao importlib do repo).
"""
import importlib.util
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_FX = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FX)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

_DRAIN_RESERVED_MS = fx._DRAIN_RESERVED_MS
_DRAIN_CID = fx._DRAIN_CID
_drain_setup = fx._drain_setup
_drain_kwargs = fx._drain_kwargs
_DrainSession = fx._DrainSession
_drain_profit_reply = fx._drain_profit_reply


@pytest.mark.asyncio
async def test_drain_restart_tres_contratos_reconciliados_sem_duplicar(tmp_path):
    # assistente (2): motor reinicia com 3 contratos abertos -> o drain de
    # boot (_drain_unsettled_contracts, roteiro aceite 3) reconcilia os 3,
    # nenhum duplicado; uma 2a subida nao reprocessa nada.
    conn, risk, _ = _drain_setup(tmp_path, states=['bought_unrecorded'] * 3)
    cids = [r[0] for r in conn.execute(
        "SELECT contract_id FROM order_intents WHERE state='bought_unrecorded'"
        ' ORDER BY created_ms').fetchall()]
    assert len(cids) == 3 and len(set(cids)) == 3
    base = _DRAIN_RESERVED_MS // 1000

    def tx(cid, i):
        return dict(contract_id=cid, transaction_id=902 + i, buy_price=1,
                    sell_price=1.9, purchase_time=base, sell_time=base + 896)

    session = _DrainSession([
        _drain_profit_reply(71, transactions=[tx(cids[0], 0)]),
        _drain_profit_reply(72, transactions=[tx(cids[1], 1)]),
        _drain_profit_reply(73, transactions=[tx(cids[2], 2)])])
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=c, result='settled') for c in cids]
    rows = conn.execute(
        'SELECT state,settle_status,settle_profit FROM order_intents'
        ' WHERE contract_id IN (?,?,?) ORDER BY contract_id', cids).fetchall()
    assert rows == [('settled', 'won', '0.9')] * 3
    # Espelho terminal: exatamente 1 linha por contrato, sem duplicata.
    assert sorted(r[0] for r in conn.execute(
        'SELECT contract_id FROM forex_demo_terminal_outbox').fetchall()) == sorted(cids)
    # 2a subida (outro restart): nada bought_unrecorded resta -> 0 consultas
    # a Deriv, 0 reprocessamento, espelho inalterado.
    session2 = _DrainSession([])
    out2 = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session2, clock, logs))
    assert out2 == [] and session2.calls == 0
    assert conn.execute(
        'SELECT COUNT(*) FROM forex_demo_terminal_outbox').fetchone()[0] == 3


@pytest.mark.asyncio
async def test_drain_restart_um_vencido_dois_abertos_sem_duplicar(tmp_path):
    # assistente: 1 dos 3 contratos VENCEU com o motor fora (prazo de
    # settlement expirado) -> reconciliacao tardia pela profit_table no boot
    # (consulta mesmo com deadline passado, achado 2 v13); os outros 2,
    # ainda dentro da janela, reconciliam pelo caminho normal (1 deles via
    # poll pending->settled). Nenhum resultado duplicado no DB.
    conn, risk, _ = _drain_setup(tmp_path, states=['bought_unrecorded'] * 3)
    cid_a, cid_b, cid_c = _DRAIN_CID, _DRAIN_CID + 1, _DRAIN_CID + 2
    # A nasceu 2000s antes: deadline = created + 900 + 300 + 60 = base-740,
    # ja vencido no relogio do teste (base+1000). B/C: deadline base+1260.
    conn.execute('UPDATE order_intents SET created_ms = created_ms - 2000000'
                 ' WHERE contract_id=?', (cid_a,))
    # A sessao de risco comecou ANTES da compra de A (persistida da subida
    # anterior, como num restart real) - senao o settle tardio cai no
    # settlement_window_mismatch do forex_settlement.py:51.
    old_ms = _DRAIN_RESERVED_MS - 2_000_000
    conn.execute('UPDATE forex_risk_sessions SET session_start_ms=?', (old_ms,))
    base = _DRAIN_RESERVED_MS // 1000

    def reply(rid, reserved_ms, transactions):
        request = dict(profit_table=1, date_from=reserved_ms // 1000 - 60,
                       limit=500, offset=0, sort='DESC', req_id=rid)
        return (json.dumps(dict(msg_type='profit_table', req_id=rid,
                                echo_req=request,
                                profit_table=dict(count=len(transactions),
                                                  transactions=transactions))),
                rid)

    def tx(cid, i, purchase):
        return dict(contract_id=cid, transaction_id=902 + i, buy_price=1,
                    sell_price=1.9, purchase_time=purchase,
                    sell_time=purchase + 896)

    session = _DrainSession([
        reply(81, old_ms, [tx(cid_a, 0, old_ms // 1000)]),       # A: tardio, 1 consulta
        reply(82, _DRAIN_RESERVED_MS, []),                        # B: pending, segue poll
        reply(83, _DRAIN_RESERVED_MS, [tx(cid_b, 1, base)]),      # B: settled no poll
        reply(84, _DRAIN_RESERVED_MS, [tx(cid_c, 2, base)])])     # C: settled direto
    clock = {'u': _DRAIN_RESERVED_MS / 1000 + 1000,
             'ms': _DRAIN_RESERVED_MS + 1_000_000}
    logs = []
    out = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session, clock, logs))
    assert out == [dict(contract_id=cid_a, result='settled'),
                   dict(contract_id=cid_b, result='settled'),
                   dict(contract_id=cid_c, result='settled')]
    assert session.calls == 4
    rows = conn.execute(
        'SELECT state,settle_status,settle_profit FROM order_intents'
        ' WHERE contract_id IN (?,?,?) ORDER BY contract_id',
        (cid_a, cid_b, cid_c)).fetchall()
    assert rows == [('settled', 'won', '0.9')] * 3
    # Um resultado por contrato, nenhum duplicado, mesmo no vencido.
    assert sorted(r[0] for r in conn.execute(
        'SELECT contract_id FROM forex_demo_terminal_outbox').fetchall()
        ) == [cid_a, cid_b, cid_c]
    # Restart de novo: nada a reprocessar.
    session2 = _DrainSession([])
    out2 = await runner._drain_unsettled_contracts(
        **_drain_kwargs(tmp_path, conn, risk, session2, clock, logs))
    assert out2 == [] and session2.calls == 0
    assert conn.execute(
        'SELECT COUNT(*) FROM forex_demo_terminal_outbox').fetchone()[0] == 3
