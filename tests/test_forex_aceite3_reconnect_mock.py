"""Ensaio mock do aceite 3: websocket mock cai no meio, auto-reconnect com backoff, reassinatura exata 1x, sem compra duplicada (kernel one-shot) e sem contrato perdido no settlement. Offline, sem rede."""


import json
from decimal import Decimal

import pytest

from engine.data.stream.core import TickValidator
from engine.data.stream.supervisor import TransientDisconnect
from test_stream_supervisor import FakeClock, FakeConn, make_sup, tick, NOW as SNOW
from test_forex_decision_evidence import NOW
from test_forex_demo_dispatch_kernel import setup as kernel_setup, buy


@pytest.mark.asyncio
async def test_queda_no_meio_reconnect_com_backoff_sem_compra_duplicada(tmp_path):
    """Queda no meio do stream com auto-reconnect e backoff; sem compra duplicada."""
    con, ctx, binding, ref, ws, boundary, args, kernel = await kernel_setup(tmp_path)
    await kernel.dispatch_once()
    kernel.record_buy_receipt(buy(cid=804))

    clock = FakeClock()
    conn1 = FakeConn(
        [tick(symbol="frxEURUSD", epoch=SNOW - 1, req_id=1, sub="sub-1"), TransientDisconnect("rede_caiu")],
        clock=clock,
        auto_pong=True,
    )
    conn2 = FakeConn(
        [tick(symbol="frxEURUSD", epoch=SNOW - 1, req_id=2, sub="sub-2")],
        clock=clock,
        auto_pong=True,
    )
    sup, sleeps = make_sup([conn1, conn2], clock, heartbeat_s=30, first_data_timeout_s=5, stale_after_s=60)

    await sup.run(
        ["frxEURUSD"],
        validator=TickValidator({"frxEURUSD"}),
        should_stop=lambda: sup.stats.get("went_live") is True,
    )

    assert sup.stats["reconnects"] == 1
    assert sleeps == [5.0]
    ticks_frames = [s for s in conn2.sent if s.get("ticks") == "frxEURUSD"]
    assert len(ticks_frames) == 1

    with pytest.raises(ValueError, match="already_consumed"):
        await kernel.dispatch_once()
    assert len(ws.transport.sent) == 1
    state = con.execute("SELECT state, contract_id FROM order_intents").fetchone()
    assert state == ("bought_unrecorded", 804)
    con.close()


@pytest.mark.asyncio
async def test_contrato_comprado_antes_da_queda_nao_se_perde_no_settlement(tmp_path):
    """Contrato comprado antes da queda reconcilia intacto apos reconnect."""
    con, ctx, binding, ref, ws, boundary, args, kernel = await kernel_setup(tmp_path)
    await kernel.dispatch_once()
    kernel.record_buy_receipt(buy(cid=804))

    clock = FakeClock()
    conn1 = FakeConn([TransientDisconnect("rede_caiu")], clock=clock, auto_pong=True)
    conn2 = FakeConn(
        [tick(symbol="frxEURUSD", epoch=SNOW - 1, req_id=2, sub="sub-2")],
        clock=clock,
        auto_pong=True,
    )
    sup, _ = make_sup([conn1, conn2], clock, heartbeat_s=30, first_data_timeout_s=5, stale_after_s=60)

    await sup.run(
        ["frxEURUSD"],
        validator=TickValidator({"frxEURUSD"}),
        should_stop=lambda: sup.stats.get("went_live") is True,
    )
    assert sup.stats["reconnects"] == 1

    raw = json.dumps(
        dict(
            req_id=8,
            msg_type="profit_table",
            profit_table=dict(
                count=1,
                transactions=[
                    dict(
                        contract_id=804,
                        transaction_id=902,
                        buy_price=1,
                        sell_price="1.80",
                        purchase_time=NOW // 1000,
                        sell_time=NOW // 1000 + 900,
                    )
                ],
            ),
        )
    )
    ev = kernel.reconcile_profit_table(raw, request_id=8, observed_ms=NOW + 910000)
    assert ev.status == "WIN" and ev.profit == Decimal(".80")

    assert con.execute("SELECT state, contract_id FROM order_intents").fetchone() == ("bought_unrecorded", 804)
    assert len(ws.transport.sent) == 1
    con.close()
