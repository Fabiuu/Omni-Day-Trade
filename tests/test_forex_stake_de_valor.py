import ast
from decimal import Decimal

import pytest

from engine.application.forex_demo_dispatch_ledger import stake_de_valor, stake_gravado
from engine.application.aplicador_contrato import preparar_contrato
from engine.application.forex_demo_reservation import ReservationPreparationError
from test_forex_stake_obrigatorio import _conn, _persist_decision
from test_forex_stake_aplicador_235 import _risk235
from test_aplicador_contrato import _setup, _reserva, _kwargs


def test_stake_de_valor_aceita_valores_validos():
    assert stake_de_valor(Decimal('2.35')) == Decimal('2.35')
    assert stake_de_valor('3.5') == Decimal('3.5')
    assert stake_de_valor(1) == Decimal('1')


@pytest.mark.parametrize('valor', [0, -1, 'abc', None, float('nan'), Decimal('2.355')])
def test_stake_de_valor_recusa_valores_invalidos(valor):
    with pytest.raises(ValueError, match='invalid_stake'):
        stake_de_valor(valor)


def test_stake_de_valor_aceita_float_com_duas_casas():
    resultado = stake_de_valor(2.35)
    assert resultado == Decimal('2.35')
    assert str(resultado) == '2.35'


def test_stake_de_valor_recusa_float_com_tres_casas():
    with pytest.raises(ValueError, match='invalid_stake'):
        stake_de_valor(2.675)


def test_stake_float_sqlite_valido_caminho_real():
    conn = _conn()
    _, did = _persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao',
        desempate='confianca', stake_usd=Decimal('1'))
    conn.execute('UPDATE decisions SET stake=? WHERE id=?', (2.35, did))
    valor = conn.execute(
        'SELECT stake FROM decisions WHERE id=?', (did,)).fetchone()[0]
    assert type(valor) is float
    assert stake_de_valor(valor) == Decimal('2.35')


def test_stake_float_sqlite_invalido_caminho_real():
    conn = _conn()
    _, did = _persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao',
        desempate='confianca', stake_usd=Decimal('1'))
    conn.execute('UPDATE decisions SET stake=? WHERE id=?', (2.675, did))
    valor = conn.execute(
        'SELECT stake FROM decisions WHERE id=?', (did,)).fetchone()[0]
    assert type(valor) is float
    with pytest.raises(ValueError, match='invalid_stake'):
        stake_de_valor(valor)


def test_stake_gravado_le_indice_8():
    row = (None,) * 8 + (Decimal('2.350'),)
    assert stake_gravado(row) == Decimal('2.350')


def test_stake_gravado_exige_nove_itens():
    with pytest.raises(ValueError, match='invalid_stake'):
        stake_gravado((None,) * 3)


def test_reservation_usa_stake_de_valor():
    with open('engine/application/forex_demo_reservation.py', encoding='utf-8') as f:
        tree = ast.parse(f.read())
    calls = [node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
    assert 'stake_gravado' not in calls
    assert 'stake_de_valor' in calls


@pytest.mark.asyncio
async def test_reserva_recusa_cedo_stake_cfg_diverge(tmp_path):
    args, con, h, port = _setup(tmp_path)
    await port.connect_and_verify()
    try:
        r = _reserva(con)
        kw = _kwargs(args, con, port)
        kw['risk'] = _risk235()
        with pytest.raises(ReservationPreparationError, match='stake_cfg_diverge_decisao'):
            await preparar_contrato(r, **kw)
        assert con.execute(
            "SELECT count(*) FROM order_intents WHERE state='intent'"
        ).fetchone()[0] == 0
        assert all('buy' not in msg for msg in h.sockets[0].sent)
    finally:
        await port.close()
        con.close()
