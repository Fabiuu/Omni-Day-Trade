"""Fonte unica do JSON canonico do stake: int quando inteiro (1, nunca 1.0), float caso contrario."""
from decimal import Decimal


def stake_json(valor: Decimal):
    return int(valor) if valor == valor.to_integral_value() else float(valor)
