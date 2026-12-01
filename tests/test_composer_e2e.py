"""E2E OFFLINE de caminho unico, em processo, broker de FIXTURE (fixture_only). Sem rede (socket bloqueado),
sem Deriv. Prova o encadeamento prepare -> plan -> executor F16 -> settlement -> backup -> restore -> mesma
partida. NAO e prova operacional, nao libera compra."""
import asyncio
import gzip
import io
import os
import socket
import sqlite3
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
from test_executor_intent import SettleBroker, new_decision
from engine.application.composer import plan_recovery, prepare_database, purchase_gate
from engine.execution.executor import Executor, open_intent_conn
from engine.jobs.backup import export_database
from engine.storage.db import connect


class B(SettleBroker):
    fixture_only = True


def test_e2e_offline_caminho_unico(tmp_path, monkeypatch):
    def no_net(*a, **k):
        raise AssertionError("rede proibida no E2E offline")
    monkeypatch.setattr(socket.socket, "connect", no_net)
    monkeypatch.setattr(socket, "create_connection", no_net)

    db = str(tmp_path / "e2e.db")
    rep = prepare_database(db, environment="demo")
    assert rep["install_kind"] == "fresh" and rep["pending_intents"] == 0 and rep["purchases_enabled"] is False
    plan = plan_recovery(db)
    assert plan["pending"] == 0 and plan["auto_resolution"] is False
    assert purchase_gate(rep)[0] is False                      # gate segue bloqueado mesmo sem pendencias

    conn = connect(db)
    broker = B("ok")
    ex = Executor(broker, conn, intent_conn=open_intent_conn(db, 200))
    order = asyncio.run(ex.execute(new_decision(conn, 1)))
    assert len(broker.buys()) == 1                             # unico buy: fixture local
    asyncio.run(ex.wait_result(order))
    c = sqlite3.connect(db)
    assert [r[0] for r in c.execute("SELECT state FROM order_intents")] == ["settled"]
    assert c.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
    epoch = c.execute("SELECT value FROM engine_state WHERE key='cut_epoch_signal_id'").fetchone()
    c.close()
    conn.close()
    assert plan_recovery(db)["pending"] == 0

    with redirect_stdout(io.StringIO()):
        art = export_database(db, str(tmp_path / "bk"), keep=3)
    restored = str(tmp_path / "restored.db")
    with gzip.open(art, "rb") as s, open(restored, "wb") as o:
        o.write(s.read())
    rep2 = prepare_database(restored, environment="demo")      # restore passa pela MESMA partida
    assert rep2["install_kind"] == "f16" and rep2["pending_intents"] == 0
    c = sqlite3.connect(restored)
    assert c.execute("SELECT value FROM engine_state WHERE key='cut_epoch_signal_id'").fetchone() == epoch
    assert [r[0] for r in c.execute("SELECT state FROM order_intents")] == ["settled"]
    assert c.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
    c.close()
    assert purchase_gate(rep2)[0] is False
    assert rep2["network_calls"] == 0 and rep2["orders_sent"] == 0
