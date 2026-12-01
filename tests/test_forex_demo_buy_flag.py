"""Testes da flag de compra DEMO explícita (default OFF, sem cache, authority none)."""
import pytest

from engine.application.forex_dedicated_demo_session import DedicatedDemoPin
from engine.application.forex_demo_buy_flag import DemoBuyFlag

PIN = DedicatedDemoPin(expected_loginid="VRTC1234567", expected_currency="USD")
OTHER_PIN = DedicatedDemoPin(expected_loginid="VRTC9999999", expected_currency="USD")


def payload(loginid="VRTC1234567", **kw):
    base = {
        "loginid": loginid,
        "is_virtual": 1,
        "currency": "USD",
        "environment": "demo",
        "broker": "deriv",
    }
    base.update(kw)
    return base


def test_default_off_blocks():
    flag = DemoBuyFlag()
    assert flag.enabled is False
    r = flag.evaluate(session_payload=payload())
    assert r.allowed is False
    assert set(r.reasons) == {"buy_flag_disabled"}
    assert r.authority == "none"


def test_enable_requires_exact_pin_type():
    flag = DemoBuyFlag()
    for bad in (None, "pin", 42, object()):
        with pytest.raises(TypeError):
            flag.enable(pin=bad, session_payload=payload())
    assert flag.enabled is False


def test_enable_rejects_real_or_wrong_account():
    flag = DemoBuyFlag()
    with pytest.raises(ValueError, match="dedicated_demo_session_required"):
        flag.enable(pin=PIN, session_payload=payload(is_virtual=0))
    with pytest.raises(ValueError, match="dedicated_demo_session_required"):
        flag.enable(pin=PIN, session_payload=payload(loginid="VRTC9999999"))
    assert flag.enabled is False


def test_enable_ok_then_evaluate_ok():
    flag = DemoBuyFlag()
    flag.enable(pin=PIN, session_payload=payload())
    assert flag.enabled is True
    r = flag.evaluate(session_payload=payload())
    assert r.allowed is True
    assert r.authority == "none"


def test_evaluate_revalidates_current_payload():
    flag = DemoBuyFlag()
    flag.enable(pin=PIN, session_payload=payload())
    r = flag.evaluate(session_payload=payload(loginid="VRTC9999999"))
    assert r.allowed is False
    assert "account_mismatch" in r.reasons
    r = flag.evaluate(session_payload=payload(is_virtual=0))
    assert r.allowed is False
    assert "not_virtual_demo" in r.reasons


def test_enable_twice_replaces_pin_only_after_validation():
    flag = DemoBuyFlag()
    flag.enable(pin=PIN, session_payload=payload())
    with pytest.raises(ValueError, match="dedicated_demo_session_required"):
        flag.enable(pin=OTHER_PIN, session_payload=payload())
    assert flag.evaluate(session_payload=payload()).allowed is True
    flag.enable(pin=OTHER_PIN, session_payload=payload(loginid="VRTC9999999"))
    assert flag.evaluate(session_payload=payload()).allowed is False


def test_disable_blocks_again():
    flag = DemoBuyFlag()
    flag.enable(pin=PIN, session_payload=payload())
    flag.disable()
    assert flag.enabled is False
    r = flag.evaluate(session_payload=payload())
    assert r.allowed is False
    assert set(r.reasons) == {"buy_flag_disabled"}


def test_enabled_is_strict_bool():
    flag = DemoBuyFlag()
    assert type(flag.enabled) is bool
    flag.enable(pin=PIN, session_payload=payload())
    assert type(flag.enabled) is bool
