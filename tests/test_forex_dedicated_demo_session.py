"""Testes do pin de sessão DEMO dedicada (puro, fail-closed, authority none)."""
import pytest

from engine.application.forex_dedicated_demo_session import (
    DedicatedDemoPin,
    DedicatedSessionDecision,
    validate_dedicated_demo_session,
)

PIN = DedicatedDemoPin(expected_loginid="VRTC1234567", expected_currency="USD")


def payload(**kw):
    base = {
        "loginid": "VRTC1234567",
        "is_virtual": 1,
        "currency": "USD",
        "environment": "demo",
        "broker": "deriv",
    }
    base.update(kw)
    return base


def reasons(result):
    assert isinstance(result, DedicatedSessionDecision)
    assert result.authority == "none"
    return set(result.reasons)


def test_pin_ok_authority_none():
    r = validate_dedicated_demo_session(payload(), pin=PIN)
    assert r.allowed is True
    assert r.reasons == ()
    assert r.authority == "none"
    assert r.diagnostic() == {"allowed": True, "reasons": [], "authority": "none"}


def test_wrong_loginid():
    r = validate_dedicated_demo_session(payload(loginid="VRTC9999999"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"account_mismatch"}


def test_real_account_zero_and_bool_true_rejected():
    r = validate_dedicated_demo_session(payload(is_virtual=0), pin=PIN)
    assert r.allowed is False and reasons(r) == {"not_virtual_demo"}
    r = validate_dedicated_demo_session(payload(is_virtual=True), pin=PIN)
    assert r.allowed is False and reasons(r) == {"not_virtual_demo"}


def test_missing_field():
    p = payload()
    del p["currency"]
    r = validate_dedicated_demo_session(p, pin=PIN)
    assert r.allowed is False and reasons(r) == {"missing_fields"}


def test_extra_field():
    r = validate_dedicated_demo_session(payload(note="x"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"unknown_fields"}


def test_secret_like_field():
    r = validate_dedicated_demo_session(payload(api_token="x"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"secret_like_field"}


def test_payload_not_dict():
    for bad in (None, "VRTC1234567", 1, [1], ("a",)):
        r = validate_dedicated_demo_session(bad, pin=PIN)
        assert r.allowed is False
        assert r.authority == "none"


def test_loginid_without_vrtc_prefix():
    # t1e (decisão registrada): prefixo diferente NAO reprova por si; o que
    # reprova aqui e o id nao bater com o pin.
    r = validate_dedicated_demo_session(payload(loginid="CR1234567"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"account_mismatch"}


def test_loginid_vrw_dot_aceitos_quando_resposta_prova_demo():
    # t1e (decisão registrada): contas novas de wallet demo podem vir VRW
    # (ou DOT na API nova); com is_virtual=1 + USD + id==pin, APROVA.
    for novo in ("VRW987654", "DOT-ab_12"):
        pin_novo = DedicatedDemoPin(expected_loginid=novo,
                                    expected_currency="USD")
        r = validate_dedicated_demo_session(payload(loginid=novo),
                                            pin=pin_novo)
        assert r.allowed is True and r.reasons == ()


def test_currency_mismatch():
    r = validate_dedicated_demo_session(payload(currency="EUR"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"currency_mismatch"}


def test_environment_not_demo():
    r = validate_dedicated_demo_session(payload(environment="real"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"environment_not_demo"}


def test_broker_mismatch():
    r = validate_dedicated_demo_session(payload(broker="other"), pin=PIN)
    assert r.allowed is False and reasons(r) == {"broker_mismatch"}


def test_invalid_pin_raises():
    # t1e: pin invalido = forma quebrada (vazio, longo, caractere
    # estranho), NAO prefixo fora do VRTC.
    for ruim in ("", None, "V1", "CR 123", "VRTC" + "1" * 40):
        with pytest.raises(ValueError):
            DedicatedDemoPin(expected_loginid=ruim, expected_currency="USD")
    with pytest.raises(ValueError):
        DedicatedDemoPin(expected_loginid="VRTC1234567", expected_currency="")
    broken = DedicatedDemoPin(expected_loginid="VRTC1234567", expected_currency="USD")
    object.__setattr__(broken, "expected_loginid", "CR 123")
    with pytest.raises(ValueError):
        validate_dedicated_demo_session(payload(), pin=broken)


def test_diagnostic_never_contains_loginid():
    r = validate_dedicated_demo_session(payload(loginid="VRTC9999999"), pin=PIN)
    d = r.diagnostic()
    assert "VRTC" not in str(d)
    assert "9999999" not in str(d)
