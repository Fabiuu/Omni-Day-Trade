"""Regra unica do stake: Decimal, finito, > 0 e no maximo 2 casas (pelo VALOR, nao pela escrita: 2.350 vale).

usd_positivo e a regra unica de valor positivo/finito, usada tambem pelo cfg.
"""
from decimal import Decimal

CENTAVO = Decimal("0.01")


def usd_positivo(valor):
    return type(valor) is Decimal and valor.is_finite() and valor > 0


def stake_valido(valor):
    if not usd_positivo(valor):
        return False
    try:
        return valor == valor.quantize(CENTAVO)
    except ArithmeticError:
        return False
