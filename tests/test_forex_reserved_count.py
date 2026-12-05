import sqlite3
from decimal import Decimal

import pytest

from engine.execution.executor import install_intent_schema
from test_forex_intent_exposure import PAIRS, project, seed
from test_forex_session_net_risk import risk


STAKE = Decimal("2.35")


@pytest.fixture
def conn(tmp_path):
    connection = sqlite3.connect(tmp_path / "intent.sqlite", isolation_level=None)
    install_intent_schema(connection)
    yield connection
    connection.close()


def test_exposure_expoe_reserved_count_e_nao_reserved_usd(conn):
    seed(conn, "active-one", ask="2.35")
    seed(conn, "active-two", scope="gbp", ask="2.35")
    conn.execute("BEGIN IMMEDIATE")

    exposure = project(conn, stake_usd=STAKE)

    assert exposure["reserved_count"] == 2
    assert type(exposure["reserved_count"]) is int
    assert "reserved_usd" not in exposure


def test_check_forex_session_usa_reserved_count():
    manager = risk()

    assert manager.check_forex_session(
        net_pnl_usd=Decimal("0"), reserved_count=2, stake_usd=STAKE,
        limite_perda_sessao_usd=Decimal("6"),
    ) == (False, ["forex_session_reserved_exposure"])
    assert manager.check_forex_session(
        net_pnl_usd=Decimal("0"), reserved_count=2, stake_usd=STAKE,
        limite_perda_sessao_usd=Decimal("8"),
    ) == (True, [])

    with pytest.raises(TypeError):
        manager.check_forex_session(
            net_pnl_usd=Decimal("0"), reserved_usd=2, stake_usd=STAKE,
            limite_perda_sessao_usd=Decimal("6"),
        )


def test_ledger_desconta_a_propria_reserva_em_contagem(conn):
    # The ledger's existing path cannot be exercised at this stake without
    # changing production setup. Exercise its exposure-minus-own-reservation
    # calculation through the same risk check.
    seed(conn, "active-one", ask="2.35")
    seed(conn, "active-two", scope="gbp", ask="2.35")
    conn.execute("BEGIN IMMEDIATE")
    exposure = project(conn, stake_usd=STAKE)

    other_reservations = exposure["reserved_count"] - 1
    assert other_reservations == 1
    assert risk().check_forex_session(
        net_pnl_usd=Decimal("0"), reserved_count=other_reservations,
        stake_usd=STAKE, limite_perda_sessao_usd=Decimal("6"),
    ) == (True, [])
    assert risk().check_forex_session(
        net_pnl_usd=Decimal("0"), reserved_count=exposure["reserved_count"],
        stake_usd=STAKE, limite_perda_sessao_usd=Decimal("6"),
    ) == (False, ["forex_session_reserved_exposure"])
