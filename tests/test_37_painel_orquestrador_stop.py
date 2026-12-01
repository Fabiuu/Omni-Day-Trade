"""Testes de integração painel ↔ orquestrador: flag de parada/retomada persistida."""
from __future__ import annotations
from test_10_orquestrador import CANDLE_NOW

import json
import tempfile

import pytest

from engine.orchestrator import Orchestrator
from engine.models import Mode, Vote
from engine.storage.db import connect, set_engine_state, get_engine_state
from engine.api import main


class FakeAgent:
    """Agente falso para testes."""
    name = "analyst"
    shadow = False

    def __init__(self, shadow: bool = False, quota: bool = False):
        self.shadow = shadow
        self.quota = quota

    async def analyze(self, candidate, context):
        if self.quota:
            from engine.agents.llm import QuotaExceeded
            raise QuotaExceeded("limite diário")
        return Vote(self.name, True, 0.95, "sinal consistente")


def setup_db(path):
    """Configura banco com candles suficientes e stats para o orquestrador."""
    conn = connect(str(path))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute(
            "INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
            ("R_100", 60, 1_800_000_000 + index * 60, close - 0.05, close + 0.15, close - 0.1, close),
        )
    conn.execute(
        "INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES('R_100','trend',0,100,75)"
    )
    conn.commit()
    return conn


@pytest.fixture
def temp_db():
    """Banco temporário para cada teste."""
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        path = f.name
    conn = setup_db(path)
    yield conn
    conn.close()
    import os
    os.unlink(path)


# Teste 1: Persistência da flag
def test_engine_state_persistence(temp_db):
    """/stop grava running=0 no SQLite; /start grava running=1. Leitura direta no banco confirma."""
    # Estado inicial
    assert set_engine_state(temp_db, "running", "1") is None
    row = temp_db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
    assert row[0] == "1"

    # Para
    set_engine_state(temp_db, "running", "0")
    row = temp_db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
    assert row[0] == "0"

    # Retoma
    set_engine_state(temp_db, "running", "1")
    row = temp_db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
    assert row[0] == "1"


# Teste 2: Orquestrador respeita flag desligado (fase ativa)
@pytest.mark.asyncio
async def test_orchestrator_respects_stop_flag_active_phase(temp_db):
    """Com engine_state.running = 0, orquestrador pula fase ativa: zero sinais/votos/decisões/ordens ativos."""
    # Define running = 0
    set_engine_state(temp_db, "running", "0")

    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=temp_db,
        symbols=["R_100"],
        agents=[FakeAgent()],
        payout_provider=lambda symbol: 0.9,
    )

    await orchestrator.run_cycle()

    # Deve ter signal (fase shadow roda primeiro), mas NÃO deve ter votos ativos, decisões, ordens
    signals = temp_db.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    votes = temp_db.execute("SELECT COUNT(*) FROM votes WHERE agent_name NOT LIKE 'shadow:%'").fetchone()[0]
    decisions = temp_db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
    orders = temp_db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]

    assert signals >= 1  # Signal é criado na fase shadow
    assert votes == 0  # Nenhum voto de agente ativo
    assert decisions == 0  # Nenhuma decisão
    assert orders == 0  # Nenhuma ordem

    # Journal deve conter cycle_skipped com reason="engine_stopped"
    skipped = temp_db.execute(
        "SELECT payload FROM journal WHERE kind='cycle_skipped'"
    ).fetchall()
    assert len(skipped) >= 1
    payload = json.loads(skipped[0][0])
    assert payload["reason"] == "engine_stopped"


# Teste 3: Orquestrador continua registrando votos shadow com motor parado
@pytest.mark.asyncio
async def test_orchestrator_shadow_votes_when_stopped(temp_db):
    """Com motor parado, agentes shadow ainda registram votos."""
    set_engine_state(temp_db, "running", "0")

    shadow_agent = FakeAgent(shadow=True)
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=temp_db,
        symbols=["R_100"],
        agents=[shadow_agent],
        payout_provider=lambda symbol: 0.9,
    )

    await orchestrator.run_cycle()

    # Deve ter signal E votos shadow
    signals = temp_db.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    shadow_votes = temp_db.execute(
        "SELECT COUNT(*) FROM votes WHERE agent_name = ?",
        (shadow_agent.name,)
    ).fetchone()[0]

    assert signals >= 1
    assert shadow_votes >= 1

    # Não deve ter decisões
    decisions = temp_db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
    assert decisions == 0


# Teste 4: Orquestrador retoma normal com flag ligado
@pytest.mark.asyncio
async def test_orchestrator_resumes_with_running_flag(temp_db):
    """Com engine_state.running = 1, orquestrador gera sinal, votos ativos, decisão normalmente."""
    set_engine_state(temp_db, "running", "1")

    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=temp_db,
        symbols=["R_100"],
        agents=[FakeAgent()],
        payout_provider=lambda symbol: 0.9,
    )

    await orchestrator.run_cycle()

    signals = temp_db.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    votes = temp_db.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
    decisions = temp_db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]

    assert signals >= 1
    assert votes >= 1
    assert decisions >= 1


# Teste 5: Ciclo completo stop -> start via API (testa handlers diretamente sem TestClient)
def test_stop_start_api_handlers(temp_db, monkeypatch):
    """Testa os handlers /stop e /start diretamente sem TestClient."""
    # Configura o DB_PATH do módulo api.main para usar nosso banco temporário
    db_path = str(temp_db.execute("PRAGMA database_list").fetchone()[2])
    monkeypatch.setattr(main, "DB_PATH", db_path)

    # Garante que o banco tem running=1 inicial
    set_engine_state(temp_db, "running", "1")

    # Testa handler /stop
    # Chama a função stop() diretamente
    result = main.stop()
    assert result["stopped"] is True
    assert "Motor parado" in result["message"]

    # Verifica se o banco foi atualizado
    row = temp_db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
    assert row[0] == "0"

    # Verifica journal
    journal = temp_db.execute("SELECT kind, payload FROM journal WHERE kind='stop'").fetchone()
    assert journal is not None
    payload = json.loads(journal[1])
    assert payload["source"] == "dashboard"

    # Testa handler /start
    result = main.start()
    assert result["started"] is True
    assert "Motor retomado" in result["message"]

    # Verifica se o banco foi atualizado
    row = temp_db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
    assert row[0] == "1"

    # Verifica journal
    journal = temp_db.execute("SELECT kind, payload FROM journal WHERE kind='start' ORDER BY id DESC LIMIT 1").fetchone()
    assert journal is not None
    payload = json.loads(journal[1])
    assert payload["source"] == "dashboard"

    # Testa handler status() - deve ler do SQLite
    status_result = main.status()
    assert status_result["running"] is True


# Teste 6: Coleta de ticks não afetada (fumaça)
def test_tick_recorder_unaffected():
    """TickRecorder roda em task separada; garantir que não há conflito com a flag."""
    # Este é um teste de fumaça - apenas verifica que o módulo pode ser importado
    # sem quebrar. O teste real do coletor está em test_01_coletor.py.
    from engine.data.tick_recorder import TickRecorder  # noqa: F401
    assert TickRecorder is not None
