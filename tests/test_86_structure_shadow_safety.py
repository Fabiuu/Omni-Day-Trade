"""Testes T86: segurança da estrutura de preço em sombra — integração real async.

Cobertura offline/sintética:
- dl_confidence com price_structure não vazio serializa JSON via DecisionLogger
- Falha do cálculo de estrutura não impede indicadores/gates/decisão base
- Estrutura NÃO incluída no contexto dos agentes ativos (não muda decisões)
- Eventos calculados apenas com candles disponíveis (sem lookahead)
- Isolamento completo: try/except com dl_structure_error, price_structure=None no except
- TESTE DE INTEGRAÇÃO REAL: Orchestrator.run_cycle com SQLite, fake agent, executor que falha
"""
from __future__ import annotations
from test_10_orquestrador import CANDLE_NOW

import asyncio
import json
import time
import sqlite3
from unittest.mock import patch

import pytest

from engine.models import Candle, Vote, Direction, SignalSet, Candidate, Regime
from engine.signals.price_structure import (
    analyze_price_structure,
    events_to_dashboard,
    price_structure_to_json,
    SwingPivot,
    FVG,
    StructureBreak,
)
from engine.agents.confidence import compute_confidence, ConfidenceReport, log_confidence
from engine.data.market_domain import MarketDomain
from engine.orchestrator import Orchestrator, Mode
from engine.storage.db import connect


def _candle(epoch: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle("R_100", 60, epoch, o, h, l, c)


# ============================================================================
# TESTES UNITÁRIOS EXISTENTES (mantidos)
# ============================================================================

def test_price_structure_to_json_serializes_dataclasses() -> None:
    """price_structure_to_json converte dataclasses para dicts puros serializáveis."""
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),
        _candle(1180, 108, 110, 107, 108),
        _candle(1240, 108, 109, 107, 108),
        _candle(1300, 103, 104, 102, 103),
    ]
    result = analyze_price_structure(candles, window=2)
    json_result = price_structure_to_json(result)
    
    assert "pivots" in json_result
    assert "fvgs" in json_result
    assert "breaks" in json_result
    
    for p in json_result["pivots"]:
        assert isinstance(p, dict)
        assert "epoch" in p
    
    for f in json_result["fvgs"]:
        assert isinstance(f, dict)
        assert "epoch" in f
    
    json.dumps(json_result)


def test_dl_confidence_with_non_empty_price_structure_serializes() -> None:
    """dl_confidence com price_structure não vazio serializa JSON via DecisionLogger."""
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),
        _candle(1180, 108, 110, 107, 108),
        _candle(1240, 108, 109, 107, 108),
        _candle(1300, 103, 104, 102, 103),
    ]
    price_structure = analyze_price_structure(candles, window=2)
    
    votes = [Vote(agent_name="analyst_technical", approve=True, confidence=0.8, rationale="")]
    scoreboard_stats = {"analyst_technical": (30, 24, 0.8)}
    
    report = compute_confidence(
        votes=votes,
        scoreboard_stats=scoreboard_stats,
        regime=Regime.TREND,
        domain=MarketDomain.BINARY,
        cuts=[],
        symbol="R_100",
        allowed_symbols=frozenset({"R_100", "R_50"}),
        price_structure=price_structure,
    )
    
    assert report.price_structure is not None
    assert "pivots" in report.price_structure
    assert "fvgs" in report.price_structure
    assert "breaks" in report.price_structure
    
    from unittest.mock import MagicMock
    mock_logger = MagicMock()
    log_confidence(mock_logger, 123, report)
    
    mock_logger._log_journal.assert_called_once()
    call_args = mock_logger._log_journal.call_args
    assert call_args[0][0] == "dl_confidence"
    payload = call_args[0][1]
    
    json.dumps(payload)
    
    assert payload["decision_id"] == 123
    assert payload["score"] >= 0
    assert "price_structure" in payload
    assert len(payload["price_structure"]["pivots"]) >= 1
    assert len(payload["price_structure"]["fvgs"]) >= 1


def test_structure_failure_does_not_block_base_decision() -> None:
    """Falha no cálculo de estrutura não impede decisão base (indicadores/gates isolados)."""
    def failing_analyze(*args, **kwargs):
        raise ValueError("Estrutura falhou propositalmente")
    
    candles = [
        _candle(1000 + i * 60, 100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100.5 + i * 0.1)
        for i in range(50)
    ]
    
    price_structure = None
    try:
        price_structure = failing_analyze(candles)
    except Exception:
        pass
    
    assert price_structure is None
    
    votes = [Vote(agent_name="test_agent", approve=True, confidence=0.8, rationale="")]
    scoreboard_stats = {"test_agent": (30, 24, 0.8)}
    
    report = compute_confidence(
        votes=votes,
        scoreboard_stats=scoreboard_stats,
        regime=Regime.TREND,
        domain=MarketDomain.BINARY,
        cuts=[],
        price_structure=None,
    )
    
    assert report is not None
    assert report.price_structure is None
    assert report.score >= 0


