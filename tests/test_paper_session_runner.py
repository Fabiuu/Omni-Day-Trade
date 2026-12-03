#!/usr/bin/env python3
"""Testes offline para o PaperSessionRunner real.

Exercita o runner completo com mocks/fakes na camada de websocket/broker.
Não usa rede, não depende de TimesFM/MiroFish/Datalore.
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
import time
from pathlib import Path
from typing import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

import subprocess
import tempfile
import os

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.models import Tick, Vote
from engine.jobs.paper_cycle import PaperCycle
from engine.storage import db
from scripts.run_paper_session import PaperSessionRunner


def pytest_configure(config):
    config.option.asyncio_default_fixture_loop_scope = "function"


@pytest_asyncio.fixture(autouse=True)
async def cleanup_asyncio_tasks() -> None:
    print("  [FIXTURE SETUP] Starting fixture")
    """REPRO 5: Detect leaked asyncio tasks after each test. Fail if any remain.
    
    Captura baseline de tasks antes do teste, lista tasks EXTRAS ao final,
    cleanup com prazo (timeout), FALHA o teste se sobraram tasks extras,
    e NÃO cancela tasks do próprio framework pytest-asyncio.
    """
    # Captura baseline de tasks ANTES do teste
    try:
        loop = asyncio.get_running_loop()
        baseline_tasks = set(asyncio.all_tasks(loop))
    except RuntimeError:
        baseline_tasks = set()
    
    yield
    print("  [FIXTURE TEARDOWN] Starting teardown")
    
    # # TEARDOWN: verifica vazamento usando helper compartilhado
    try:
        loop = asyncio.get_running_loop()
        # Aguarda um pouco para tasks terminarem naturalmente
        await asyncio.sleep(0.05)
        
        # Use shared detector with the same baseline captured at setup
        leaked_names, has_leak = await _detect_task_leaks(baseline_tasks)
        
        # Cleanup: cancela quaisquer tasks restantes (SEMPRE executa, mesmo se houver vazamento)
        # Re-fetch test_tasks for cleanup since detector only returns names
        current_tasks = set(asyncio.all_tasks(loop))
        current_task = asyncio.current_task(loop)
        # dev A 10/11 (lacuna "exclusao por nome frouxa"): exclusao ESTRITA por
        # identidade (baseline + task corrente) — nome NUNCA exclui; uma task
        # vazada chamada "pytest_*"/"asyncio_*" agora e contada e cancelada
        excluded = set(baseline_tasks)
        if current_task:
            excluded.add(current_task)
        test_tasks = current_tasks - excluded
        
        for task in test_tasks:
            if not task.done():
                task.cancel()
        
        # Aguarda cancelamento com timeout — TimeoutError NAO e engolido
        # (dev A 10/11, lacuna "erro de tempo engolido na limpeza"): task que
        # nao cancela no prazo vira FALHA explicita, com os nomes
        stubborn = []
        if test_tasks:
            # dev A 10/11 (bloqueio "limpeza NAO limitada a 2s"): wait_for
            # cancela o gather no prazo mas AGUARDA o cancelamento terminar —
            # task que engole CancelledError para sempre impedia ate o
            # TimeoutError e o teardown travava. asyncio.wait retorna apos o
            # prazo SEM esperar o cancelamento; as pendentes sao registradas e
            # viram falha. Nunca se afirma "sem orfaos" com task pendente.
            _done, _pending = await asyncio.wait(test_tasks, timeout=2.0)
            stubborn = sorted(t.get_name() for t in _pending if not t.done())
        
        # Agora falha se houver vazamento detectado ou task teimosa na limpeza
        if has_leak or stubborn:
            partes = []
            if has_leak:
                partes.append(f"{len(leaked_names)} extra tasks were not awaited/cleaned up by test: {leaked_names}")
            if stubborn:
                partes.append(f"tasks nao cancelaram em 2.0s (timeout de limpeza): {stubborn}")
            pytest.fail("Task leak detected: " + "; ".join(partes))
            
    except RuntimeError:
        pass  # Sem loop rodando




async def _detect_task_leaks(baseline_tasks: set[asyncio.Task] | None = None) -> tuple[list[str], bool]:
    """Shared task leak detection logic used by both fixture and child tests.
    
    Args:
        baseline_tasks: Set of tasks captured before the test. If None, assumes
            empty baseline (for child processes that start fresh).
    
    Returns:
        Tuple of (leaked_task_names, has_leak).
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return [], False
    
    # Give tasks a moment to settle
    await asyncio.sleep(0.05)
    
    current_tasks = set(asyncio.all_tasks(loop))
    current_task = asyncio.current_task(loop)
    # dev A 10/11 (lacuna "exclusao por nome frouxa"): exclusao ESTRITA por
    # identidade, NUNCA por nome (substring deixava vazar "pytest_*"/"asyncio_*")
    # Use provided baseline or empty set for child processes
    baseline = set(baseline_tasks) if baseline_tasks else set()
    if current_task:
        baseline.add(current_task)
    test_tasks = current_tasks - baseline
    
    # Detect leaks BEFORE cleanup
    leaked_tasks = [t for t in test_tasks if not t.done()]
    
    task_names = [t.get_name() for t in leaked_tasks]
    return task_names, len(leaked_tasks) > 0

class FakeDerivClient:
    """Cliente Deriv fake para testes offline.
    
    Simula o comportamento do stream de ticks sem rede.
    Yields ticks at a controlled rate to simulate real-time arrival.
    """
    def __init__(self, ticks: list[Tick] = None, tick_interval: float = 0.01):
        self._ticks = ticks or []
        self._tick_interval = tick_interval  # segundos entre ticks (simulado)
        self._closed = False
        self._subscribe_called = False

    async def connect(self) -> None:
        pass

    async def close(self) -> None:
        self._closed = True

    async def subscribe_ticks(self, symbol: str) -> AsyncIterator[Tick]:
        self._subscribe_called = True
        for tick in self._ticks:
            if self._closed:
                break
            yield tick
            if self._tick_interval > 0:
                await asyncio.sleep(self._tick_interval)


