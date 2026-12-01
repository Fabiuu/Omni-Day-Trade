"""Guarda do aplicador por contrato (ligacao 3B)."""
import sqlite3

import pytest

from engine.application.aplicador_contrato import preparar_contrato
from engine.execution.executor import install_intent_schema
from engine.risk.forex_control import install_control
from engine.risk.forex_streak import install_streak
from test_forex_decision_evidence import fixture, NOW
from test_deriv_new_demo_readonly import Harness
from test_forex_session_net_risk import risk

CYCLE = 'c2026-11-30-001'
MIN_PAYOUT = __import__('decimal').Decimal('1')


def _setup(tmp_path):
    args = fixture()
    source = args.pop('conn')
    con = sqlite3.connect(tmp_path / 'local.sqlite', isolation_level=None)
    source.backup(con)
    source.close()
    install_intent_schema(con)
    install_control(con, 's', NOW - 1000)
    install_streak(con, 's')
    h = Harness()
    port = h.adapter()
    return args, con, h, port


def _reserva(con):
    symbol, direction = con.execute(
        'SELECT s.symbol, d.direction FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=1').fetchone()
    return {'symbol': symbol, 'direction': direction,
            'stake': 1.0, 'proposal_id': '%s:%s' % (CYCLE, symbol),
            'motivos': ['base_fixa']}


def _kwargs(args, con, port):
    return dict(cycle_id=CYCLE, conn=con, quote_port=port, risk=risk(),
                evidence_provider=lambda: dict(args), local_key=b'x' * 32,
                utc_ms=lambda: NOW, request_id=7, min_payout_total=MIN_PAYOUT)


@pytest.mark.asyncio
async def test_prepara_kernel_pelo_caminho_atomico_de_hoje(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        out = await preparar_contrato(_reserva(con), **_kwargs(args, con, port))
        sym = _reserva(con)['symbol']
        assert out['kernel'] is not None and out['binding'].symbol == sym
        assert out['decision_id'] == 1
        row = con.execute('SELECT state, proposal_id FROM order_intents').fetchone()
        assert row[0] == 'intent'
        # nenhum buy saiu: dispatch e so do runner, na hora da entrada
        assert all('buy' not in r for r in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()


@pytest.mark.asyncio
async def test_vinculo_ciclo_simbolo_divergente_recusa_sem_tocar_nada(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        r = _reserva(con)
        r['proposal_id'] = 'outro-ciclo:%s' % r['symbol']
        with pytest.raises(ValueError, match='vinculo_ciclo_simbolo_diverge'):
            await preparar_contrato(r, **_kwargs(args, con, port))
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0] == 0
        assert all('buy' not in r2 for r2 in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()


@pytest.mark.asyncio
async def test_decisao_mutada_na_janela_recusa_sem_intent(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        h.on_recv = lambda: con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
        with pytest.raises(ValueError):
            await preparar_contrato(_reserva(con), **_kwargs(args, con, port))
        assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0] == 0
        assert all('buy' not in r for r in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()


@pytest.mark.asyncio
async def test_reserva_invalida_recusa(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        kw = _kwargs(args, con, port)
        sym = _reserva(con)['symbol']
        for ruim in (None, {}, {'symbol': '', 'proposal_id': 'x', 'stake': 1.0},
                     {'symbol': sym, 'proposal_id': '%s:%s' % (CYCLE, sym), 'stake': 0},
                     {'symbol': sym, 'proposal_id': '%s:%s' % (CYCLE, sym), 'stake': '1'}):
            with pytest.raises(ValueError):
                await preparar_contrato(ruim, **kw)
    finally:
        await port.close()
        con.close()