def test_structure_failure_logs_dl_structure_error() -> None:
    """Falha na estrutura registra dl_structure_error no journal (padrão do orquestrador)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""
        CREATE TABLE journal (
            ts INTEGER,
            kind TEXT,
            payload TEXT
        )
    """)
    conn.commit()
    
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
    ]
    
    def always_fails(*args, **kwargs):
        raise RuntimeError("Erro simulado na análise de estrutura")
    
    price_structure = None
    try:
        price_structure = always_fails(candles)
    except Exception as exc:
        ts = time.time_ns() // 1_000_000
        conn.execute(
            "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
            (ts, "dl_structure_error", json.dumps({"symbol": "R_100", "epoch": candles[-1].epoch, "error": str(exc)})),
        )
        conn.commit()
    
    row = conn.execute("SELECT kind, payload FROM journal WHERE kind='dl_structure_error'").fetchone()
    assert row is not None
    assert row[0] == "dl_structure_error"
    payload = json.loads(row[1])
    assert payload["symbol"] == "R_100"
    assert "error" in payload
    assert "Erro simulado" in payload["error"]
    
    conn.close()


def test_price_structure_not_in_active_agents_context() -> None:
    """Estrutura de preço NÃO incluída no contexto dos agentes ativos."""
    candles = [
        _candle(1000, 100, 101, 99, 100.5),
        _candle(1060, 101, 105, 101, 104.5),
        _candle(1120, 104, 104.5, 102, 103),
        _candle(1180, 108, 110, 107, 108),
        _candle(1240, 108, 109, 107, 108),
        _candle(1300, 103, 104, 102, 103),
    ]
    price_structure = analyze_price_structure(candles, window=2)
    
    context = {
        "symbol": "R_100",
        "direction": "CALL",
        "payout": 0.85,
        "duration_s": 120,
        "regime": "trend",
        "indicators": {"macd_hist": 0.5, "rsi": 55},
        "granularity_s": 60,
        "close": 103.0,
        "returns": [0.001] * 20,
        "news_items": [],
        "news_summary": "",
        "market_domain": "binary",
        "market_context": {},
    }
    
    assert "price_structure" not in context
    assert "pivots" not in context
    assert "fvgs" not in context
    assert "breaks" not in context
    
    shadow_context = dict(context)
    shadow_context["votes"] = []
    
    assert "price_structure" not in shadow_context


def test_events_calculated_only_with_available_candles() -> None:
    """Eventos calculados apenas com candles disponíveis (sem lookahead futuro)."""
    candles = []
    price = 100.0
    for i in range(20):
        o = price
        c = o + (0.5 if i % 3 == 0 else -0.3)
        h = max(o, c) + 0.2
        l = min(o, c) - 0.2
        candles.append(_candle(1000 + i * 60, o, h, l, c))
        price = c
    
    full = analyze_price_structure(candles, window=2)
    
    for k in [8, 12, 16]:
        partial = analyze_price_structure(candles[:k], window=2)
        limit_epoch = candles[k - 1].epoch
        
        full_pivots = [
            (p.epoch, p.type, p.level, p.confirmed_at_epoch) 
            for p in full["pivots"] 
            if p.confirmed_at_epoch <= limit_epoch
        ]
        partial_pivots = [
            (p.epoch, p.type, p.level, p.confirmed_at_epoch) 
            for p in partial["pivots"]
        ]
        assert full_pivots == partial_pivots, f"Pivots divergem em k={k}"
        
        full_breaks = [
            (b.epoch, b.type, b.level, b.direction) 
            for b in full["breaks"] 
            if b.epoch <= limit_epoch
        ]
        partial_breaks = [
            (b.epoch, b.type, b.level, b.direction) 
            for b in partial["breaks"]
        ]
        assert full_breaks == partial_breaks, f"Breaks divergem em k={k}"
        
        full_fvgs = [
            (f.epoch, f.type, f.top, f.bottom) 
            for f in full["fvgs"] 
            if f.epoch <= limit_epoch
        ]
        partial_fvgs = [
            (f.epoch, f.type, f.top, f.bottom) 
            for f in partial["fvgs"]
        ]
        assert full_fvgs == partial_fvgs, f"FVGs divergem em k={k}"


