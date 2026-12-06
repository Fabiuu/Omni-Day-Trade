"""Privacidade: loginid DEMO derivado em tempo de execucao (caminho B).

Nenhum loginid DEMO real fixo no codigo: o adapter e o transport
recebem o account_id injetado (obrigatorio, validado); o loginid real
vem da API Deriv via engine.api.config_local.derivar_loginid_demo
(token -> exatamente uma conta demo/USD/active, fail-closed). O
override opcional ODT_DEMO_ACCOUNT_ID (vazio por padrao) tem que
bater com a conta derivada. Testes usam so IDs falsos (DOTFAKE01).
"""

import asyncio
import re
from decimal import Decimal
from pathlib import Path

import pytest

from engine.api import config_local
from engine.application import omni_app_bootstrap
from engine.data.forex_proposal import DerivForexProposal, ProposalError
from engine.data.forex_proposal_transport import (
    DomainError,
    ReadOnlyDemoProposalTransport,
    REQUIRED_ENDPOINT,
)
from test_forex_proposal import (
    FAKE_ACCOUNT_ID,
    FakeWS,
    VALID_ACCOUNT,
    make_proposal_response,
)

FAKE = FAKE_ACCOUNT_ID
OUTRO_FAKE = "DOTFAKE02"
ENDPOINT = REQUIRED_ENDPOINT


def _session(account_id=FAKE):
    return {
        "account_id": account_id,
        "account_type": "demo",
        "currency": "USD",
        "status": "active",
        "endpoint": ENDPOINT,
        "generation": 1,
    }


def _adapter(account_id=FAKE, session=None):
    async def transport(req):
        return {"msg_type": "proposal", "req_id": req["req_id"],
                "proposal": {"id": "pid-123", "ask_price": 1,
                             "payout": "1.85"}}

    return DerivForexProposal(
        transport=transport,
        session_state=lambda: dict(session or _session(account_id)),
        clock=lambda: 100.0,
        stake_usd=Decimal("1"),
        account_id=account_id,
    )


# --- adapter: account_id obrigatorio e validado ---------------------------

def test_adapter_recusa_sem_account_id():
    with pytest.raises(TypeError, match="account_id"):
        DerivForexProposal(
            transport=lambda req: {},
            session_state=lambda: _session(),
            stake_usd=Decimal("1"),
        )


@pytest.mark.parametrize("bad", ["", " ", "DOT 1", "DOT/1", "x" * 129])
def test_adapter_recusa_account_id_invalido(bad):
    with pytest.raises(ValueError, match="account_id"):
        _adapter(account_id=bad)


@pytest.mark.asyncio
async def test_adapter_recusa_sessao_com_outro_account_id():
    adapter = _adapter(account_id=FAKE, session=_session(OUTRO_FAKE))
    with pytest.raises(ProposalError, match="wrong_account"):
        await adapter.quote("frxEURUSD", "CALL")


@pytest.mark.asyncio
async def test_adapter_aceita_account_id_injetado_igual_a_sessao():
    adapter = _adapter(account_id=FAKE)
    quote = await adapter.quote("frxEURUSD", "CALL")
    assert quote.account_id == FAKE


# --- transport: expected_account_id obrigatorio e validado -----------------

def test_transport_recusa_sem_expected_account_id():
    with pytest.raises(TypeError, match="expected_account_id"):
        ReadOnlyDemoProposalTransport(FakeWS(), VALID_ACCOUNT, ENDPOINT,
                                      read_only="1")


@pytest.mark.parametrize("bad", ["", " ", "DOT 1", "x" * 129])
def test_transport_recusa_expected_account_id_invalido(bad):
    with pytest.raises(ValueError, match="expected_account_id"):
        ReadOnlyDemoProposalTransport(
            FakeWS(), VALID_ACCOUNT, ENDPOINT, read_only="1",
            expected_account_id=bad)


def test_transport_recusa_conta_verificada_com_outro_account_id():
    conta_outra = dict(VALID_ACCOUNT, account_id=OUTRO_FAKE)
    with pytest.raises(ValueError, match="wrong_account"):
        ReadOnlyDemoProposalTransport(
            FakeWS(), conta_outra, ENDPOINT, read_only="1",
            expected_account_id=FAKE)


@pytest.mark.asyncio
async def test_transport_aceita_account_id_injetado_igual_a_conta():
    ws = FakeWS([make_proposal_response(1, "frxEURUSD", "CALL", "1.85")])
    transport = ReadOnlyDemoProposalTransport(
        ws, VALID_ACCOUNT, ENDPOINT, read_only="1",
        expected_account_id=FAKE)
    resp = await transport({"proposal": 1, "amount": 1, "basis": "stake",
                            "contract_type": "CALL", "currency": "USD",
                            "duration": 15, "duration_unit": "m",
                            "underlying_symbol": "frxEURUSD", "req_id": 1})
    assert resp["proposal"]["id"] == "pid-123"


# --- derivar_loginid_demo: override opcional ------------------------------

def _derivar(monkeypatch, override):
    monkeypatch.setattr(
        config_local, "_validar_token_deriv",
        lambda token: {"loginid": FAKE, "moeda": "USD"})
    env = {} if override is None else {"ODT_DEMO_ACCOUNT_ID": override}
    return config_local.derivar_loginid_demo("token", env=env)


def test_derivar_sem_override_usa_conta_derivada(monkeypatch):
    assert _derivar(monkeypatch, None) == FAKE


def test_derivar_override_vazio_usa_conta_derivada(monkeypatch):
    assert _derivar(monkeypatch, "") == FAKE


def test_derivar_override_so_espaco_usa_conta_derivada(monkeypatch):
    assert _derivar(monkeypatch, "   ") == FAKE


def test_derivar_override_igual_aceita(monkeypatch):
    assert _derivar(monkeypatch, FAKE) == FAKE


def test_derivar_override_divergente_fail_closed(monkeypatch):
    with pytest.raises(RuntimeError,
                       match="demo_account_id_override_diverge"):
        _derivar(monkeypatch, OUTRO_FAKE)


def test_bootstrap_validar_delega_para_derivar(monkeypatch):
    monkeypatch.setattr(
        config_local, "derivar_loginid_demo",
        lambda token: FAKE)
    assert omni_app_bootstrap._validar("token") == {
        "loginid": FAKE, "moeda": "USD"}


# --- guarda de PII: padrao DOT+8 digitos -----------------------------------

def _padrao_guarda():
    script = (Path(__file__).resolve().parents[1]
              / "scripts" / "pii_slug_guarda.sh").read_text(encoding="utf-8")
    match = re.search(r"grep -rniE '([^']+)'", script)
    assert match, "padrao da guarda nao encontrado no script"
    return re.compile(match.group(1), re.IGNORECASE)


def test_guarda_pii_flagra_dot_mais_8_digitos():
    padrao = _padrao_guarda()
    # Literal construido em partes: o arquivo de teste nao pode conter
    # DOT+8 digitos, senao a propria guarda o sinaliza.
    assert padrao.search("account_id = '" + "DOT" + "12345678" + "'")


def test_guarda_pii_nao_flagra_id_falso():
    padrao = _padrao_guarda()
    assert not padrao.search('account_id = "DOTFAKE01"')


# --- hostname: comentario virou 'PC de produção' ---------------------------

def test_fixture_sem_hostname_do_pc():
    texto = (Path(__file__).resolve().parents[1]
             / "tests" / "fixtures" / "omni_live_schema.sql").read_text(
                 encoding="utf-8")
    assert "RECEPCAO01" not in texto
    assert "PC de produção" in texto.splitlines()[0]
