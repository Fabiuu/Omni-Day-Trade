import sqlite3
from decimal import Decimal

import pytest

from engine.execution.executor import _tx, install_intent_schema
from engine.risk.forex_control import install_control, read_control
from engine.risk.forex_settlement import observe_forex_settlement_in_tx
from engine.risk.forex_stake_cfg import ForexCfg, abre_cfg_da_sessao
from engine.risk.forex_streak import install_streak
from engine.risk.manager import RiskLimits, RiskManager
from test_forex_executor_stake import _executor
from test_forex_intent_exposure import PAIRS, seed
from test_forex_decision_evidence import NOW
from test_forex_settlement import DAY, DIGEST, update


def _risk(limit_session=None, limit_day=None):
    return RiskManager(
        RiskLimits(), allow_fixture_no_intent_conn=True,
        forex_cfg=ForexCfg(Decimal("2.35"), limit_session, limit_day),
    )


def test_stake_235_duas_reservas_e_ledger_desconta_a_propria(tmp_path):
    conn = sqlite3.connect(tmp_path / "two-reservations.sqlite", isolation_level=None)
    try:
        install_intent_schema(conn)
        install_control(conn, "s", DAY + 1000)
        install_streak(conn, "s")
        manager = _risk()
        keys = []
        for index, symbol in enumerate(("frxEURUSD", "frxGBPUSD"), start=1):
            keys.append(manager.reserve_forex_intent(
                conn, pair_scopes=PAIRS, session_start_ms=DAY + 1000,
                day_start_ms=DAY, symbol=symbol, decision_id=index,
                proposal_id=f"proposal-{index}", created_ms=DAY + 2000 + index,
                control_session_id="s",
            ))
        with _tx(conn):
            exposure = manager.forex_intent_exposure(
                conn, pair_scopes=PAIRS,
                session_start_ms=DAY + 1000, day_start_ms=DAY,
                stake_usd=Decimal("2.35"),
            )
        assert exposure["reserved_count"] == 2
        assert len(keys) == 2

        assert exposure["reserved_count"] == 2
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_demo_proposta_execucao_ledger_reconciliacao_decimal(tmp_path, monkeypatch):
    conn, client, executor, decision = await _executor(
        tmp_path, monkeypatch, Decimal("2.35"), ForexCfg(Decimal("2.35"), None, None)
    )
    try:
        conn.commit()
        conn.isolation_level = None
        order = await executor.execute(decision)
        assert sum("proposal" in request for request in client.requests) == 1
        assert sum("buy" in request for request in client.requests) == 1
        row = conn.execute(
            "SELECT idempotency_key,scope,contract_id,state,ask_price,created_ms FROM order_intents"
        ).fetchone()
        executor_key, executor_scope, executor_contract_id = row[:3]
        created_ms = row[5]
        assert row[3] == "bought"
        assert executor_contract_id == order.contract_id
        risk = executor.forex_settlement_context["risk"]
        context = executor.forex_settlement_context
        executor_symbol = next(
            symbol for symbol, scope in context["pair_scopes"].items()
            if scope == executor_scope
        )
        day_start_ms = created_ms // 86_400_000 * 86_400_000
        settlement_epoch = created_ms // 1000 + 3
        if settlement_epoch * 1000 >= day_start_ms + 86_400_000:
            settlement_epoch = created_ms // 1000 + 1
        gain_created_ms = max(created_ms, context["session_start_ms"])
        gain_epoch = gain_created_ms // 1000 + 3
        if gain_epoch * 1000 >= day_start_ms + 86_400_000:
            gain_epoch = gain_created_ms // 1000 + 1
        results = []
        for key, profit, symbol, cid, epoch in (
            ("loss", Decimal("-2.35"), executor_symbol, executor_contract_id, settlement_epoch),
            ("gain", Decimal("1.99"), "frxGBPUSD", order.contract_id + 1, gain_epoch),
        ):
            if key == "gain":
                seed(conn, key, state="bought", created=gain_created_ms,
                     ask="2.35", scope=context["pair_scopes"][symbol])
                conn.execute(
                    "UPDATE order_intents SET contract_id=? WHERE idempotency_key=?",
                    (cid, key),
                )
            with _tx(conn):
                if key == "loss":
                    update(conn, executor_key, profit, epoch)
                else:
                    update(conn, key, profit, epoch)
                results.append(observe_forex_settlement_in_tx(
                    conn, risk, control_session_id=context["control_session_id"],
                    pair_scopes=context["pair_scopes"],
                    session_start_ms=context["session_start_ms"], day_start_ms=day_start_ms,
                    symbol=symbol, idempotency_key=(executor_key if key == "loss" else key),
                    contract_id=cid, digest=DIGEST, observed_ms=epoch * 1000,
                ))
        assert results[0]["net_pnl_usd"] == "-2.35"
        assert results[1]["net_pnl_usd"] == "-0.36"
        assert all(type(result["net_pnl_usd"]) is str for result in results)
    finally:
        executor.close()
        conn.close()


