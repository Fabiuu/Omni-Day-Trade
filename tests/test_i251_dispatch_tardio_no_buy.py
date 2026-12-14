"""Issue #251: recusa de frescor do dispatch NAO pode virar HALT.

Contexto: quando o buy chega atrasado, persist_demo_unknown RECUSA gravar
(guard de frescor de 2000 ms) ANTES de qualquer write. Como write_once marca
used=True ANTES de chamar a funcao real, o except generico do dispatch_once
tratava a falha como "write possivel" e deixava a intent presa em 'intent'
(orders_unknown -> reconciliador falha fechado -> HALT errado).

Contrato desta fix (escopo: so engine/application/forex_demo_dispatch_kernel.py):
- T1 (principal): binding atrasado em 2400 ms -> o erro sobe, a intent vira
  'resolved_no_buy' com o motivo 'dispatch_tardio_frescor' e NENHUMA compra
  e gravada. PRE-fix a intent ficava presa em 'intent' (este assert falhava).
- T2: dentro da janela (created_ms agora) o caminho normal nao muda
  (UNKNOWN gravado como antes). Regressao do caminho normal ja coberta por
  tests/test_forex_demo_dispatch_kernel.py::test_one_real_frame_unknown_committed_then_exact_receipt_idempotent
  (UNKNOWN persistido + frame escrito); aqui o caso e afirmativo no ledger.
- T3: um erro PRE-send DIFERENTE (ValueError('stake_binding_mismatch')) NAO
  resolve no-buy: a intent permanece 'intent' e o erro sobe.
"""
import asyncio

import pytest

from engine.application.forex_decision_evidence import SourceStamp
from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from test_forex_demo_dispatch_ledger import reserved
from test_forex_decision_evidence import fixture, NOW
from test_forex_session_net_risk import risk
from test_deriv_demo_write_boundary import socket, frames


def _kernel(con, ctx, binding, ref, ws, boundary, args, dispatch_ms):
    """Kernel DEMO com relogio injetado (mesmo padrao de
    tests/test_forex_demo_dispatch_kernel.py) e evidencia corrente no
    instante do dispatch."""
    # Evidencia valida NO INSTANTE do dispatch (o buy atrasado ainda tem
    # evidencia corrente; o que vence e o guard de frescor do LEDGER).
    args = dict(args)
    args['now_ms'] = dispatch_ms
    args['entry_ms'] = dispatch_ms
    args['candle_asof_ms'] = dispatch_ms
    args['scope'] = dict(args['scope'], evidence_asof_ms=dispatch_ms)
    # Os votos carregam o MESMO scope (exatamente igual, sem divergencia).
    args['records'] = {
        a: dict(rec, scope=dict(args['scope']))
        for a, rec in args['records'].items()
    }
    args['source_stamps'] = tuple(
        SourceStamp(a.role, a.source_ref, dispatch_ms - 1000, dispatch_ms + 1000)
        for a in args['source_stamps'])

    def utc_ms():
        return dispatch_ms

    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=con, binding=binding, context=ctx, risk=risk(),
        boundary=boundary, ws=ws,
        evidence_provider=lambda now: dict(args, now_ms=now),
        session_guard=lambda _ref, _ws: True, utc_ms=utc_ms, request_id=7)
    return kernel


async def _harness(tmp_path, dispatch_ms):
    """Reserva FRESCA no prepare (NOW) e dispatch no instante pedido."""
    con, ctx, binding, ref = await reserved(tmp_path)
    ws = socket()
    boundary = StopWriteBoundary()
    args = fixture()
    args.pop('conn').close()
    kernel = _kernel(con, ctx, binding, ref, ws, boundary, args, dispatch_ms)
    return con, ctx, binding, ref, ws, boundary, args, kernel


def _intent_row(con, binding):
    return con.execute(
        'SELECT state,contract_id,order_id FROM order_intents '
        'WHERE idempotency_key=?', (binding.key,)).fetchone()


