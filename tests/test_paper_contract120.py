"""PaperConfig 120 explícito (contract120): expiry exato, isolamento 60/120."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from engine.backtest.paper_rise_fall import (PaperConfig, PaperEntry, MarketSpot,
                                             settle_paper)

NOW = datetime(2026, 11, 8, 12, 0, 0, tzinfo=timezone.utc)


def spot(at, price=100.0):
    return MarketSpot("R_100", at, price, "evidence:test")


def entry(duration_s):
    return PaperEntry(PaperConfig(duration_s=duration_s), "rise",
                      NOW - timedelta(seconds=1), spot(NOW), "decision:test")


def test_120_aceito_e_expiry_exato():
    e = entry(120)
    assert e.config.duration_s == 120
    assert e.expiry_at == NOW + timedelta(seconds=120)
    assert e.config.execution_profile == "deriv_demo_rise_fall_120_v1"


def test_60_inalterado():
    e = entry(60)
    assert e.expiry_at == NOW + timedelta(seconds=60)
    assert e.config.execution_profile == "deriv_demo_rise_fall_60_v1"


def test_outras_duracoes_recusadas():
    for bad in (1, 61, 119, 121, 300, True, 120.0):
        with pytest.raises(ValueError):
            PaperConfig(duration_s=bad)


def test_settle_120_exige_spot_exato_no_expiry_120():
    e = entry(120)
    r = settle_paper(e, spot(NOW + timedelta(seconds=60), 101.0))
    assert r["status"] == "unavailable" and r["reason"] == "exit_timestamp_mismatch"
    r = settle_paper(e, spot(NOW + timedelta(seconds=120), 101.0))
    assert r["status"] == "evaluated_paper" and r["won"] is True
    assert r["duration_s"] == 120
    assert r["execution_profile"] == "deriv_demo_rise_fall_120_v1"
    assert r["calibrated"] is False and r["broker_settlement_verified"] is False


def test_60_e_120_nao_se_misturam():
    e60, e120 = entry(60), entry(120)
    # spot no expiry de 60 não liquida o contrato de 120
    assert settle_paper(e120, spot(NOW + timedelta(seconds=60), 101.0))["won"] is None
    # spot no expiry de 120 não liquida o contrato de 60
    assert settle_paper(e60, spot(NOW + timedelta(seconds=120), 101.0))["won"] is None
    r60 = settle_paper(e60, spot(NOW + timedelta(seconds=60), 99.0))
    assert r60["won"] is False and r60["duration_s"] == 60
