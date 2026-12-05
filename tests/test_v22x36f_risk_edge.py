# v22x36f (DRY 1149, Driver 12:00-12:03): risk_session_edge_error na
# virada 11:59:59-12:00 - a janela de frescor de 2s da intent
# (fresh_exact_intent_required) estourava com o recarregamento do risk
# context (DDL + PRAGMA synchronous=FULL) ENTRE a reserva e o snapshot
# da borda. Reproducao do mecanismo + a correcao: o dispatch reutiliza
# o risk context DA RESERVA (prepare devolve risk_context, aditivo).

import pytest
from decimal import Decimal

from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.application.forex_demo_dispatch_ledger import (
    snapshot_reserved_demo_intent)
from engine.risk.forex_persistent_session import load_or_create_risk_context
from test_forex_persistent_reservation import persistent
from test_forex_demo_reservation import setup
from test_forex_decision_evidence import NOW


async def _reservado(tmp_path):
    args, con, h, port, kwargs = setup(tmp_path)
    kwargs = persistent(kwargs)
    await port.connect_and_verify()
    result = await prepare_demo_reservation(**kwargs)
    await port.close()
    scope, proposal = con.execute(
        'SELECT scope,proposal_id FROM order_intents').fetchone()
    ref = scope.split(':forex:')[0]
    scopes = {p: ref + ':forex:' + p
              for p in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')}
    row = con.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    return con, result, scopes, row, proposal


@pytest.mark.asyncio
async def test_prepare_devolve_o_risk_context_da_reserva(tmp_path):
    con, result, scopes, row, proposal = await _reservado(tmp_path)
    ctx = result.get('risk_context')
    assert ctx is not None  # chave aditiva presente no perfil persistente
    # e e a MESMA sessao que o recarregamento encontraria
    ctx2 = load_or_create_risk_context(con, pair_scopes=scopes, now_ms=NOW)
    assert ctx.control_session_id == ctx2.control_session_id
    # snapshot com o contexto da reserva funciona dentro do frescor
    binding = snapshot_reserved_demo_intent(
        con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('1'))
    assert binding.symbol == row[2]


@pytest.mark.asyncio
async def test_repro_frescor_estourado_na_virada_da_borda(tmp_path):
    # REPRODUCAO do mecanismo do DRY 1149: com created_ms da reserva a
    # >=2000ms do snapshot (o recarregamento lento do risk context na
    # virada consumia a janela), o snapshot RECUSA - e essa excecao no
    # bloco da borda vira risk_session_edge_error com decisao aprovada
    # + intent pendente (= o banco_sujo do audit).
    con, result, scopes, row, proposal = await _reservado(tmp_path)
    ctx = result['risk_context']
    with pytest.raises(ValueError, match='fresh_exact_intent_required'):
        snapshot_reserved_demo_intent(
            con, context=ctx, symbol=row[2], decision_row=row,
            proposal_id=proposal, now_ms=NOW + 2000, stake_usd=Decimal('1'))


@pytest.mark.asyncio
async def test_repro_relogio_para_tras_na_virada(tmp_path):
    # Variante da corrida: relogio local ANDA PARA TRAS na virada
    # (ajuste NTP/offset) - now_ms < created_ms tambem recusa.
    con, result, scopes, row, proposal = await _reservado(tmp_path)
    ctx = result['risk_context']
    with pytest.raises(ValueError, match='fresh_exact_intent_required'):
        snapshot_reserved_demo_intent(
            con, context=ctx, symbol=row[2], decision_row=row,
            proposal_id=proposal, now_ms=NOW - 1, stake_usd=Decimal('1'))