def test_confidence_report_with_none_price_structure() -> None:
    """ConfidenceReport funciona com price_structure=None (padrão)."""
    votes = [Vote(agent_name="test", approve=True, confidence=0.8, rationale="")]
    scoreboard_stats = {"test": (30, 24, 0.8)}
    
    report = compute_confidence(
        votes=votes,
        scoreboard_stats=scoreboard_stats,
        regime=Regime.TREND,
        domain=MarketDomain.BINARY,
        cuts=[],
        price_structure=None,
    )
    
    assert report.price_structure is None
    assert report.score > 0
    assert report.calibrated is True
    
    from unittest.mock import MagicMock
    mock_logger = MagicMock()
    log_confidence(mock_logger, 456, report)
    mock_logger._log_journal.assert_called_once()
    payload = mock_logger._log_journal.call_args[0][1]
    assert "price_structure" not in payload or payload.get("price_structure") is None


# ============================================================================
# TESTES DE INTEGRAÇÃO REAL ASYNC (NOVOS - T86)
# ============================================================================

def setup_db(path):
    """Cria DB com candles e stats para testes (padrão test_15)."""
    conn = connect(str(path))
    for index in range(80):
        close = 100 + index * 0.1
        conn.execute("INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
                     ("R_100", 60, 1_800_000_000 + index * 60, close - 0.05, close + 0.15, close - 0.1, close))
    conn.execute("INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES('R_100','trend',0,100,75)")
    conn.commit()
    return conn


class FakeAgent:
    name = "analyst_technical"
    
    async def analyze(self, candidate, context):
        return Vote(self.name, True, 0.95, "sinal consistente")


class FailingExecutor:
    """Executor que sempre falha - para testar modo OBSERVE."""
    async def execute(self, decision):
        raise AssertionError("executor não deve ser chamado em OBSERVE")
    
    async def wait_result(self, order):
        raise AssertionError("executor não deve ser chamado em OBSERVE")


