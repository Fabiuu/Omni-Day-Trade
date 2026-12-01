"""Ensaio de ponta a ponta do aceite 1 em MOCK (offline, sem rede Deriv):

sinal -> 9 votos fixture -> Tokei/Atlas -> risco -> sessao DEMO (pin) ->
proposta reservada -> compra mock US$1 (1 frame real em transporte fake) ->
settlement -> memoria JSON -> recusas -> painel atual (ler_recusas). Cenario B: STOP do dono
no meio da cadeia interrompe sem gravar estado inconsistente.
"""
import json
import sqlite3
from decimal import Decimal

import pytest

from engine.agents.forex_context_roles import tokei_context
from engine.application.forex_decision_evidence import bind_decision_evidence
from engine.application.forex_dedicated_demo_session import (
    DedicatedDemoPin,
    validate_dedicated_demo_session,
)
from engine.application.forex_demo_buy_flag import DemoBuyFlag
from engine.application.forex_demo_dispatch_kernel import (
    create_demo_dispatch_kernel,
)
from engine.application.forex_demo_owner_stop import create_demo_stop_command
from engine.storage.forex_demo_memory_json import ler_recusas, save_memory_snapshot, snapshot_refusal_log
from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.data.deriv_demo_write_boundary import (
    StopWriteBoundary,
    WriteBoundaryError,
)
from engine.data.deriv_demo_reconciliation import DemoSettlementEvidence
from engine.storage import forex_operation_json as store
from engine.storage.forex_operation_json import normalize_operation

from test_forex_decision_evidence import fixture, NOW
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk
from test_deriv_demo_write_boundary import socket, frames

JOURNAL_DDL = ("CREATE TABLE IF NOT EXISTS journal ("
               "id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,"
               " kind TEXT NOT NULL, payload TEXT NOT NULL)")

PIN = DedicatedDemoPin(expected_loginid='VRTC9000001', expected_currency='USD')
PAYLOAD = {'loginid': 'VRTC9000001', 'is_virtual': 1, 'currency': 'USD',
           'environment': 'demo', 'broker': 'deriv'}


def _kernel_args(tmp_path):
    args = fixture()
    args.pop('conn').close()
    args['entry_ms'] = NOW
    return args


def _buy(cid=804):
    return json.dumps(dict(req_id=7, msg_type='buy',
                           buy=dict(contract_id=cid, buy_price=1)))


