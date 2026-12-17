"""Fumaça dos contratos GET da API sem servidor, socket ou rede."""
from __future__ import annotations

import json
import sqlite3

import pytest

from engine.api import main
from engine.health import HealthReporter, build_app
from engine.storage.db import SCHEMA_PATH


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "api.sqlite"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    conn.close()

    opened = []

    def open_db():
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        opened.append(connection)
        return connection

    monkeypatch.setattr(main, "_db", open_db)
    yield path
    for connection in opened:
        connection.close()


def snapshot(path):
    with sqlite3.connect(path) as conn:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )]
        return {table: conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
                for table in tables}


def assert_report_rows(rows):
    assert isinstance(rows, list)
    for row in rows:
        assert isinstance(row, dict)
        assert isinstance(row["agent_name"], str)
        assert isinstance(row["regime"], str)
        assert isinstance(row["eligible"], int)
        assert isinstance(row["correct"], int)
        assert isinstance(row["accuracy"], (int, float))
        assert isinstance(row["acuracia_7d"], (int, float))
        assert isinstance(row["acuracia_30d"], (int, float))
        assert isinstance(row["state"], str)


def test_get_handlers_contracts_and_are_read_only(db):
    reporter = HealthReporter()
    reporter.started_at -= 3.5
    reporter.last_activity_at -= 1.25
    reporter.set_ws(True)
    reporter.mode = "OBSERVE"
    health_app = build_app(reporter)
    health = next(route.endpoint for route in health_app.routes
                  if getattr(route, "path", None) == "/health")()
    assert health["status"] == "ok"
    assert isinstance(health["uptime_s"], int)
    assert isinstance(health["ws_connected"], bool)
    assert isinstance(health["mode"], str)
    assert isinstance(health["last_activity_age_s"], (int, float))
    root = next(route.endpoint for route in health_app.routes
                if getattr(route, "path", None) == "/")()
    assert isinstance(root, str) and root

    # Caminhos sem dados também fazem parte do contrato.
    empty_before = snapshot(db)
    assert set(main.live()) == {"operation", "for", "against",
                                "speech_balloons"}
    assert main.live() == {"operation": None, "for": [], "against": [],
                           "speech_balloons": []}
    assert main.scoreboard()["agents"] == []
    assert main.scoreboard()["view"] == "focused"
    assert main.curve() == {"points": []}
    assert main.curve(symbol="R_100", hour=12) == {"points": []}
    assert main.agents_accuracy()["agents"] == []
    assert main.agents_accuracy(regime="trend", agent_name="sem-historico")["agents"]
    assert main.agents_promotions()["events"] == []
    empty_report = main.agents_relatorio_diario()
    assert set(empty_report) == {"agents", "resumo", "view", "evaluation_scope"}
    assert isinstance(empty_report["resumo"], str)
    assert_report_rows(empty_report["agents"])
    status = main.status()
    assert isinstance(status["running"], bool) and isinstance(status["mode"], str)
    for key in ("trades_today", "wins_today", "daily_loss"):
        assert isinstance(status[key], (int, float))
    assert set(status["remaining"]) == {"trades", "daily_loss"}
    assert all(isinstance(value, (int, float)) for value in status["remaining"].values())
    assert snapshot(db) == empty_before

    with sqlite3.connect(db) as conn:
        signal = conn.execute(
            "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1,'trend','{}')"
        ).lastrowid
        conn.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,1,.8,'fixture')",
                     (signal, "fixture-agent"))
        decision = conn.execute(
            "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) "
            "VALUES(?,'CALL',.9,60,1,1,'[]')", (signal,)
        ).lastrowid
        conn.execute("INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) "
                     "VALUES(?,1,1,1,60,'won')", (decision,))
        conn.execute("INSERT INTO agent_scores VALUES('fixture-agent','trend',2,1)")
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'promotion',?)", (
            json.dumps({"agent_name": "fixture-agent", "regime": "trend", "eligible": 3,
                        "correct": 2, "accuracy": 2 / 3}),
        ))
        conn.commit()

    before = snapshot(db)
    live = main.live()
    assert isinstance(live["operation"], dict)
    assert {"id", "symbol", "direction", "approved", "regime", "epoch"} <= set(live["operation"])
    assert all(isinstance(item, dict) for item in live["for"] + live["against"])
    board = main.scoreboard(view="legacy")
    assert isinstance(board["agents"], list)
    assert all(isinstance(item, dict) and isinstance(item["agent"], str)
               and isinstance(item["scenario"], str) and isinstance(item["weight"], (int, float))
               and isinstance(item["wins"], int) and isinstance(item["losses"], int)
               for item in board["agents"])
    assert len(main.curve()["points"]) == 1
    filtered_curve = main.curve(symbol="R_100", hour=0)
    assert isinstance(filtered_curve["points"], list)
    assert all(isinstance(point["decision_id"], int) and point["result"] is None
               for point in main.curve()["points"])
    accuracy = main.agents_accuracy(regime="trend", agent_name="fixture-agent")
    assert set(accuracy) == {"agents", "view", "evaluation_scope"}
    assert_report_rows(accuracy["agents"])
    assert all(isinstance(item["weight"], (int, float)) for item in accuracy["agents"])
    promotions = main.agents_promotions(agent_name="fixture-agent", regime="trend")
    assert set(promotions) == {"events", "view", "evaluation_scope"}
    for event in promotions["events"]:
        assert isinstance(event, dict)
        assert isinstance(event["id"], int) and isinstance(event["kind"], str)
        assert isinstance(event["agent_name"], str) and isinstance(event["regime"], str)
        assert isinstance(event["eligible"], int) and isinstance(event["correct"], int)
        assert isinstance(event["accuracy"], (int, float))
    report = main.agents_relatorio_diario()
    assert set(report) == {"agents", "resumo", "view", "evaluation_scope"} and isinstance(report["resumo"], str)
    assert_report_rows(report["agents"])
    assert all("ultima_transicao" in item for item in report["agents"])
    assert snapshot(db) == before