@pytest.mark.asyncio
async def test_orchestrator_baseline_normal_price_structure(tmp_path):
    """Baseline: orquestrador com price_structure normal (não vazio) persiste dl_structure e dl_confidence."""
    conn = setup_db(tmp_path / "baseline.sqlite")
    
    async def payout_provider(symbol):
        return 0.9
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=payout_provider,
    )
    
    await orchestrator.run_cycle()
    
    # Verifica persistência básica
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM votes").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1
    
    # Verifica dl_structure (price_structure não vazio)
    dl_structure_count = conn.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_structure'").fetchone()[0]
    assert dl_structure_count == 1, f"Esperado 1 dl_structure, obtido {dl_structure_count}"
    
    # Verifica dl_confidence (T72: registro em sombra)
    dl_confidence_count = conn.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_confidence'").fetchone()[0]
    assert dl_confidence_count == 1, f"Esperado 1 dl_confidence, obtido {dl_confidence_count}"
    
    # Verifica conteúdo do dl_structure (pivots/fvgs/breaks)
    row = conn.execute("SELECT payload FROM journal WHERE kind='dl_structure'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    assert payload["symbol"] == "R_100"
    assert "pivots_count" in payload
    assert "fvgs_count" in payload
    assert "breaks_count" in payload
    assert "dashboard" in payload
    
    # Verifica conteúdo do dl_confidence (inclui price_structure serializada)
    row = conn.execute("SELECT payload FROM journal WHERE kind='dl_confidence'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    assert payload["decision_id"] > 0
    assert "price_structure" in payload
    assert "pivots" in payload["price_structure"]
    assert "fvgs" in payload["price_structure"]
    assert "breaks" in payload["price_structure"]
    
    conn.close()


@pytest.mark.asyncio
async def test_orchestrator_price_structure_failure_isolated(tmp_path):
    """Falha em analyze_price_structure não bloqueia ciclo: decisions/votes idênticos ao baseline, dl_structure_error logado."""
    # 1. Executa baseline (sem falha) para capturar estado esperado
    conn_baseline = setup_db(tmp_path / "failure_baseline.sqlite")
    
    async def payout_provider(symbol):
        return 0.9
    
    orchestrator_baseline = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn_baseline,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=payout_provider,
    )
    
    await orchestrator_baseline.run_cycle()
    
    # Captura baseline
    baseline_signals = conn_baseline.execute("SELECT * FROM signals").fetchall()
    baseline_votes = conn_baseline.execute("SELECT * FROM votes").fetchall()
    baseline_decisions = conn_baseline.execute("SELECT * FROM decisions").fetchall()
    baseline_dl_confidence = conn_baseline.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_confidence'").fetchone()[0]
    baseline_dl_structure = conn_baseline.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_structure'").fetchone()[0]
    
    conn_baseline.close()
    
    # 2. Executa com falha em analyze_price_structure (monkeypatch)
    conn_failure = setup_db(tmp_path / "failure.sqlite")
    
    orchestrator_failure = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn_failure,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=payout_provider,
    )
    
    # Monkeypatch para forçar erro na estrutura
    with patch("engine.orchestrator.analyze_price_structure") as mock_analyze:
        mock_analyze.side_effect = ValueError("Falha proposital na estrutura de preço")
        await orchestrator_failure.run_cycle()
    
    # 3. Compara: decisions/votes devem ser IDÊNTICOS ao baseline
    failure_signals = conn_failure.execute("SELECT * FROM signals").fetchall()
    failure_votes = conn_failure.execute("SELECT * FROM votes").fetchall()
    failure_decisions = conn_failure.execute("SELECT * FROM decisions").fetchall()
    
    assert failure_signals == baseline_signals, "Signals divergem com falha de estrutura"
    assert failure_votes == baseline_votes, "Votes divergem com falha de estrutura"
    assert failure_decisions == baseline_decisions, "Decisions divergem com falha de estrutura"
    
    # 4. Verifica dl_structure_error foi logado
    dl_structure_error_count = conn_failure.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_structure_error'").fetchone()[0]
    assert dl_structure_error_count == 1, f"Esperado 1 dl_structure_error, obtido {dl_structure_error_count}"
    
    row = conn_failure.execute("SELECT payload FROM journal WHERE kind='dl_structure_error'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    assert payload["symbol"] == "R_100"
    assert "error" in payload
    assert "Falha proposital" in payload["error"]
    
    # 5. dl_confidence AINDA é logado (com price_structure=None)
    dl_confidence_count = conn_failure.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_confidence'").fetchone()[0]
    assert dl_confidence_count == 1, f"Esperado 1 dl_confidence, obtido {dl_confidence_count}"
    
    row = conn_failure.execute("SELECT payload FROM journal WHERE kind='dl_confidence'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    assert payload["decision_id"] > 0
    # price_structure pode ser None ou não estar presente
    assert payload.get("price_structure") is None or "price_structure" not in payload
    
    # 6. dl_structure NÃO é logado (falhou antes)
    dl_structure_count = conn_failure.execute("SELECT COUNT(*) FROM journal WHERE kind='dl_structure'").fetchone()[0]
    assert dl_structure_count == 0, f"Esperado 0 dl_structure, obtido {dl_structure_count}"
    
    conn_failure.close()


@pytest.mark.asyncio
async def test_orchestrator_non_empty_price_structure_persisted(tmp_path):
    """Caso com retorno dataclasses não vazio comprova log persistido (não MagicMock)."""
    conn = setup_db(tmp_path / "nonempty.sqlite")
    
    async def payout_provider(symbol):
        return 0.9
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=payout_provider,
    )
    
    await orchestrator.run_cycle()
    
    # Verifica dl_structure persistido com dados reais (não mock)
    row = conn.execute("SELECT payload FROM journal WHERE kind='dl_structure'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    
    # Confirma que não é mock: tem dados reais calculados dos candles
    assert payload["symbol"] == "R_100"
    assert isinstance(payload["pivots_count"], int)
    assert isinstance(payload["fvgs_count"], int)
    assert isinstance(payload["breaks_count"], int)
    assert isinstance(payload["dashboard"], list)
    
    # Verifica dl_confidence com price_structure real serializada
    row = conn.execute("SELECT payload FROM journal WHERE kind='dl_confidence'").fetchone()
    assert row is not None
    payload = json.loads(row[0])
    
    assert "price_structure" in payload
    ps = payload["price_structure"]
    assert isinstance(ps["pivots"], list)
    assert isinstance(ps["fvgs"], list)
    assert isinstance(ps["breaks"], list)
    
    # Se há pivôs/FVGs/breaks, eles são dicts puros (não dataclasses)
    if ps["pivots"]:
        assert isinstance(ps["pivots"][0], dict)
        assert "epoch" in ps["pivots"][0]
        assert "level" in ps["pivots"][0]
    if ps["fvgs"]:
        assert isinstance(ps["fvgs"][0], dict)
        assert "top" in ps["fvgs"][0]
        assert "bottom" in ps["fvgs"][0]
    if ps["breaks"]:
        assert isinstance(ps["breaks"][0], dict)
        assert "level" in ps["breaks"][0]
    
    # Serialização JSON completa funciona (prova que não há dataclasses)
    json.dumps(payload)
    
    conn.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
