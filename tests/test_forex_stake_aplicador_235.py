"""Aplicador com stake fixa forex de 2.35 USD."""
from decimal import Decimal

import pytest

from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.manager import RiskManager, RiskLimits
from engine.application.aplicador_contrato import preparar_contrato
from engine.application.forex_demo_reservation import ReservationPreparationError
from test_aplicador_contrato import _setup, _reserva, _kwargs


def _risk235():
    return RiskManager(
        RiskLimits(),
        allow_fixture_no_intent_conn=True,
        forex_cfg=ForexCfg(
            stake_usd=Decimal('2.35'),
            limite_perda_sessao_usd=None,
            limite_perda_diaria_usd=None,
        ),
    )


@pytest.mark.asyncio
async def test_aplicador_stake_235_aceito(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        con.execute('UPDATE decisions SET stake=? WHERE id=1', (2.35,))
        r = _reserva(con)
        r['stake'] = 2.35
        kw = _kwargs(args, con, port)
        kw['risk'] = _risk235()
        out = await preparar_contrato(r, **kw)
        assert out['binding'].stake_usd == Decimal('2.35')
        assert out['kernel'] is not None
        # nenhum buy saiu: dispatch e so do runner, na hora da entrada
        assert all('buy' not in msg for msg in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()


@pytest.mark.asyncio
async def test_aplicador_stake_235_decisao_gravada_1_recusa(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        r = _reserva(con)
        r['stake'] = 2.35
        kw = _kwargs(args, con, port)
        kw['risk'] = _risk235()
        # a reserva recusa cedo quando o stake da decisao difere do cfg do risco.
        with pytest.raises(ReservationPreparationError, match="stake_cfg_diverge_decisao"):
            await preparar_contrato(r, **kw)
        assert con.execute(
            "SELECT count(*) FROM order_intents WHERE state='intent'"
        ).fetchone()[0] == 0
        assert all('buy' not in msg for msg in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()