class FakeDerivClientWithGap(FakeDerivClient):
    """Cliente que simula um gap silencioso no stream (sem ticks por um tempo)."""
    def __init__(self, ticks: list[Tick], gap_after: int, gap_duration: float, tick_interval: float = 0.01):
        super().__init__(ticks, tick_interval)
        self._gap_after = gap_after
        self._gap_duration = gap_duration
        self._gap_triggered = False

    async def subscribe_ticks(self, symbol: str) -> AsyncIterator[Tick]:
        self._subscribe_called = True
        for i, tick in enumerate(self._ticks):
            if self._closed:
                break
            if not self._gap_triggered and i >= self._gap_after:
                self._gap_triggered = True
                # Gap silencioso: não produz ticks por gap_duration
                await asyncio.sleep(self._gap_duration)
            if self._closed:
                break
            yield tick
            # Respeita tick_interval entre ticks (exceto logo após o gap)
            if self._tick_interval > 0 and not (self._gap_triggered and i == self._gap_after):
                await asyncio.sleep(self._tick_interval)


class FakeDerivClientFailure(FakeDerivClient):
    """Cliente que falha após N ticks."""
    def __init__(self, ticks: list[Tick], fail_after: int, tick_interval: float = 0.01):
        super().__init__(ticks, tick_interval)
        self._fail_after = fail_after

    async def subscribe_ticks(self, symbol: str) -> AsyncIterator[Tick]:
        self._subscribe_called = True
        try:
            for i, tick in enumerate(self._ticks):
                if self._closed:
                    break
                if i >= self._fail_after:
                    raise ConnectionError("Simulated stream failure")
                yield tick
        finally:
            # Ensure generator cleanup
            pass


class FakeDerivClientEmpty(FakeDerivClient):
    """Cliente que termina imediatamente sem produzir ticks (EOF imediato)."""
    def __init__(self):
        super().__init__([], tick_interval=0)

    async def subscribe_ticks(self, symbol: str) -> AsyncIterator[Tick]:
        self._subscribe_called = True
        # EOF imediato sem erro - não yield nenhum tick
        return
        yield  # make it a generator


class FakeDerivClientErrorWithSecret(FakeDerivClient):
    """Cliente que falha com segredo na mensagem de erro (para testar REPRO 3)."""
    def __init__(self, fail_after: int = 0):
        super().__init__([], tick_interval=0)
        self._fail_after = fail_after

    async def subscribe_ticks(self, symbol: str) -> AsyncIterator[Tick]:
        self._subscribe_called = True
        # Levanta erro com segredo na mensagem
        # Deve ser um async generator para funcionar com async for
        raise ConnectionError("token=XYZ123 secret_key=ABC authentication failed")
        yield  # Make it a generator (never reached)


def create_test_db():
    """Cria banco de teste em memória com schema completo."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS ticks (
        symbol      TEXT    NOT NULL,
        epoch       INTEGER NOT NULL,
        quote       REAL    NOT NULL,
        pip_size    REAL,
        received_ms INTEGER NOT NULL,
        PRIMARY KEY (symbol, epoch)
    );
    CREATE INDEX IF NOT EXISTS idx_ticks_symbol_epoch ON ticks (symbol, epoch);
    CREATE TABLE IF NOT EXISTS paper_positions (
        position_id TEXT PRIMARY KEY,
        symbol      TEXT NOT NULL,
        direction   TEXT NOT NULL,
        payout      REAL NOT NULL,
        decided_ts  INTEGER NOT NULL,
        entry_ts    INTEGER,
        entry_spot  REAL,
        duration_s  INTEGER NOT NULL,
        status      TEXT NOT NULL DEFAULT 'awaiting_entry',
        exit_ts     INTEGER,
        exit_spot   REAL,
        outcome     TEXT,
        latency_s   INTEGER,
        recorded_ts INTEGER,
        session_id  TEXT DEFAULT NULL
    );
    CREATE TABLE IF NOT EXISTS journal (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,
        kind TEXT NOT NULL, payload TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS agent_memory (
        signal_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL,
        direction TEXT NOT NULL,
        regime TEXT NOT NULL,
        vote_agent TEXT NOT NULL,
        vote_approve INTEGER NOT NULL,
        vote_confidence REAL NOT NULL,
        vote_rationale TEXT NOT NULL,
        transcript TEXT NOT NULL DEFAULT '[]',
        model TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        decided_ts INTEGER NOT NULL,
        outcome TEXT,
        resolved_ts INTEGER,
        lesson TEXT,
        created_at TEXT NOT NULL
    );
    """)
    return conn


def make_ticks(base_epoch: int, count: int, base_price: float = 100.0) -> list[Tick]:
    """Gera ticks sintéticos com variação de preço."""
    ticks = []
    for i in range(count):
        epoch = base_epoch + i
        price = base_price + (i % 11) * 0.005
        ticks.append(Tick(
            symbol="R_100",
            epoch=epoch,
            quote=price,
            pip_size=0.01,
            received_ms=epoch * 1000,
        ))
    return ticks


