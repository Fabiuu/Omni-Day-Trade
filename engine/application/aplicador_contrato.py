"""Aplicador por contrato (ligacao 3B): executa UM pedido de reserva
do plano (engine.application.reserva_plano) pelo MESMO caminho atomico
de hoje - prepare_demo_reservation (decision -> intent numa tx) ->
snapshot do intent fresco -> kernel default-OFF pronto para o
dispatch_once na hora da entrada.

NENHUMA novidade de autoridade aqui: sem buy, sem socket novo, sem
retry - o buy continua sendo o kernel.dispatch_once() do runner, no
instante da entrada, com o gate pre-dispatch (hotfix 4) re-lido por
contrato (executar_reservas). O vinculo cycle_id+symbol do plano e
conferido fail-closed contra a reserva (proposal_id) e o simbolo da
decisao persistida.
"""
from engine.application.forex_demo_reservation import (
    prepare_demo_reservation, ReservationPreparationError)
from engine.application.forex_demo_dispatch_ledger import (
    snapshot_reserved_demo_intent, _account_ref)
from engine.application.forex_demo_dispatch_kernel import (
    create_demo_dispatch_kernel)
from engine.data.deriv_demo_write_boundary import StopWriteBoundary


async def preparar_contrato(reserva, *, cycle_id, conn, quote_port, risk,
                            evidence_provider, local_key, utc_ms, request_id,
                            min_payout_total, extra_symbols=None,
                            forex_symbols=None, corte_ms=None):
    """Reserva o contrato de `reserva` e devolve {'kernel','binding',
    'context','boundary','decision_id'} pronto para dispatch_once().
    Falha fechada (ValueError) em qualquer passo; a intent reservada
    expira sem ordem pelo frescor de 2s, como hoje."""
    if type(reserva) is not dict:
        raise ValueError('reserva_invalida')
    symbol = reserva.get('symbol')
    if type(symbol) is not str or not symbol:
        raise ValueError('reserva_invalida')
    if type(cycle_id) is not str or not cycle_id:
        raise ValueError('cycle_id_invalido')
    if reserva.get('proposal_id') != '%s:%s' % (cycle_id, symbol):
        raise ValueError('vinculo_ciclo_simbolo_diverge')
    stake = reserva.get('stake')
    if type(stake) not in (int, float) or isinstance(stake, bool) \
            or not stake > 0:
        raise ValueError('stake_invalido')
    if type(request_id) is not int or not 0 < request_id <= 2**53:
        raise ValueError('request_id_invalido')
    result = await prepare_demo_reservation(
        enabled=True, conn=conn, quote_port=quote_port, risk=risk,
        evidence_provider=evidence_provider, local_key=local_key,
        persistent_risk=True, min_payout_total=min_payout_total,
        extra_symbols=extra_symbols, forex_symbols=forex_symbols)
    if type(result) is not dict \
            or result.get('status') != 'local_intent_reserved_no_dispatch':
        raise ReservationPreparationError('reservation_refused')
    decision_id = result['decision_id']
    ctx = result.get('risk_context')
    row = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?',
        (decision_id,)).fetchone()
    if row is None or row[2] != symbol:
        raise ValueError('pair_binding_mismatch')
    intent = conn.execute(
        "SELECT idempotency_key,proposal_id FROM order_intents"
        " WHERE decision_id=? AND state='intent'", (decision_id,)).fetchone()
    if intent is None:
        raise ValueError('fresh_exact_intent_required')
    binding = snapshot_reserved_demo_intent(
        conn, context=ctx, symbol=symbol, decision_row=row,
        proposal_id=intent[1], now_ms=utc_ms(),
        stake_usd=risk.forex_cfg.stake_usd,
        extra_symbols=extra_symbols, forex_symbols=forex_symbols)
    ws, guard = quote_port._verified_transport()
    ref = _account_ref(binding.scope)
    session_guard = (lambda account, sock=None, g=guard, r=ref:
                     account == r and g(account, sock))
    boundary = StopWriteBoundary()
    kernel = create_demo_dispatch_kernel(
        enabled=True, conn=conn, binding=binding, context=ctx, risk=risk,
        boundary=boundary, ws=ws, evidence_provider=evidence_provider,
        session_guard=session_guard, utc_ms=utc_ms, request_id=request_id,
        extra_symbols=extra_symbols, forex_symbols=forex_symbols,
        price=float(stake), cycle_id=cycle_id, corte_ms=corte_ms)
    if kernel is None:
        raise ValueError('dispatch_kernel_desligado')
    return {'kernel': kernel, 'binding': binding, 'context': ctx,
            'boundary': boundary, 'decision_id': decision_id}
