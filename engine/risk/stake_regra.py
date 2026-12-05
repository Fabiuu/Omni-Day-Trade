"""Regra unica do stake: Decimal, finito, > 0 e no maximo 2 casas (pelo VALOR, nao pela escrita: 2.350 vale)."""
from decimal import Decimal

CENTAVO = Decimal("0.01")


def stake_valido(valor):
    if type(valor) is not Decimal or not valor.is_finite() or valor <= 0:
        return False
    try:
        return valor == valor.quantize(CENTAVO)
    except ArithmeticError:
        return False
