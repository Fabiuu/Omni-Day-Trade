import json
from decimal import Decimal
import pytest

from engine.data.forex_proposal import DerivForexProposal, ProposalError, STAKE
from test_forex_proposal import (
    FAKE_ACCOUNT_ID,
    FakeTransport,
    MutableSession,
    VALID_SNAPSHOT,
)
import time


def make(handler, stake=Decimal("1")):
    kwargs = {
        "transport": FakeTransport(handler),
        "session_state": MutableSession(VALID_SNAPSHOT.copy()),
        "clock": time.monotonic,
    }
    kwargs["stake_usd"] = stake
    kwargs["account_id"] = FAKE_ACCOUNT_ID
    adapter = DerivForexProposal(**kwargs)
    return adapter, kwargs["transport"]


def response(request, ask, payout):
    return {
        "msg_type": "proposal",
        "req_id": request["req_id"],
        "echo_req": dict(request),
        "proposal": {
            "id": "pid-s",
            "ask_price": ask,
            "payout": payout,
            "underlying_symbol": request["underlying_symbol"],
            "contract_type": request["contract_type"],
        },
    }


@pytest.mark.asyncio
async def test_stake_1_explicito_amount_1_no_request():
    async def handler(request):
        return response(request, 1, "1.85")

    adapter, transport = make(handler)
    quote = await adapter.quote("frxEURUSD", "CALL")

    assert transport.requests[0]["amount"] == 1
    assert type(transport.requests[0]["amount"]) is int
    assert json.dumps(transport.requests[0]).count('"amount": 1,') == 1
    assert quote.stake == Decimal("1")
    assert quote.ask_price == Decimal("1")
    assert quote.payout_total == Decimal("1.85")


@pytest.mark.asyncio
async def test_stake_explicito_2_35_no_request_e_na_quote():
    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, transport = make(handler, stake=Decimal("2.35"))
    quote = await adapter.quote("frxEURUSD", "CALL")

    assert transport.requests[0]["amount"] == 2.35
    assert type(transport.requests[0]["amount"]) is float
    assert quote.stake == Decimal("2.35")
    assert quote.ask_price == Decimal("2.35")
    assert quote.payout_total == Decimal("4.00") / Decimal("2.35")


@pytest.mark.asyncio
async def test_ask_1_com_stake_2_35_e_recusado():
    async def handler(request):
        return response(request, 1, "1.85")

    adapter, _ = make(handler, stake=Decimal("2.35"))
    with pytest.raises(ProposalError, match="invalid_ask_price"):
        await adapter.quote("frxEURUSD", "CALL")


@pytest.mark.asyncio
async def test_freshness_aceita_quote_com_stake_2_35():
    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, _ = make(handler, stake=Decimal("2.35"))
    quote = await adapter.quote("frxEURUSD", "CALL")

    assert adapter.freshness(quote, "frxEURUSD", "CALL") == Decimal("4.00") / Decimal("2.35")


async def handler_any(request):
    return {}


@pytest.mark.parametrize("value", [
    1,
    2.35,
    "2.35",
    Decimal("0"),
    Decimal("-1"),
    Decimal("NaN"),
    Decimal("Infinity"),
    Decimal("-Infinity"),
    None,
], ids=[
    "int_1",
    "float_2_35",
    "str_2_35",
    "zero",
    "neg_1",
    "nan",
    "inf",
    "neg_inf",
    "none",
])
def test_construtor_recusa_stake_invalido(value):
    with pytest.raises(ValueError, match="stake_usd"):
        DerivForexProposal(
            transport=FakeTransport(handler_any),
            session_state=MutableSession(VALID_SNAPSHOT.copy()),
            stake_usd=value,
            account_id=FAKE_ACCOUNT_ID,
        )


def test_stake_padrao_e_o_decimal_1():
    assert STAKE == Decimal("1")
    assert type(STAKE) is Decimal


