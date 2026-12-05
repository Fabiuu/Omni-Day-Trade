import ast
from decimal import Decimal

import pytest

from engine.application.forex_demo_dispatch_ledger import stake_de_valor, stake_gravado
from test_forex_stake_obrigatorio import _conn, _persist_decision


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