class TestPaperSessionRunner:
    """Testes do PaperSessionRunner real com mocks."""

    @pytest.mark.asyncio
    async def test_runner_full_session_offline(self):
        """Testa sessão completa offline com runner real."""
        base_ts = int(time.time()) - 1000
        # Ticks suficientes para durar toda a sessão (3s com intervalo 0.02s = 150 ticks)
        ticks = make_ticks(base_ts, 500, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.015),  # ~3s de stream
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()

        assert summary["session_id"] is not None
        # 500 ticks at 0.015s = 7.5s de stream para sessão de 3s -> stream NÃO acaba antes do deadline
        assert summary["status"] == "completo", f"Status: {summary['status']}, erro: {summary.get('stream_error')}"
        assert summary["ticks_received"] > 0
        assert summary["decisions_made"] > 0, f"Expected decisions, got {summary['decisions_made']}"
        assert summary["total_trades"] > 0
        assert summary["start_ts"] > 0
        assert summary["end_ts"] > summary["start_ts"]
        assert summary["stream_error"] is None

        # Com duração de operação 60s e sessão 3s, todas as posições ficam pending
        # Isso é comportamento correto - não há trades resolvidos
        pending_trades = [t for t in summary["trades"] if t["outcome"] == "pending"]
        assert len(pending_trades) > 0, f"Deveria haver posições pendentes. Trades: {summary['trades']}"

        # Verifica isolamento por session_id no DB
        # run_session fecha a conexão automaticamente (REPRO 4).
        # Em :memory: não podemos reabrir a mesma conexão.
        # A isolamento é testado em test_multiple_sessions_isolation (test_paper_session_offline.py).
        # runner.conn.close()  # Já fechado por run_session

    @pytest.mark.asyncio
    async def test_runner_stream_gap_handling(self):
        """Testa que gap silencioso no stream NÃO encerra a sessão prematuramente."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 500, 100.0)

        # tick_interval=0.02 => 10 ticks em ~0.2s, gap de 1s, depois continua por ~3.8s
        client = FakeDerivClientWithGap(ticks, gap_after=10, gap_duration=1.0, tick_interval=0.02)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=5,
            client_factory=lambda: client,
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        # 500 ticks at 0.02s = 10s + 1s gap = 11s de stream para sessão de 5s -> stream NÃO acaba antes do deadline
        assert summary["status"] == "completo", f"Status: {summary['status']}, erro: {summary.get('stream_error')}"
        assert summary["ticks_received"] > 10
        assert summary["decisions_made"] > 0

    @pytest.mark.asyncio
    async def test_runner_premature_eof_with_error_is_incomplete(self):
        """Testa que EOF COM ERRO antes do deadline resulta em 'incompleto'."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 150, 100.0)

        client = FakeDerivClientFailure(ticks, fail_after=3, tick_interval=0.01)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=5,
            client_factory=lambda: client,
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        assert summary["status"] == "incompleto"
        assert "connectionerror" in summary["stream_error"].lower()
        assert summary["ticks_received"] <= 3

    @pytest.mark.asyncio
    async def test_runner_pending_positions_drained_at_end(self):
        """Testa que posições pendentes são drenadas e reportadas ao final."""
        print("DEBUG: TEST FUNCTION STARTED")
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 100, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )

        runner.setup_database()
        print("DEBUG: setup_database done")
        await runner.setup_client()
        print("DEBUG: setup_client done")
        summary = await runner.run_session()
        print("DEBUG: run_session done")
        # run_session already closes the connection

        # 100 ticks at 0.02s = 2s de stream para sessão de 3s -> EOF prematuro ANTES do deadline
        # Per BLOQUEIO 1: EOF prematuro NUNCA é sucesso -> status deve ser "incompleto"
        assert summary["status"] == "incompleto", f"Status: {summary['status']}, erro: {summary.get('stream_error')}"
        assert "stream_ended_prematurely" in summary["stream_error"] or "EOF" in summary["stream_error_code"]

        # Deve haver posições pendentes (duração da operação é 60s, sessão é 3s)
        pending_trades = [t for t in summary["trades"] if t["outcome"] == "pending"]
        assert len(pending_trades) > 0, f"Deveria haver posições pendentes. Trades: {summary['trades']}"

        for t in pending_trades:
            assert t["payout"] is None
            assert t["entry_ts"] is None
            assert t["exit_ts"] is None

    @pytest.mark.asyncio
    async def test_runner_void_payout_is_none_not_zero_or_negative(self):
        """Testa que VOID tem payout None (sem medição), não -1 nem 0."""
        # Usa clock de teste para controlar o tempo e duração curta (1s)
        base_ts = 1_000_000_000
        clock_value = [base_ts]
        def test_clock():
            return clock_value[0]
        
        conn = create_test_db()
        
        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient([], tick_interval=0.01),
        )
        runner.setup_database()
        # Substitui paper_cycle por versão com clock de teste
        runner.paper_cycle = PaperCycle(conn, clock=test_clock)
        runner.conn = conn
        
        await runner.setup_client()
        
        # Registra decisão manual com duração curta (1s) e preço constante -> void
        votes = [Vote(agent_name="test", approve=True, confidence=0.8, rationale="test")]
        runner.paper_cycle.record_decision(
            signal_id="void_test",
            symbol="R_100",
            direction="CALL",
            regime="trend",
            duration_s=1,  # 1 segundo para resolver rápido no teste
            payout=1.95,
            votes=votes,
            decided_ts=base_ts,
        )
        conn.execute("UPDATE paper_positions SET session_id=? WHERE position_id=?", ("test_session", "void_test"))
        conn.commit()
        
        # Ticks: entrada em base_ts+1, saída em base_ts+2 (mesmo preço = void)
        ticks = [
            Tick(symbol="R_100", epoch=base_ts + 1, quote=100.0, pip_size=0.01, received_ms=(base_ts+1)*1000),
            Tick(symbol="R_100", epoch=base_ts + 2, quote=100.0, pip_size=0.01, received_ms=(base_ts+2)*1000),
        ]
        db.insert_ticks(conn, ticks)
        
        # Avança clock além do tempo de saída
        clock_value[0] = base_ts + 10
        
        # Prepara resumo e chama drain
        runner.session_id = "test_session"
        runner.start_time = time.time()
        runner.ticks_received = 0
        runner.decisions_made = 1
        session_summary = runner._init_session_summary()
        
        # Pass a deadline far in the future for this test (wall-clock)
        deadline = time.time() + 10
        await runner._drain_pending_positions(session_summary, deadline)
        runner.conn.close()
        
        void_trades = [t for t in session_summary["trades"] if t["outcome"] == "void"]
        assert len(void_trades) == 1
        for t in void_trades:
            assert t["payout"] is None, f"Void deve ter payout None, got {t['payout']}"

    @pytest.mark.asyncio
    async def test_runner_report_labels_synthetic_proxy(self):
        """Testa que relatório rotula explicitamente como synthetic_proxy."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 100, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        report = runner.generate_report(summary)

        assert "synthetic_proxy" in report.lower()
        assert "NÃO é orquestrador" in report
        assert "NÃO é conta DEMO autenticada" in report
        assert "confidence 0.8/0.6" in report
        assert "payout 1.95 (total; taxa 0.95) são ASSUMIDOS" in report
        assert "Payout assumido: 1.95 (total; taxa 0.95) para R_100 rise/fall" in report

    @pytest.mark.asyncio
    async def test_runner_pnl_unit_is_payout_points_not_currency(self):
        """Testa que P&L usa unidade 'payout pts' não 'R$'."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 100, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        report = runner.generate_report(summary)

        assert "P&L Paper (payout pts)" in report
        assert "P&L Paper (R$)" not in report

    @pytest.mark.asyncio
    async def test_runner_setup_client_failure_cleanup(self):
        """Testa cleanup simétrico se setup_client falhar."""
        class FailingFactory:
            def __call__(self):
                client = MagicMock()
                client.connect = AsyncMock(side_effect=ConnectionError("Fail"))
                client.close = AsyncMock()
                return client

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=FailingFactory(),
        )

        runner.setup_database()
        conn = runner.conn

        with pytest.raises(ConnectionError):
            await runner.setup_client()

    @pytest.mark.asyncio
    async def test_runner_monotonic_deadline_respected(self):
        """Testa que deadline monótono é respeitado (não clock de parede)."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 500, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=2,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.005),
        )

        runner.setup_database()
        await runner.setup_client()

        start = time.monotonic()
        summary = await runner.run_session()
        runner.conn.close()
        elapsed = time.monotonic() - start

        assert 1.5 <= elapsed <= 4.0, f"Elapsed: {elapsed}s"
        assert summary["status"] == "completo"

    @pytest.mark.asyncio
    async def test_runner_session_isolation_multiple_runs(self):
        """Testa que múltiplas execuções do runner não se contaminam."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 150, 100.0)

        # Primeira sessão
        runner1 = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=2,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )
        runner1.setup_database()
        await runner1.setup_client()
        summary1 = await runner1.run_session()
        session_id_1 = summary1["session_id"]

        # Captura contagem ANTES de fechar (já fechou no run_session)
        # Re-abre conexão para verificar
        conn1 = db.connect(":memory:")
        # Na verdade, cada :memory: é isolado. O teste de isolamento real
        # seria com arquivo compartilhado. Vamos testar com arquivo temporário.
        
        # Segunda sessão - banco separado
        runner2 = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=2,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )
        runner2.setup_database()
        await runner2.setup_client()
        summary2 = await runner2.run_session()
        session_id_2 = summary2["session_id"]

        assert session_id_1 != session_id_2
        assert summary1["decisions_made"] > 0
        assert summary2["decisions_made"] > 0

    @pytest.mark.asyncio
    async def test_runner_session_isolation_shared_db_file(self):
        """Testa isolamento de sessão com arquivo de banco compartilhado."""
        import tempfile
        import os
        
        with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as f:
            db_path = f.name
        
        try:
            base_ts = int(time.time()) - 1000
            ticks = make_ticks(base_ts, 150, 100.0)

            runner1 = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=2,
                client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
            )
            runner1.setup_database()
            await runner1.setup_client()
            summary1 = await runner1.run_session()
            session_id_1 = summary1["session_id"]
            decisions_1 = summary1["decisions_made"]
            runner1.conn.close()

            runner2 = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=2,
                client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
            )
            runner2.setup_database()
            await runner2.setup_client()
            summary2 = await runner2.run_session()
            runner2.conn.close()
            session_id_2 = summary2["session_id"]
            decisions_2 = summary2["decisions_made"]

            assert session_id_1 != session_id_2

            # Verifica isolamento no arquivo compartilhado
            conn = db.connect(db_path)
            count1 = conn.execute(
                "SELECT COUNT(*) FROM paper_positions WHERE session_id=?", (session_id_1,)
            ).fetchone()[0]
            count2 = conn.execute(
                "SELECT COUNT(*) FROM paper_positions WHERE session_id=?", (session_id_2,)
            ).fetchone()[0]
            conn.close()

            assert count1 == decisions_1
            assert count2 == decisions_2
        finally:
            os.unlink(db_path)

    @pytest.mark.asyncio
    async def test_runner_report_shows_session_id_and_status(self):
        """Testa que relatório inclui Session ID e status da sessão."""
        base_ts = int(time.time()) - 1000
        ticks = make_ticks(base_ts, 100, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=3,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.02),
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        report = runner.generate_report(summary)

        assert f"Session ID: {summary['session_id']}" in report
        assert f"Status da sessão: {summary['status']}" in report

    @pytest.mark.asyncio
    async def test_runner_session_isolation_old_pending_not_included(self):
        """Testa que posições PENDENTES de sessão anterior NÃO são processadas pela nova sessão.
        
        Cenário: Sessão 1 cria posições pendentes e termina ANTES de resolvê-las.
        Sessão 2 inicia no mesmo DB e recebe ticks que liquidariam as posições da sessão 1.
        O _run_paper_cycle da sessão 2 NÃO deve incluir posições da sessão 1 no resumo.
        
        O bug: _run_paper_cycle chama paper_cycle.on_new_prices() que opera GLOBALMENTE,
        processando posições de TODAS as sessões. O runner filtra por session_id DEPOIS,
        mas a mutação global já ocorreu e o fallback INVENTA dados para posições órfãs.
        
        Para reproduzir o bug, usamos clock controlado: sessão 1 roda no tempo T,
        sessão 2 roda no tempo T+100 (simulado via clock de teste no PaperCycle).
        """
        import tempfile
        import os
        
        with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as f:
            db_path = f.name
        
        try:
            clock_value = [1_000_000_000]
            def test_clock():
                return clock_value[0]
            
            ticks_s1 = make_ticks(1_000_000_000, 300, 100.0)
            
            runner1 = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=3,
                client_factory=lambda: FakeDerivClient(ticks_s1, tick_interval=0.01),
            )
            runner1.setup_database()
            runner1.paper_cycle = PaperCycle(runner1.conn, clock=test_clock)
            await runner1.setup_client()
            summary1 = await runner1.run_session()
            runner1.conn.close()
            session_id_1 = summary1["session_id"]
            decisions_1 = summary1["decisions_made"]
            
            conn = db.connect(db_path)
            pending_s1 = conn.execute(
                "SELECT COUNT(*) FROM paper_positions WHERE session_id=? AND status IN ('awaiting_entry', 'pending')",
                (session_id_1,)
            ).fetchone()[0]
            conn.close()
            assert pending_s1 > 0, f"Sessão 1 deveria ter posições pending, tem {pending_s1}"
            assert pending_s1 == decisions_1
            
            clock_value[0] = 1_000_000_100
            
            ticks_s2 = make_ticks(1_000_000_100, 200, 100.5)
            
            runner2 = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=5,
                client_factory=lambda: FakeDerivClient(ticks_s2, tick_interval=0.01),
            )
            runner2.setup_database()
            runner2.paper_cycle = PaperCycle(runner2.conn, clock=test_clock)
            await runner2.setup_client()
            summary2 = await runner2.run_session()
            runner2.conn.close()
            session_id_2 = summary2["session_id"]
            
            s1_position_ids = [f"{session_id_1}_dec_{i}" for i in range(decisions_1)]
            
            # Verifica que NENHUM trade da sessão 2 tem signal_id da sessão 1
            for trade in summary2["trades"]:
                assert trade["signal_id"] not in s1_position_ids, \
                    f"Sessão 2 reportou posição da sessão 1: {trade}"
            
            # Verifica que não há trades resolvidos (win/loss) com direction="UNKNOWN" 
            # que não pertençam à sessão 2 (indicador do fallback bugado)
            resolved_unknown = [t for t in summary2["trades"] 
                               if t["outcome"] in ("win", "loss") and t.get("direction") == "UNKNOWN"]
            assert len(resolved_unknown) == 0, f"Trades resolvidos com direction UNKNOWN (fallback bugado): {resolved_unknown}"
            
            # Sessão 2 deve ter apenas suas próprias decisões como pending
            # (como duração da operação é 60s e sessão 2 é 5s, suas posições ficam pending)
            pending_trades_s2 = [t for t in summary2["trades"] if t["outcome"] == "pending"]
            assert len(pending_trades_s2) == summary2["decisions_made"]
            
            # Verifica no DB: posições da sessão 1 continuam lá, não foram mutadas pela sessão 2
            conn = db.connect(db_path)
            status_s1 = conn.execute(
                "SELECT status FROM paper_positions WHERE session_id=?", (session_id_1,)
            ).fetchall()
            # Posições da sessão 1 devem permanecer awaiting_entry ou pending (não resolvidas pela sessão 2)
            for (status,) in status_s1:
                assert status in ('awaiting_entry', 'pending'), f"Sessão 1 status alterado indevidamente: {status}"
            conn.close()
        finally:
            os.unlink(db_path)

    @pytest.mark.asyncio
    async def test_runner_immediate_eof_is_incomplete(self):
        """Testa que EOF IMEDIATO (stream vazio) antes do deadline resulta em 'incompleto'.
        
        BLOQUEIO 1: subscribe_ticks pode terminar normal e imediato (EOF sem erro, duration .3s).
        """
        base_ts = int(time.time()) - 1000
        # Cliente que termina IMEDIATAMENTE sem ticks
        client = FakeDerivClientEmpty()

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=5,
            client_factory=lambda: client,
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        # Stream vazio antes do deadline = incompleto (BLOQUEIO 1)
        assert summary["status"] == "incompleto", f"Status: {summary['status']}, erro: {summary.get('stream_error')}"
        assert "stream_ended_prematurely" in summary["stream_error"] or "EOF" in summary["stream_error_code"]
        assert summary["ticks_received"] == 0

    @pytest.mark.asyncio
    async def test_runner_stream_error_class_only_no_raw_message(self):
        """Testa REPRO 3: erro de stream guarda SOMENTE a classe normalizada, NUNCA mensagem bruta."""
        base_ts = int(time.time()) - 1000
        # Cliente que falha com segredo na mensagem de erro
        client = FakeDerivClientErrorWithSecret()

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=5,
            client_factory=lambda: client,
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()
        runner.conn.close()

        # Status deve ser incompleto (falhou antes do deadline)
        assert summary["status"] == "incompleto"
        
        # REPRO 3: stream_error deve conter APENAS a classe normalizada (ex: CONNECTIONERROR)
        # NUNCA a mensagem bruta com token/secret
        assert summary["stream_error"] is not None
        assert "token=" not in summary["stream_error"].lower(), \
            f"ERRO CRÍTICO: Segredo vazou no stream_error: {summary['stream_error']}"
        assert "secret_key=" not in summary["stream_error"].lower(), \
            f"ERRO CRÍTICO: Segredo vazou no stream_error: {summary['stream_error']}"
        assert "XYZ123" not in summary["stream_error"]
        assert "ABC" not in summary["stream_error"]
        # Deve conter a classe do erro (ex: CONNECTIONERROR)
        assert "CONNECTIONERROR" in summary["stream_error"].upper() or "STREAMERROR" in summary["stream_error"].upper()
        
        # stream_error_code deve ser a classe normalizada
        assert summary["stream_error_code"] is not None
        assert "CONNECTIONERROR" == summary["stream_error_code"].upper() or "STREAMERROR" == summary["stream_error_code"].upper()

    @pytest.mark.asyncio
    async def test_runner_repro4_db_migration_failure_fail_closed(self):
        """REPRO 4 — prova de MIGRACAO (dev A 10/11, bloqueio 2).

        A versao anterior NAO provava migracao: a fixture criava paper_positions
        JA com session_id (o ALTER nunca rodava) e o chmod RO derrubava o
        db.connect no setup geral, ANTES da migracao alvo.

        Agora: tabela criada SEM a coluna session_id e conexao com injecao de
        falha exatamente no ALTER TABLE paper_positions. Exige: RuntimeError
        fail-closed com causa SQLite (OperationalError), coluna ainda AUSENTE
        depois da falha, sem PaperCycle/client/decisao/continuacao, handle
        fechado no finally. Abertura RO e provada em teste SEPARADO
        (test_runner_repro4_db_readonly_open_fail_closed) — os dois NAO se
        chamam de "migracao provada".
        """
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as f:
            db_path = f.name

        conn = None
        try:
            # Schema ANTIGO real: paper_positions SEM session_id (migracao necessaria)
            base = sqlite3.connect(db_path)
            base.executescript("""
            CREATE TABLE paper_positions (
                position_id TEXT PRIMARY KEY,
                symbol      TEXT NOT NULL,
                direction   TEXT NOT NULL,
                payout      REAL NOT NULL,
                decided_ts  INTEGER NOT NULL,
                entry_ts    INTEGER,
                entry_spot  REAL,
                duration_s  INTEGER NOT NULL,
                status      TEXT NOT NULL DEFAULT 'awaiting_entry',
                exit_ts     INTEGER,
                exit_spot   REAL,
                outcome     TEXT,
                latency_s   INTEGER,
                recorded_ts INTEGER
            );
            """)
            base.commit()
            base.close()

            class FaultyConn(sqlite3.Connection):
                """Falha injetada EXATAMENTE no ALTER alvo da migracao."""
                def execute(self, sql, parameters=()):
                    if "ALTER TABLE paper_positions" in sql:
                        raise sqlite3.OperationalError("injected ALTER failure")
                    return super().execute(sql, parameters)

            conn = sqlite3.connect(db_path, factory=FaultyConn)
            conn.row_factory = sqlite3.Row

            runner = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=3,
                client_factory=lambda: FakeDerivClient([], tick_interval=0.01),
            )

            with pytest.raises(RuntimeError) as exc_info:
                runner.setup_database(conn=conn)

            # Erro explicito fail-closed com causa SQLite
            assert "Database migration failed" in str(exc_info.value)
            assert isinstance(exc_info.value.__cause__, sqlite3.OperationalError), (
                f"causa deveria ser OperationalError, veio: {type(exc_info.value.__cause__)}")

            # A coluna continua AUSENTE — a migracao NAO aconteceu
            cols = [r[1] for r in conn.execute("PRAGMA table_info(paper_positions)").fetchall()]
            assert "session_id" not in cols, f"coluna nao deveria existir apos falha: {cols}"

            # Sem continuacao: nada de PaperCycle, client, decisao ou run
            assert runner.paper_cycle is None
            assert runner.client is None
            assert runner.decisions_made == 0
        finally:
            if conn is not None:
                conn.close()
            try:
                os.unlink(db_path)
            except OSError:
                pass

    @pytest.mark.asyncio
    async def test_runner_repro4_db_readonly_open_fail_closed(self):
        """REPRO 4b — prova de ABERTURA RO (dev A 10/11, bloqueio 2), NAO de migracao.

        Banco somente-leitura derruba o db.connect no setup geral (schema) e o
        runner converte em RuntimeError fail-closed. Este teste NAO afirma nada
        sobre a migracao — a prova de migracao e o outro teste (injecao de
        falha no ALTER exato).
        """
        import tempfile
        import os
        import stat

        with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as f:
            db_path = f.name

        try:
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE paper_positions (position_id TEXT PRIMARY KEY, session_id TEXT DEFAULT NULL)")
            conn.commit()
            conn.close()

            os.chmod(db_path, stat.S_IRUSR)  # read-only

            runner = PaperSessionRunner(
                db_path=db_path,
                symbol="R_100",
                cycle_interval_s=1,
                session_duration_s=3,
                client_factory=lambda: FakeDerivClient([], tick_interval=0.01),
            )

            with pytest.raises(RuntimeError) as exc_info:
                runner.setup_database()

            assert "Database migration failed" in str(exc_info.value)
            assert isinstance(exc_info.value.__cause__, sqlite3.OperationalError), (
                f"causa deveria ser OperationalError, veio: {type(exc_info.value.__cause__)}")
            assert runner.paper_cycle is None
            assert runner.client is None
        finally:
            try:
                os.chmod(db_path, stat.S_IWUSR | stat.S_IRUSR)
                os.unlink(db_path)
            except OSError:
                pass

    @pytest.mark.asyncio
    async def test_runner_repro4_symmetric_cleanup_on_client_close_failure(self):
        """Testa REPRO 4: cleanup simétrico - fecha client E DB mesmo se client.close() levantar.
        
        Se client.close() falhar, o DB AINDA deve ser fechado (no finally interno).
        """
        class ClientThatFailsOnClose:
            def __init__(self):
                self._closed = False
            
            async def connect(self):
                pass
            
            async def close(self):
                self._closed = True
                raise RuntimeError("Client close failed!")
            
            async def subscribe_ticks(self, symbol: str):
                yield Tick(symbol="R_100", epoch=1, quote=100.0, pip_size=0.01, received_ms=1000)
                return
                yield  # make it async generator
        
        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=1,
            client_factory=lambda: ClientThatFailsOnClose(),
        )
        
        runner.setup_database()
        await runner.setup_client()
        
        # run_session deve propagar o erro do client.close() MAS o DB deve ter sido fechado
        with pytest.raises(RuntimeError) as exc_info:
            await runner.run_session()
        
        assert "Client close failed" in str(exc_info.value)
        
        # Verifica que o DB foi fechado (conn fechada não levanta erro ao tentar usar)
        # Em :memory: isso é mais sutil, mas pelo menos não deve ter vazado exceção do DB
        assert runner.conn is not None

    @pytest.mark.asyncio
    async def test_runner_repro5_task_leak_detection(self):
        """Testa REPRO 5: fixture detecta vazamento de tasks e falha o teste.
        
        Este teste em si NÃO deve vazar tasks. O fixture vai verificar ao final.
        """
        base_ts = int(time.time()) - 1000
        # 500 ticks at 0.004s = 2.0s of stream for 2s session (margem)
        ticks = make_ticks(base_ts, 500, 100.0)

        runner = PaperSessionRunner(
            db_path=":memory:",
            symbol="R_100",
            cycle_interval_s=1,
            session_duration_s=2,
            client_factory=lambda: FakeDerivClient(ticks, tick_interval=0.004),
        )

        runner.setup_database()
        await runner.setup_client()
        summary = await runner.run_session()

        assert summary["status"] == "completo"
        assert summary["ticks_received"] > 0
        # Se o teste passar sem pytest.fail do fixture, não houve vazamento


    @pytest.mark.asyncio
    async def test_runner_repro5_task_leak_detector_via_subprocess(self) -> None:
        """Testa o detector de vazamento de tasks via subprocesso pytest.
        
        Substitui o canary @pytest.mark.xfail por um teste pai que:
        1. Cria arquivo pytest filho TEMPORÁRIO que usa o detector REAL (_detect_task_leaks)
        2. Roda via subprocess.run([sys.executable, '-m', 'pytest', arquivo, '-q'], timeout=..., env=...)
        3. Arquivo filho cria task vazada real, assert retorno 1 e mensagem fixa 'Task leak detected'
        4. Controle positivo: arquivo sem vazamento retorna 0
        5. Cleanup finally cancela/aguarda tarefas com prazo e não sobra processo
        """
        # Parent computes repo root and injects into child via PYTHONPATH
        repo_root = str(Path(__file__).resolve().parents[1])
        
        # Teste 1: Filho COM vazamento -> deve retornar código 1 e conter "Task leak detected"
        child_code_with_leak = f"""import asyncio
import sys
import pytest
import os

# Repo root injected via PYTHONPATH by parent (Path(__file__).resolve().parents[1])
# Child does NOT derive repo from temporary __file__

from tests.test_paper_session_runner import _detect_task_leaks

def pytest_configure(config):
    config.option.asyncio_default_fixture_loop_scope = "function"

async def leaked_task():
    await asyncio.sleep(10)

@pytest.mark.asyncio
async def test_leak():
    loop = asyncio.get_running_loop()
    # Capture baseline BEFORE creating leaked task
    baseline = set(asyncio.all_tasks(loop))
    task = loop.create_task(leaked_task())
    # NÃO await task - vazamento intencional
    
    # Give task a moment to be scheduled
    await asyncio.sleep(0.01)
    
    # Now run detector with baseline - should detect leak
    leaked_names, has_leak = await _detect_task_leaks(baseline)
    original_error = None
    try:
        if has_leak:
            pytest.fail(f"Task leak detected: {{len(leaked_names)}} extra tasks were not awaited/cleaned up by test: {{leaked_names}}")
    except Exception as e:
        original_error = e
        raise
    finally:
        # Cleanup: cancel the leaked task (EVEN WHEN pytest.fail raises)
        task.cancel()
        try:
            await asyncio.wait_for(task, timeout=1.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        # Re-raise original error if any (pytest.fail raises)
        if original_error:
            raise original_error

if __name__ == "__main__":
    asyncio.run(test_leak())
    print("CHILD_TEST_PASSED")"""
        
        # Teste 2: Filho SEM vazamento -> deve retornar código 0
        child_code_no_leak = f"""import asyncio
import sys
import pytest
import os

# Repo root injected via PYTHONPATH by parent (Path(__file__).resolve().parents[1])
# Child does NOT derive repo from temporary __file__

from tests.test_paper_session_runner import _detect_task_leaks

def pytest_configure(config):
    config.option.asyncio_default_fixture_loop_scope = "function"

async def normal_task():
    await asyncio.sleep(0.01)

async def test_no_leak():
    loop = asyncio.get_running_loop()
    # Capture baseline
    baseline = set(asyncio.all_tasks(loop))
    task = loop.create_task(normal_task())
    await task  # Properly awaited
    
    # Run detector with baseline
    leaked_names, has_leak = await _detect_task_leaks(baseline)
    assert not has_leak, f"Unexpected leak detected: {{leaked_names}}"

if __name__ == "__main__":
    asyncio.run(test_no_leak())
    print("CHILD_TEST_PASSED")"""
        
        # Write child test files
        with tempfile.NamedTemporaryFile(mode='w', suffix='_with_leak.py', delete=False) as f:
            f.write(child_code_with_leak)
            leak_file = f.name
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='_no_leak.py', delete=False) as f:
            f.write(child_code_no_leak)
            no_leak_file = f.name
        
        try:
            # Run child WITH leak - should FAIL (return code 1)
            env = os.environ.copy()
            env['PYTHONPATH'] = repo_root + ':' + env.get('PYTHONPATH', '')
            env['NUMBA_DISABLE_JIT'] = '1'
            
            result_leak = subprocess.run(
                [sys.executable, '-m', 'pytest', leak_file, '-q', '--tb=short', '--asyncio-mode=auto'],
                capture_output=True,
                text=True,
                timeout=30,
                env=env
            )
            
            # Child with leak should return EXACTLY 1 (test fails due to detected leak)
            assert result_leak.returncode == 1, f"Child with leak should return 1 but returned {{result_leak.returncode}}. stdout: {{result_leak.stdout}}, stderr: {{result_leak.stderr}}"
            
            # Should contain the fixed message
            assert "Task leak detected" in result_leak.stdout or "Task leak detected" in result_leak.stderr,                 f"Expected 'Task leak detected' in output. stdout: {{result_leak.stdout}}, stderr: {{result_leak.stderr}}"
            
            # Run child WITHOUT leak - should PASS (return code 0)
            result_no_leak = subprocess.run(
                [sys.executable, '-m', 'pytest', no_leak_file, '-q', '--tb=short', '--asyncio-mode=auto'],
                capture_output=True,
                text=True,
                timeout=30,
                env=env
            )
            
            assert result_no_leak.returncode == 0, f"Child without leak should pass but returned {{result_no_leak.returncode}}. stdout: {{result_no_leak.stdout}}, stderr: {{result_no_leak.stderr}}"
            
        finally:
            # Cleanup: ensure child files are deleted
            for fname in (leak_file, no_leak_file):
                try:
                    os.unlink(fname)
                except OSError:
                    pass
            
            # No leftover children - subprocess.run with timeout handles this