def test_stake_obrigatorio_sem_default():
    with pytest.raises(TypeError, match="stake_usd"):
        DerivForexProposal(FakeTransport(handler_any),
                           MutableSession(VALID_SNAPSHOT.copy()),
                           account_id=FAKE_ACCOUNT_ID)
    with pytest.raises(TypeError):
        DerivForexProposal(
            FakeTransport(handler_any),
            MutableSession(VALID_SNAPSHOT.copy()),
            time.monotonic,
            time.monotonic,
            Decimal("1"),
        )


@pytest.mark.parametrize("value", [Decimal("2.355"), Decimal("0.001"), Decimal("1.005")])
def test_construtor_recusa_stake_com_mais_de_2_casas(value):
    with pytest.raises(ValueError, match="at most 2 decimals"):
        DerivForexProposal(
            transport=FakeTransport(handler_any),
            session_state=MutableSession(VALID_SNAPSHOT.copy()),
            stake_usd=value,
            account_id=FAKE_ACCOUNT_ID,
        )


@pytest.mark.parametrize("value", [Decimal("1"), Decimal("2.35"), Decimal("2.350"), Decimal("0.01"), Decimal("10")])
def test_construtor_aceita_stake_ate_2_casas(value):
    adapter = DerivForexProposal(
        transport=FakeTransport(handler_any),
        session_state=MutableSession(VALID_SNAPSHOT.copy()),
        stake_usd=value,
        account_id=FAKE_ACCOUNT_ID,
    )
    assert adapter._stake_usd == value


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stake,amount,expected_type",
    [
        (Decimal("1"), 1, int),
        (Decimal("2"), 2, int),
        (Decimal("2.35"), 2.35, float),
        (Decimal("0.35"), 0.35, float),
    ],
)
async def test_amount_json_inteiro_e_fracionario(stake, amount, expected_type):
    async def handler(request):
        return response(request, str(stake), "4.00")

    adapter, transport = make(handler, stake=stake)
    await adapter.quote("frxEURUSD", "CALL")

    assert type(transport.requests[0]["amount"]) is expected_type
    assert transport.requests[0]["amount"] == amount


@pytest.mark.asyncio
async def test_amount_2_35_serializa_exatamente_2_35_no_json():
    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, transport = make(handler, stake=Decimal("2.35"))
    await adapter.quote("frxEURUSD", "CALL")

    serialized = json.dumps(transport.requests[0])
    assert '"amount": 2.35' in serialized
    assert json.loads(serialized)["amount"] == 2.35


@pytest.mark.asyncio
async def test_amount_quantiza_centavos():
    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, transport = make(handler, stake=Decimal("2.350"))
    await adapter.quote("frxEURUSD", "CALL")

    serialized = json.dumps(transport.requests[0])
    assert transport.requests[0]["amount"] == 2.35
    assert '"amount": 2.35' in serialized


@pytest.mark.asyncio
async def test_freshness_recusa_quote_adulterada_com_stake_diferente():
    from dataclasses import replace

    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, _ = make(handler, stake=Decimal("2.35"))
    quote = await adapter.quote("frxEURUSD", "CALL")
    tampered = replace(quote, stake=Decimal("1"))
    adapter._issued[("frxEURUSD", "CALL")] = tampered
    with pytest.raises(ProposalError, match="invalid_quote_fields"):
        adapter.freshness(tampered, "frxEURUSD", "CALL")


@pytest.mark.asyncio
async def test_freshness_recusa_quote_adulterada_com_ask_diferente():
    from dataclasses import replace

    async def handler(request):
        return response(request, "2.35", "4.00")

    adapter, _ = make(handler, stake=Decimal("2.35"))
    quote = await adapter.quote("frxEURUSD", "CALL")
    tampered = replace(quote, ask_price=Decimal("1"), payout_total=Decimal("4.00"))
    adapter._issued[("frxEURUSD", "CALL")] = tampered
    with pytest.raises(ProposalError, match="invalid_quote_numbers"):
        adapter.freshness(tampered, "frxEURUSD", "CALL")