@pytest.mark.asyncio
async def test_aceite1_e2e_mock_full_chain(tmp_path):
    # 1-3) sinal -> 9 votos fixture -> Tokei/Atlas (11 participantes)
    votes = fixture()
    bound = bind_decision_evidence(**votes)
    votes['conn'].close()
    assert bound.direction == 'CALL'
    assert bound.execution_allowed is bound.purchase_allowed is False
    payload = json.loads(bound.canonical_json)
    assert len(payload['records']) == 9
    assert set(payload['readings']['readings']) == {'entry_timer',
                                                    'analyst_context_score'}

    # 4) risco da sessao DEMO liquido (stake US$1 cabe)
    ok, reasons = risk().check_forex_session(net_pnl_usd=0, reserved_usd=0)
    assert ok is True and reasons == []

    # 5) sessao DEMO dedicada validada pelo pin estrito
    decision = validate_dedicated_demo_session(PAYLOAD, pin=PIN)
    assert decision.allowed is True and decision.authority == 'none'

    # 6) proposta reservada + 7) compra mock US$1: UM frame real no transporte
    con, ctx, binding, ref = await reserved(tmp_path)
    ws = socket()
    boundary = StopWriteBoundary()
    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=boundary, ws=ws, evidence_provider=lambda *_a: _kernel_args(tmp_path),
        session_guard=lambda account, sock: True, utc_ms=lambda: NOW,
        request_id=7)
    sent = await kernel.dispatch_once()
    assert sent['status'] == 'written_unknown_awaiting_receipt'
    assert sent['execution_allowed'] is sent['purchase_allowed'] is False
    assert json.loads(frames(ws)[0].data) == dict(buy=binding.proposal_id,
                                                  price=1, req_id=7)
    assert con.execute('SELECT state FROM order_intents').fetchone()[0] \
        == 'unknown'

    # 8) receipt exato -> 9) settlement via profit_table
    for _ in range(2):
        assert kernel.record_buy_receipt(_buy())['status'] \
            == 'bought_unrecorded_awaiting_settlement'
    assert con.execute('SELECT state,contract_id FROM order_intents') \
        .fetchone() == ('bought_unrecorded', 804)
    raw = json.dumps(dict(req_id=8, msg_type='profit_table', profit_table=dict(
        count=1, transactions=[dict(
            contract_id=804, transaction_id=902, buy_price=1, sell_price=1.9,
            purchase_time=NOW // 1000, sell_time=NOW // 1000 + 900)])))
    settled = kernel.reconcile_profit_table(raw, request_id=8,
                                            observed_ms=NOW + 910000)
    assert type(settled) is DemoSettlementEvidence
    assert settled.status == 'WIN' and settled.profit == Decimal('0.9')

    # 10) memoria JSON: operacao DEMO registrada e lida de volta (roundtrip)
    op = dict(schema_version=1, operation_id='op:e2e-mock-1', conta='DEMO',
              symbol='frxEURUSD', direction='CALL', decided_at=NOW,
              result='win', profit=float(settled.profit), confidence=None,
              provenance='hypothetical', code_hash='a' * 40)
    store.save_operation(tmp_path / 'ops', op)
    assert store.load_operation(tmp_path / 'ops', conta='DEMO',
                                operation_id='op:e2e-mock-1') \
        == normalize_operation(op)

    # 11) recusas: re-dispatch consumido + flag de compra OFF registrados
    log = create_demo_refusal_log(enabled=True)
    with pytest.raises(ValueError):
        await kernel.dispatch_once()
    log.record(reason='dispatch_attempt_already_consumed')
    flag_decision = DemoBuyFlag().evaluate(session_payload=PAYLOAD)
    assert flag_decision.allowed is False
    for reason in flag_decision.reasons:
        log.record(reason=reason)

    # 12) painel atual le as recusas persistidas somente leitura
    save_memory_snapshot(tmp_path / 'refusals', snapshot_refusal_log(log))
    refusals = ler_recusas(tmp_path)
    assert refusals['total'] == log.total()
    assert refusals['motivos']['dispatch_attempt_already_consumed'] == 1
    assert refusals['motivos']['buy_flag_disabled'] == 1
    assert refusals['authority'] == 'none'
    con.close()


@pytest.mark.asyncio
async def test_aceite1_e2e_mock_stop_mid_chain_no_inconsistent_state(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    con.execute('PRAGMA synchronous=FULL')
    con.execute(JOURNAL_DDL)
    ws = socket()
    boundary = StopWriteBoundary()
    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=boundary, ws=ws, evidence_provider=lambda *_a: _kernel_args(tmp_path),
        session_guard=lambda account, sock: True, utc_ms=lambda: NOW,
        request_id=7)

    # STOP do dono ANTES do dispatch (mesma thread/loop, como manda o contrato)
    stop = create_demo_stop_command(
        enabled=True, boundary=boundary, conn=con,
        control_session_id=ctx.control_session_id, utc_ms=lambda: NOW)
    ack = await stop()
    assert ack['stopped'] is True and ack['persistent_kill'] is True
    assert ack['execution_allowed'] is ack['purchase_allowed'] is False

    # dispatch apos STOP: recusa fechada, ZERO frames no transporte
    with pytest.raises(WriteBoundaryError, match='stopped'):
        await kernel.dispatch_once()
    assert ws.transport.sent == []

    # estado consistente: intent intacto (nada de unknown/bought), kill=1
    # persistido, journal com a parada do dono
    assert con.execute('SELECT state,contract_id FROM order_intents') \
        .fetchone() == ('intent', None)
    state = con.execute(
        'SELECT kill FROM forex_control WHERE session_id=?',
        (ctx.control_session_id,)).fetchone()
    assert state is not None and state[0] == 1
    assert con.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='forex_owner_stop'"
    ).fetchone()[0] == 1

    # e a tentativa fica consumida: nunca retry depois de STOP
    with pytest.raises(ValueError, match='already_consumed'):
        await kernel.dispatch_once()
    assert ws.transport.sent == []
    con.close()
