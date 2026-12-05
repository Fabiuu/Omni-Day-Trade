from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from engine.risk.forex_stake_cfg import resolve_minimo_stake


SYMBOL = "frxEURUSD"


@pytest.mark.asyncio
async def test_usa_maior_minimo_call_put_e_ignora_outros_contratos():
    contracts_for = AsyncMock(
        return_value={
            "contracts_for": {
                "available": [
                    {"contract_type": "CALL", "min_stake": "0.35"},
                    {"contract_type": "PUT", "min_stake": "0.50"},
                    {"contract_type": "ACCU", "min_stake": "5"},
                ]
            }
        }
    )
    proposal_teste = AsyncMock()
    logs = []

    resultado = await resolve_minimo_stake(
        SYMBOL, contracts_for=contracts_for, proposal_teste=proposal_teste, emit=logs.append
    )

    assert resultado == (Decimal("0.50"), "contracts_for")
    proposal_teste.assert_not_awaited()
    assert any("fonte=contracts_for" in linha for linha in logs)


@pytest.mark.asyncio
async def test_fallback_para_proposal_com_stake_de_teste_e_registra_fonte_indisponivel():
    contracts_for = AsyncMock(
        return_value={"contracts_for": {"available": [{"contract_type": "CALL"}]}}
    )
    proposal_teste = AsyncMock(
        return_value={
            "error": {
                "code": "InvalidAmount",
                "message": "Please enter a stake amount that is at least 0.35.",
            }
        }
    )
    logs = []

    resultado = await resolve_minimo_stake(
        SYMBOL, contracts_for=contracts_for, proposal_teste=proposal_teste, emit=logs.append
    )

    assert resultado == (Decimal("0.35"), "proposal")
    proposal_teste.assert_awaited_once_with(SYMBOL, Decimal("0.01"))
    assert any("contracts_for indisponivel" in linha for linha in logs)
    assert any("fonte=proposal" in linha for linha in logs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "proposal_result,proposal_raises",
    [
        ({"error": {"message": "Stake not accepted."}}, False),
        (None, True),
    ],
)
async def test_fallback_para_reserva_com_valor_padrao_e_personalizado(
    proposal_result, proposal_raises
):
    async def contracts_for(_symbol):
        raise RuntimeError("indisponivel")

    async def proposal_teste(_symbol, _stake):
        if proposal_raises:
            raise RuntimeError("indisponivel")
        return proposal_result

    logs = []
    resultado_padrao = await resolve_minimo_stake(
        SYMBOL,
        contracts_for=contracts_for,
        proposal_teste=proposal_teste,
        emit=logs.append,
    )
    resultado_personalizado = await resolve_minimo_stake(
        SYMBOL,
        contracts_for=contracts_for,
        proposal_teste=proposal_teste,
        emit=lambda _linha: None,
        reserva=Decimal("0.40"),
    )

    assert resultado_padrao == (Decimal("0.35"), "reserva")
    assert resultado_personalizado == (Decimal("0.40"), "reserva")
    assert any("contracts_for indisponivel" in linha for linha in logs)
    assert any("proposal indisponivel" in linha for linha in logs)
    assert any("fonte=reserva" in linha for linha in logs)


@pytest.mark.asyncio
@pytest.mark.parametrize("min_stake", [0, -1, "abc"])
async def test_ignora_min_stake_invalido_e_consulta_proposal(min_stake):
    contracts_for = AsyncMock(
        return_value={
            "contracts_for": {
                "available": [{"contract_type": "CALL", "min_stake": min_stake}]
            }
        }
    )
    proposal_teste = AsyncMock(
        return_value={
            "error": {"message": "Please enter a stake amount that is at least 0.35."}
        }
    )
    logs = []

    resultado = await resolve_minimo_stake(
        SYMBOL, contracts_for=contracts_for, proposal_teste=proposal_teste, emit=logs.append
    )

    assert resultado == (Decimal("0.35"), "proposal")
    proposal_teste.assert_awaited_once_with(SYMBOL, Decimal("0.01"))
    assert any("contracts_for indisponivel" in linha for linha in logs)


@pytest.mark.asyncio
async def test_resposta_com_error_em_contracts_for_usa_proposal():
    contracts_for = AsyncMock(return_value={"error": {"message": " indisponivel "}})
    proposal_teste = AsyncMock(
        return_value={"error": {"message": "Please enter a stake amount that is at least 0.35."}}
    )
    logs = []

    resultado = await resolve_minimo_stake(
        SYMBOL, contracts_for=contracts_for, proposal_teste=proposal_teste, emit=logs.append
    )

    assert resultado == (Decimal("0.35"), "proposal")
    assert any("contracts_for indisponivel" in linha for linha in logs)


@pytest.mark.asyncio
async def test_resolver_invoca_apenas_callbacks_de_consulta_recebidas():
    chamadas = []

    async def contracts_for(symbol):
        chamadas.append(("contracts_for", symbol))
        return {"error": {"message": "indisponivel"}}

    async def proposal_teste(symbol, stake):
        chamadas.append(("proposal_teste", symbol, stake))
        return {"error": {"message": "stake invalido"}}

    async def buy(*_args, **_kwargs):
        pytest.fail("nenhuma callback de compra deve ser chamada")

    resultado = await resolve_minimo_stake(
        SYMBOL, contracts_for=contracts_for, proposal_teste=proposal_teste, emit=lambda _linha: None
    )

    assert resultado == (Decimal("0.35"), "reserva")
    assert chamadas == [
        ("contracts_for", SYMBOL),
        ("proposal_teste", SYMBOL, Decimal("0.01")),
    ]
    assert callable(buy)