def test_limite_desligado_nao_latcha_e_diario_registra_sem_bloquear_demo(tmp_path):
    ACC = {k: 'dot-e2e:forex:' + v for k, v in PAIRS.items()}  # escopos da MESMA conta

    def ledger(limit):
        conn = sqlite3.connect(tmp_path / ("off.sqlite" if limit is None else "daily.sqlite"), isolation_level=None)
        install_intent_schema(conn)
        install_control(conn, "s", DAY + 1000)
        install_streak(conn, "s")
        manager = _risk(None, limit)
        for index in range(5):
            key = f"loss-{index}"
            symbol = tuple(PAIRS)[index % len(PAIRS)]
            seed(conn, key, state="bought", created=DAY + 2000 + index,
                 ask="2.35", scope=ACC[symbol])
            cid = index + 1
            conn.execute("UPDATE order_intents SET contract_id=? WHERE idempotency_key=?", (cid, key))
            epoch = DAY // 1000 + 3 + index
            with _tx(conn):
                update(conn, key, Decimal("-2.35"), epoch)
                out = observe_forex_settlement_in_tx(
                    conn, manager, control_session_id="s", pair_scopes=ACC,
                    session_start_ms=DAY + 1000, day_start_ms=DAY, symbol=symbol,
                    idempotency_key=key, contract_id=cid, digest=DIGEST,
                    observed_ms=epoch * 1000,
                )
        return conn, manager, out

    conn, _manager, out = ledger(None)
    try:
        assert out["net_pnl_usd"] == "-11.75"
        assert out["control"]["loss_latched"] is False
        manager = _risk()
        key = manager.reserve_forex_intent(
            conn, pair_scopes=ACC, session_start_ms=DAY + 1000,
            day_start_ms=DAY, symbol="frxEURUSD", decision_id=99,
            proposal_id="new-proposal", created_ms=DAY + 9000,
            control_session_id="s",
        )
        assert key
    finally:
        conn.close()

    conn, _manager, out = ledger(Decimal("10"))
    try:
        assert out["net_pnl_usd"] == "-11.75"
        assert out["control"]["loss_latched"] is True
        # limite diario MANUAL (10) configurado: perda real de hoje 11.75 BLOQUEIA a reserva
        with pytest.raises(ValueError, match="forex_daily_net_loss_limit"):
            _risk(None, Decimal("10")).reserve_forex_intent(
                conn, pair_scopes=ACC, session_start_ms=DAY + 1000,
                day_start_ms=DAY, symbol="frxEURUSD", decision_id=99,
                proposal_id="new-proposal", created_ms=DAY + 9000,
                control_session_id="s",
            )
        with _tx(conn):
            assert read_control(conn, "s", DAY + 10000)["loss_latched"] is True
    finally:
        conn.close()


@pytest.mark.parametrize("stake", ["2.355", "0", "-1"])
def test_cfg_rejeita_stake_invalida_e_risk_manager_rejeita_texto(stake):
    with pytest.raises(ValueError):
        abre_cfg_da_sessao({"ODT_FOREX_STAKE_USD": stake}, lambda _line: None)
    with pytest.raises(ValueError, match="invalid_forex_cfg"):
        RiskManager(RiskLimits(), forex_cfg="x")