@pytest.mark.asyncio
async def test_t1_dispatch_tardio_resolve_no_buy_sem_halt(tmp_path):
    """T1 (principal): frescor recusado -> resolved_no_buy, erro sobe,
    NENHUMA compra gravada. PRE-fix a intent ficava em 'intent'."""
    # A reserva nasce FRESCA (NOW); o dispatch acontece 2400 ms depois,
    # fora da janela de 2000 ms do guard de persist_demo_unknown.
    con, ctx, binding, ref, ws, boundary, args, kernel = await _harness(
        tmp_path, NOW + 2400)

    with pytest.raises(ValueError, match='unknown_requires_fresh_exact_intent'):
        await kernel.dispatch_once()

    # POS-fix: a intent resolvida como corte (no-buy), nao presa em 'intent'.
    assert _intent_row(con, binding) == ('resolved_no_buy', None, None)
    # Motivo proprio do corte por frescor tardio.
    assert kernel.dispatch_refusal_reason == 'dispatch_tardio_frescor'
    assert kernel.dispatch_state == 'refused_pre_send'
    # NENHUMA compra gravada (nem intent, nem unknown, nem bought).
    assert con.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='orders'"
    ).fetchone()[0] == 0
    assert _intent_row(con, binding)[0] != 'unknown'
    assert _intent_row(con, binding)[0] != 'bought_unrecorded'
    # Nenhum frame de compra saiu no fio.
    assert ws.transport.sent == []
    # Durabilidade do ledger ok.
    assert con.execute('PRAGMA quick_check').fetchall() == [('ok',)]
    con.close()


@pytest.mark.asyncio
async def test_t2_dispatch_dentro_da_janela_mantem_caminho_normal(tmp_path):
    """T2: created_ms agora (dentro da janela) -> comportamento inalterado:
    UNKNOWN gravado normalmente (regressao do caminho normal)."""
    con, ctx, binding, ref, ws, boundary, args, kernel = await _harness(
        tmp_path, NOW)

    result = await kernel.dispatch_once()

    assert result['status'] == 'written_unknown_awaiting_receipt'
    assert _intent_row(con, binding) == ('unknown', None, None)
    assert kernel.dispatch_state == 'written'
    assert kernel.dispatch_refusal_reason is None
    assert len(frames(ws)) == 1
    assert con.execute('PRAGMA quick_check').fetchall() == [('ok',)]
    con.close()


@pytest.mark.asyncio
async def test_t3_erro_pre_send_diferente_nao_resolve_no_buy(tmp_path, monkeypatch):
    """T3: ValueError('stake_binding_mismatch') (erro pre-send DIFERENTE da
    recusa de frescor) NAO resolve no-buy: a intent fica 'intent'."""
    import engine.application.forex_demo_dispatch_kernel as kernel_mod

    con, ctx, binding, ref, ws, boundary, args, kernel = await _harness(
        tmp_path, NOW)

    def boom(*_args, **_kwargs):
        raise ValueError('stake_binding_mismatch')

    monkeypatch.setattr(kernel_mod, 'persist_demo_unknown', boom)

    with pytest.raises(ValueError, match='stake_binding_mismatch'):
        await kernel.dispatch_once()

    # A intent NAO foi resolvida como no-buy: continua reservada.
    assert _intent_row(con, binding) == ('intent', None, None)
    assert kernel.dispatch_refusal_reason is None
    assert ws.transport.sent == []
    assert con.execute('PRAGMA quick_check').fetchall() == [('ok',)]
    con.close()


if __name__ == '__main__':
    asyncio.run(test_t1_dispatch_tardio_resolve_no_buy_sem_halt(None))


@pytest.mark.asyncio
@pytest.mark.parametrize('idade_ms', [1999, 2000], ids=['fresco', 'expirado'])
async def test_ttl_respeita_clock_injetado_sem_tolerancia_extra(tmp_path, idade_ms):
    con, ctx, binding, ref, ws, boundary, args, kernel = await _harness(
        tmp_path, NOW + idade_ms)
    try:
        assert binding.created_ms == NOW
        if idade_ms == 1999:
            resultado = await kernel.dispatch_once()
            assert resultado['status'] == 'written_unknown_awaiting_receipt'
            assert _intent_row(con, binding) == ('unknown', None, None)
            assert len(frames(ws)) == 1
        else:
            with pytest.raises(ValueError, match='unknown_requires_fresh_exact_intent'):
                await kernel.dispatch_once()
            assert _intent_row(con, binding) == ('resolved_no_buy', None, None)
            assert kernel.dispatch_state == 'refused_pre_send'
            assert ws.transport.sent == []
    finally:
        con.close()
