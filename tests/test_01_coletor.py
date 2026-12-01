"""Tarefa 01: coletor de ticks. Falham até a tarefa ser implementada."""
import pytest

from engine.data.deriv_client import DerivClient
from engine.data.tick_recorder import TickRecorder
from engine.models import Tick
from engine.storage import db


async def test_ping_via_call(fake_deriv_url):
    client = DerivClient(ws_url=fake_deriv_url, app_id=1089)
    await client.connect()
    try:
        resp = await client.call({"ping": 1})
        assert resp["msg_type"] == "ping"
        assert resp["ping"] == "pong"
    finally:
        await client.close()


async def test_authorize_exige_demo(fake_deriv_url):
    client = DerivClient(ws_url=fake_deriv_url, app_id=1089, token="token-falso-de-demo")
    await client.connect()
    try:
        resp = await client.authorize()
        assert resp["authorize"]["is_virtual"] == 1
    finally:
        await client.close()


async def test_subscribe_ticks_devolve_ticks(fake_deriv_url):
    client = DerivClient(ws_url=fake_deriv_url, app_id=1089)
    await client.connect()
    try:
        ticks: list[Tick] = []
        async for tick in client.subscribe_ticks("R_100"):
            ticks.append(tick)
            if len(ticks) >= 3:
                break
        assert len(ticks) == 3
        assert all(t.symbol == "R_100" for t in ticks)
        assert all(isinstance(t.epoch, int) and t.epoch > 0 for t in ticks)
        assert all(isinstance(t.quote, float) for t in ticks)
        assert ticks[0].epoch <= ticks[-1].epoch
    finally:
        await client.close()


async def test_recorder_grava_no_banco(fake_deriv_url, tmp_path):
    db_path = str(tmp_path / "robo.db")
    client = DerivClient(ws_url=fake_deriv_url, app_id=1089)
    recorder = TickRecorder(client=client, db_path=db_path, symbols=["R_100"])
    total = await recorder.run_once(max_ticks=5)
    assert total == 5
    conn = db.connect(db_path)
    assert db.count_rows(conn, "ticks") == 5
    row = conn.execute("SELECT symbol, epoch, quote, received_ms FROM ticks LIMIT 1").fetchone()
    assert row["symbol"] == "R_100" and row["quote"] > 0 and row["received_ms"] > 0