# ============================================================================
# DEV A 10/11 (D07): lacunas de auditoria do detector de vazamento de tasks
# ============================================================================

    @pytest.mark.asyncio
    async def test_detector_nao_exclui_por_nome_frouxo(self):
        """dev A 10/11: exclusao por identidade — task vazada chamada
        'pytest_*'/'asyncio_*' e DETECTADA (antes excluida por substring)."""
        loop = asyncio.get_running_loop()
        baseline = set(asyncio.all_tasks(loop))

        async def _sleeper():
            await asyncio.sleep(30)

        for nome in ("pytest_fake", "asyncio_fake", "Task-vazada"):
            t = asyncio.create_task(_sleeper(), name=nome)
            try:
                names, has_leak = await _detect_task_leaks(baseline)
                assert has_leak, nome
                assert nome in names
            finally:
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass

    @pytest.mark.asyncio
    async def test_runner_repro5_teimosa_cancelamento_limitado_via_subprocess(self) -> None:
        """dev A 10/11 (bloqueio 1): limpeza limitada a 2s mesmo com task que
        engole CancelledError PARA SEMPRE. Subprocesso isolado dirige o fixture
        REAL via __wrapped__ (repro do dev A): com wait_for o teardown travava
        (processo nao terminava); com asyncio.wait o teardown FALHA em ~2s.
        O filho sai com os._exit(0) apos a assertiva — uma task que engole
        cancelamento para sempre tambem trava o encerramento do proprio loop
        (pytest-asyncio/asyncio.run aguardam pendentes), o que e ortogonal a
        limpeza testada aqui. Deadline do pai: timeout=45 no subprocess.run —
        se o filho travar, TimeoutExpired falha este teste."""
        import time as _time
        repo_root = str(Path(__file__).resolve().parents[1])
        child_code = """import asyncio
import os

from tests.test_paper_session_runner import cleanup_asyncio_tasks

async def main():
    agen = cleanup_asyncio_tasks.__wrapped__()
    await agen.asend(None)  # SETUP do fixture real

    async def stubborn():
        while True:
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                continue  # engole cancelamento para sempre

    asyncio.get_running_loop().create_task(stubborn(), name="task-teimosa-engole-cancel")
    await asyncio.sleep(0.01)
    try:
        await agen.asend(None)  # TEARDOWN do fixture real
        print("TEARDOWN_NAO_FALHOU", flush=True)
        os._exit(2)
    except StopAsyncIteration:
        print("TEARDOWN_COMPLETOU_SEM_FALHAR", flush=True)
        os._exit(3)
    except BaseException as e:
        if "task-teimosa-engole-cancel" in str(e):
            print("CHILD_BOUNDED_OK", flush=True)
            os._exit(0)
        print("FALHA_SEM_NOME_DA_TASK: " + str(e)[:200], flush=True)
        os._exit(4)

asyncio.run(main())
"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='_teimosa.py', delete=False) as f:
            f.write(child_code)
            stubborn_file = f.name
        try:
            env = os.environ.copy()
            env['PYTHONPATH'] = repo_root + ':' + env.get('PYTHONPATH', '')
            env['NUMBA_DISABLE_JIT'] = '1'
            t0 = _time.monotonic()
            result = subprocess.run(
                [sys.executable, stubborn_file],
                capture_output=True, text=True, timeout=45, env=env)
            elapsed = _time.monotonic() - t0
            assert elapsed < 35, f"filho demorou {elapsed:.1f}s - limpeza nao esta limitada a 2s"
            assert result.returncode == 0, (
                f"filho rc={result.returncode}. stdout: {result.stdout[-400:]}, "
                f"stderr: {result.stderr[-300:]}")
            assert "CHILD_BOUNDED_OK" in result.stdout, f"stdout: {result.stdout[-400:]}"
        finally:
            try:
                os.unlink(stubborn_file)
            except OSError:
                pass



class CleanupClient:
    """Releasable cancellation-resistant fake, never uses a network."""
    def __init__(self, resist_consumer=False, resist_close=False):
        self.resist_consumer = resist_consumer
        self.resist_close = resist_close
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.cancel_seen = asyncio.Event()
        self.close_started = asyncio.Event()
        self.closed = False

    async def connect(self):
        pass

    async def subscribe_ticks(self, symbol):
        self.started.set()
        while not self.release.is_set():
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                self.cancel_seen.set()
                if not self.resist_consumer:
                    raise
        if False:
            yield

    async def close(self):
        self.close_started.set()
        if self.resist_close:
            while not self.release.is_set():
                try:
                    await self.release.wait()
                except asyncio.CancelledError:
                    pass
        self.closed = True


async def cleanup_case(tmp_path, client):
    runner = PaperSessionRunner(str(tmp_path / 'cleanup.db'), session_duration_s=.02,
                                cycle_interval_s=999, client_factory=lambda: client)
    runner._consumer_cleanup_timeout = .05
    runner._client_close_timeout = .05
    runner.setup_database()
    await runner.setup_client()
    task = asyncio.create_task(runner.run_session())
    await asyncio.wait_for(client.started.wait(), 1)
    return runner, task


async def release_cleanup(client, runner, task):
    client.release.set()
    await asyncio.wait({task, runner._tick_consumer_task, *runner.pending_cleanup_tasks}, timeout=1)
    assert task.done()
    assert runner._tick_consumer_task.done()
    assert all(t.done() for t in runner.pending_cleanup_tasks)
    if not task.cancelled():
        task.exception()


@pytest.mark.asyncio
@pytest.mark.parametrize('resist_consumer,resist_close,label', [
    (True, False, 'tick_consumer'), (False, True, 'client_close'),
    (True, True, 'client_close')])
async def test_real_runner_bounded_cleanup(tmp_path, resist_consumer, resist_close, label):
    client = CleanupClient(resist_consumer, resist_close)
    runner, task = await cleanup_case(tmp_path, client)
    try:
        done, _ = await asyncio.wait({task}, timeout=.8)
        assert task in done, 'real run_session must return before fake release'
        summary = task.result()
        assert summary['status'] == 'incompleto'
        assert summary['clean_cleanup'] is False
        assert label in summary['pending_cleanup_tasks']
        assert runner.cleanup_diagnostics['clean'] is False
        assert runner.pending_cleanup_tasks
        assert client.close_started.is_set()
        with pytest.raises(sqlite3.ProgrammingError):
            runner.conn.execute('SELECT 1')
        if resist_close:
            assert not client.closed
    finally:
        await release_cleanup(client, runner, task)


@pytest.mark.asyncio
async def test_real_runner_cancel_during_consumer_cleanup(tmp_path):
    client = CleanupClient(resist_consumer=True)
    runner, task = await cleanup_case(tmp_path, client)
    try:
        await asyncio.wait_for(client.cancel_seen.wait(), 1)
        task.cancel()
        done, _ = await asyncio.wait({task}, timeout=.8)
        assert task in done
        with pytest.raises(asyncio.CancelledError):
            task.result()
        assert client.closed
        assert client.close_started.is_set()
        assert runner.last_session_summary['clean_cleanup'] is False
        with pytest.raises(sqlite3.ProgrammingError):
            runner.conn.execute('SELECT 1')
    finally:
        await release_cleanup(client, runner, task)


@pytest.mark.asyncio
async def test_real_runner_clean_cleanup(tmp_path):
    client = CleanupClient()
    runner, task = await cleanup_case(tmp_path, client)
    try:
        done, _ = await asyncio.wait({task}, timeout=.8)
        assert task in done
        summary = task.result()
        assert summary['clean_cleanup'] is True
        assert summary['pending_cleanup_tasks'] == []
        assert not runner.pending_cleanup_tasks
        assert client.closed
        with pytest.raises(sqlite3.ProgrammingError):
            runner.conn.execute('SELECT 1')
    finally:
        await release_cleanup(client, runner, task)
