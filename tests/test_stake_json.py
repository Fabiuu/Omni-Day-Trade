import inspect
import json
from decimal import Decimal

import pytest

from engine.data.deriv_demo_readonly import DemoReadOnlySession
from engine.data.stake_json import stake_json


@pytest.mark.parametrize(
    "valor,expected,expected_type",
    [
        (Decimal("1"), 1, int),
        (Decimal("2"), 2, int),
        (Decimal("2.35"), 2.35, float),
        (Decimal("0.35"), 0.35, float),
        (Decimal("10"), 10, int),
        (Decimal("2.350"), 2.35, float),
    ],
)
def test_stake_json_valores(valor, expected, expected_type):
    resultado = stake_json(valor)
    assert resultado == expected
    assert type(resultado) is expected_type
    assert json.dumps(resultado) == json.dumps(expected)


@pytest.mark.parametrize(
    "valor",
    [Decimal("1"), Decimal("2"), Decimal("2.35"), Decimal("0.35")],
)
def test_paridade_com_metodo_da_sessao(valor):
    sessao = object.__new__(DemoReadOnlySession)
    setattr(sessao, "_DemoReadOnlySession__stake", valor)
    resultado = sessao._DemoReadOnlySession__stake_json()
    esperado = stake_json(valor)
    assert resultado == esperado
    assert type(resultado) is type(esperado)


def test_metodo_delega_sem_copiar():
    fonte = inspect.getsource(DemoReadOnlySession)
    assert "return stake_json(self.__stake)" in fonte
    assert "to_integral_value" not in fonte
