#!/usr/bin/env python3
"""Runner de sessão paper trading em R_100 (60s por operação, 10+ minutos).

Coleta ticks públicos da Deriv (sem token, sem autenticação), executa o
ciclo paper existente a cada 60s, e gera relatório de sessão com operações,
resultado agregado e lucro/prejuízo paper em arquivo.

Uso:
  python scripts/run_paper_session.py [--duration 600] [--db data/paper_session.sqlite]
                                       [--report docs/paper_session_report.txt]
                                       [--symbol R_100]

Regras:
- Apenas conta demo (stream público, sem authorize)
- Duração padrão 600s (10 minutos), granularidade 60s por operação
- Usa engine.jobs.paper_cycle.PaperCycle e engine.agents.paper_reconciler
- Gera relatório textual em português (Brasil)
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Adiciona o root do projeto ao path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.jobs.paper_cycle import PaperCycle
from engine.models import Vote
from engine.storage import db

# DerivClient é importado lazy em setup_client para permitir testes offline

DERIV_WS_URL = "wss://ws.derivws.com/websockets/v3?app_id=1089"
DEFAULT_SYMBOL = "R_100"
DEFAULT_CYCLE_INTERVAL_S = 60
DEFAULT_OPERATION_DURATION_S = 60
DEFAULT_DURATION_S = 600  # 10 minutos
CYCLE_INTERVAL_S = 60  # 1 minuto entre ciclos
DEFAULT_DB = "data/paper_session.sqlite"
DEFAULT_REPORT = "docs/paper_session_report.txt"


class PaperSessionRunner:
    """Runner de sessão paper trading."""

    def __init__(
        self,
        db_path: str,
        symbol: str = DEFAULT_SYMBOL,
        cycle_interval_s: int = CYCLE_INTERVAL_S,
        session_duration_s: int = DEFAULT_DURATION_S,
        *,
        client_factory=None,  # para testes: factory que retorna client fake
    ):
        self.db_path = db_path
        self.symbol = symbol
        self.cycle_interval_s = cycle_interval_s
        self.session_duration_s = session_duration_s
        self.client_factory = client_factory
        self.conn = None
        self.paper_cycle = None
        self.client = None
        self.start_time = None
        self.ticks_received = 0
        self.decisions_made = 0
        self.session_id = None  # identifica a sessão para isolamento no DB
        self._tick_consumer_task: Optional[asyncio.Task] = None
        self._tick_queue: Optional[asyncio.Queue] = None
        self._stream_ended = False
        self._stream_error: Optional[str] = None
        self._stream_error_code: Optional[str] = None  # código normalizado
        self._completed_normally = False  # BLOQUEIO 1: track if session completed normally
        self._eof_signaled = False  # REPRO 2: flag para EOF não-bloqueante
        self._stream_error_class: Optional[str] = None  # REPRO 3: classe do erro normalizada
        # Bounded cleanup timeouts (D07)
        self._consumer_cleanup_timeout = 2.0
        self._client_close_timeout = 2.0
        self.pending_cleanup_tasks = set()
        self.cleanup_diagnostics = {}
        self.last_session_summary = None

    def setup_database(self, conn=None):
        """Configura o banco de dados.
        
        Args:
            conn: Optional pre-connected sqlite3.Connection. If provided, uses this
                  connection instead of creating a new one via db.connect().
                  Useful for testing migration failures with read-only connections.
        """
        self.session_id = f"sess_{uuid.uuid4().hex[:8]}_{int(time.time())}"
        if conn is not None:
            self.conn = conn
        else:
            # REPRO 4: fail-closed tambem na abertura — schema/migracao inicial
            # em banco somente-leitura vira RuntimeError explicito (dev A, D07)
            try:
                self.conn = db.connect(self.db_path)
            except Exception as e:
                raise RuntimeError(f"Database migration failed: {e}") from e
        # Garante que a tabela ticks existe (já no schema.sql)
        # PaperCycle cria paper_positions automaticamente
        # Adiciona session_id nas posições para isolamento
        self.conn.execute("""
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
        """)
        # Migração explícita: adiciona session_id se tabela já existia sem a coluna
        # REPRO 4: fail-closed - validar que a migração funcionou
        try:
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(paper_positions)").fetchall()]
            if "session_id" not in cols:
                self.conn.execute("ALTER TABLE paper_positions ADD COLUMN session_id TEXT DEFAULT NULL")
                self.conn.commit()
                # Validar que a coluna foi adicionada
                cols_after = [r[1] for r in self.conn.execute("PRAGMA table_info(paper_positions)").fetchall()]
                if "session_id" not in cols_after:
                    raise RuntimeError("Migration failed: session_id column not added")
        except Exception as e:
            # REPRO 4: falha real de migração -> erro explícito, sessão não prossegue
            raise RuntimeError(f"Database migration failed: {e}") from e

        self.paper_cycle = PaperCycle(self.conn)
        self.conn.commit()

    async def setup_client(self):
        """Conecta ao WebSocket público da Deriv (sem token)."""
        # Import lazy para não exigir websockets em testes offline
        if self.client_factory is not None:
            self.client = self.client_factory()
        else:
            from engine.data.deriv_client import DerivClient
            self.client = DerivClient(DERIV_WS_URL, app_id=1089, token="")
        await self.client.connect()
        # Não chama authorize() - stream público não precisa

    async def _tick_consumer(self) -> None:
        """Consumidor dedicado que lê ticks do stream e coloca na fila.
        Protege contra gaps silenciosos: a task de leitura persiste entre timeouts."""
        try:
            async for tick in self.client.subscribe_ticks(self.symbol):
                await self._tick_queue.put(tick)
        except asyncio.CancelledError:
            # Cancelamento esperado ao final da sessão: não é erro
            raise
        except Exception as e:
            # REPRO 3: guardar SOMENTE código allowlisted (classe), NUNCA a mensagem bruta
            self._stream_error_class = type(e).__name__.upper()
            self._stream_error = f"StreamError:{self._stream_error_class}"
            self._stream_error_code = self._stream_error_class
        finally:
            self._stream_ended = True
            # REPRO 2: sinal de EOF NÃO bloqueante - usa put_nowait com fallback
            self._signal_eof_nonblocking()

    def _signal_eof_nonblocking(self) -> None:
        """Sinaliza EOF de forma não-bloqueante."""
        if self._eof_signaled:
            return
        self._eof_signaled = True
        try:
            self._tick_queue.put_nowait(None)
        except asyncio.QueueFull:
            # Queue cheia: descarta o sinal EOF (o loop principal detecta _stream_ended)
            pass

    def _init_session_summary(self) -> dict:
        """Inicializa o dicionário de resumo da sessão."""
        return {
            "session_id": self.session_id,
            "trades": [],
            "total_trades": 0,
            "wins": 0,
            "losses": 0,
            "voids": 0,
            "pending": 0,
            "total_pnl": 0.0,
            "start_ts": int(self.start_time),
            "end_ts": None,
            "ticks_received": 0,
            "decisions_made": 0,
            "status": "running",
            "stream_error": None,
            "stream_error_code": None,
        }

    def _process_available_ticks(self, session_summary: dict) -> int:
        """Processa todos os ticks disponíveis na fila (non-blocking).
        Retorna o número de ticks processados."""
        if self._tick_queue is None:
            return 0
        ticks_processed = 0
        while ticks_processed < 100:  # limite por iteração para não travar
            try:
                tick = self._tick_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

            if tick is None:  # EOF sinalizado pelo consumidor (clean ou erro)
                self._stream_ended = True
                break

            # Insere tick no banco
            db.insert_ticks(self.conn, [tick])
            self.ticks_received += 1
            session_summary["ticks_received"] += 1
            ticks_processed += 1

        return ticks_processed

    async def _wait_for_next_tick(self, timeout: float) -> Optional[object]:
        """Aguarda próximo tick com timeout.
        
        Retorna o tick se recebido, None se EOF, ou levanta TimeoutError.
        """
        try:
            return await asyncio.wait_for(self._tick_queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            raise
        except asyncio.CancelledError:
            raise

    async def run_session(self) -> dict:
        """Executa a sessão completa de paper trading."""
        self.start_time = time.time()
        monotonic_deadline = time.monotonic() + self.session_duration_s
        self._completed_normally = False  # reset

        print(f"Iniciando sessão PAPER/synthetic_proxy: {self.session_duration_s}s, "
              f"ciclo a cada {self.cycle_interval_s}s, símbolo {self.symbol}")
        print(f"Banco: {self.db_path}")
        print(f"Session ID: {self.session_id}")

        # Fila de ticks e consumidor dedicado
        self._tick_queue = asyncio.Queue(maxsize=10000)
        self._tick_consumer_task = asyncio.create_task(self._tick_consumer())

        session_summary = self._init_session_summary()
        last_cycle_mono = time.monotonic()

        try:
            while time.monotonic() < monotonic_deadline:
                remaining = monotonic_deadline - time.monotonic()
                if remaining <= 0:
                    break

                # 1. Processa todos os ticks já disponíveis na fila
                self._process_available_ticks(session_summary)

                # 2. Se stream acabou ANTES do deadline = incompleto (mesmo sem erro)
                if self._stream_ended:
                    session_summary["status"] = "incompleto"
                    if self._stream_error:
                        session_summary["stream_error"] = self._stream_error
                        session_summary["stream_error_code"] = self._stream_error_code
                    else:
                        session_summary["stream_error"] = "stream_ended_prematurely"
                        session_summary["stream_error_code"] = "EOF"
                    break

                # 3. Executa ciclo paper se chegou a hora (usa monotonic para cadência)
                now_mono = time.monotonic()
                if now_mono - last_cycle_mono >= self.cycle_interval_s:
                    last_cycle_mono = now_mono
                    await self._run_paper_cycle(session_summary)

                # 4. Aguarda próximo tick ou timeout curto para checar deadline
                try:
                    tick = await self._wait_for_next_tick(min(0.1, remaining))
                except asyncio.TimeoutError:
                    # Sem tick neste intervalo, continua o loop
                    # Verifica se stream morreu silenciosamente ANTES do deadline
                    if self._stream_ended and self._tick_queue.empty():
                        session_summary["status"] = "incompleto"
                        session_summary["stream_error"] = self._stream_error or "stream_ended_prematurely"
                        session_summary["stream_error_code"] = self._stream_error_code or "EOF"
                    continue

                # 5. Processa o tick que o wait_for consumiu (BUG FIX: não perder o tick!)
                if tick is None:  # EOF
                    self._stream_ended = True
                    continue

                db.insert_ticks(self.conn, [tick])
                self.ticks_received += 1
                session_summary["ticks_received"] += 1

            # Se saiu do loop por deadline (não por break de stream_ended), marca como completo
            if session_summary["status"] == "running":
                self._completed_normally = True
                session_summary["status"] = "completo"

            # Drena posições pendentes ao final da sessão
            # Passa deadline estendido para o drain: espera até o vencimento das posições
            # (máximo decided_ts + duration_s + margem) ou 30s após fim da sessão
            # _calculate_drain_deadline retorna wall-clock; _drain_pending_positions converte para monotonic
            drain_deadline_wall = self._calculate_drain_deadline(monotonic_deadline)
            await self._drain_pending_positions(session_summary, drain_deadline_wall)

        finally:
            session_summary["end_ts"] = int(time.time())
            session_summary["decisions_made"] = self.decisions_made
            self.last_session_summary = session_summary
            # Keep cleanup alive if the caller is cancelled while it runs.
            # Each resource wait has its own deadline; DB close is synchronous.
            cleanup = asyncio.create_task(self._cleanup_resources(session_summary))
            cancelled = None
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError as exc:
                    cancelled = exc
            error = cleanup.result()
            if cancelled is not None:
                raise cancelled
            if error is not None:
                raise error
        return session_summary

    def _retain_pending_cleanup(self, task):
        self.pending_cleanup_tasks.add(task)
        def finished(done):
            self.pending_cleanup_tasks.discard(done)
            if not done.cancelled():
                done.exception()  # retrieve late failures without printing private text
        task.add_done_callback(finished)

    async def _cleanup_resources(self, summary):
        """Bound each wait, not process exit. A resistant task may remain alive.

        No in-process coroutine can force another coroutine to stop. Retained
        pending tasks and diagnostics are available to a supervising caller.
        asyncio.run() itself may still wait at shutdown on a resistant task.
        """
        diagnostics = {"clean": True, "pending_tasks": [], "errors": []}
        self.cleanup_diagnostics = diagnostics
        first_error = None

        async def wait_resource(task, timeout, label, cancel_first=False):
            nonlocal first_error
            if cancel_first and not task.done():
                task.cancel()
            done, _ = await asyncio.wait({task}, timeout=timeout)
            if task not in done:
                if not cancel_first:
                    task.cancel()
                self._retain_pending_cleanup(task)
                diagnostics["pending_tasks"].append(label)
                diagnostics["errors"].append(label + ":TimeoutError")
                return
            try:
                task.result()
            except asyncio.CancelledError:
                if not cancel_first:
                    diagnostics["errors"].append(label + ":CancelledError")
            except BaseException as exc:
                diagnostics["errors"].append(label + ":" + type(exc).__name__)
                if first_error is None:
                    first_error = exc

        try:
            try:
                if self._tick_consumer_task is not None:
                    await wait_resource(self._tick_consumer_task,
                                        self._consumer_cleanup_timeout,
                                        "tick_consumer", cancel_first=True)
            finally:
                if self.client is not None:
                    close_task = asyncio.create_task(self.client.close())
                    await wait_resource(close_task, self._client_close_timeout,
                                        "client_close")
        finally:
            try:
                if self.conn is not None:
                    self.conn.close()
            except BaseException as exc:
                diagnostics["errors"].append("db_close:" + type(exc).__name__)
                if first_error is None:
                    first_error = exc
            diagnostics["clean"] = not diagnostics["errors"]
            summary["clean_cleanup"] = diagnostics["clean"]
            summary["pending_cleanup_tasks"] = list(diagnostics["pending_tasks"])
            if not diagnostics["clean"]:
                summary["status"] = "incompleto"
                summary["cleanup_errors"] = list(diagnostics["errors"])
                # Preserve an earlier stream error rather than relabeling it.
                if not summary.get("stream_error_code"):
                    summary["stream_error_code"] = (
                        "CLEANUP_TIMEOUT" if diagnostics["pending_tasks"] else "CLEANUP_ERROR")
                    summary["stream_error"] = "; ".join(diagnostics["errors"])
        return first_error

    def _calculate_drain_deadline(self, session_deadline: float) -> float:
        """Calcula deadline para o drain: espera até o vencimento das posições pendentes.
        
        Usa o máximo entre:
        - 30s após fim da sessão (em wall-clock)
        - max(decided_ts + duration_s) das posições pending/awaiting_entry desta sessão + 5s margem
        Retorna deadline em wall-clock (segundos desde epoch).
        """
        import time
        # Deadline padrão: 30s após fim da sessão (em wall-clock)
        default_deadline_wall = time.time() + 30.0
        
        # Busca o máximo decided_ts + duration_s das posições desta sessão
        rows = self.conn.execute(
            "SELECT decided_ts, duration_s FROM paper_positions"
            " WHERE session_id=? AND status IN ('awaiting_entry', 'pending')",
            (self.session_id,)
        ).fetchall()
        
        if not rows:
            return default_deadline_wall
        
        max_expiry = max(decided_ts + duration_s for decided_ts, duration_s in rows)
        # Adiciona 5s de margem para latência
        expiry_deadline_wall = max_expiry + 5.0
        
        # Retorna o deadline em wall-clock (segundos desde epoch)
        return max(default_deadline_wall, expiry_deadline_wall)


    async def _drain_pending_positions(self, session_summary: dict, deadline_wall: float = None):
        """Processa e relata posições que ficaram pendentes no fim da sessão.

        Isolado por session_id: filtra ANTES de chamar PaperCycle.
        Espera ticks de vencimento até deadline; marca não resolvido explicitamente.
        deadline_wall: deadline em wall-clock (time.time()), não monotonic.
        """
        import time
        # Converte deadline de wall-clock para monotonic para o loop
        if deadline_wall is not None:
            deadline_mono = time.monotonic() + (deadline_wall - time.time())
        else:
            deadline_mono = time.monotonic() + 30.0  # fallback
        
        # 1. Obtém position_ids desta sessão ANTES de mutar estado global
        pos_ids = [r[0] for r in self.conn.execute(
            "SELECT position_id FROM paper_positions WHERE session_id=? AND status IN ('awaiting_entry', 'pending')",
            (self.session_id,)
        ).fetchall()]

        if not pos_ids:
            return

        # 2. Tenta preencher entradas APENAS das posições desta sessão
        # (usa PaperCycle._fill_entries mas ele é global; reimplementa filtrado)
        await self._fill_entries_for_session(pos_ids)

        # 3. Espera ticks de vencimento até deadline, reconciliando periodicamente
        # REPRO 1: durante a espera, continuar processando queue/entradas (persistir ticks, re-preencher entradas)
        await self._wait_and_reconcile_until(pos_ids, session_summary, deadline_mono)

        # 4. Reporta posições que ainda não têm preço (ainda pending)
        pending = self.conn.execute(
            "SELECT position_id, status FROM paper_positions WHERE session_id=? AND status IN ('awaiting_entry', 'pending')",
            (self.session_id,)
        ).fetchall()
        for pos_id, status in pending:
            print(f"    Pendente ao fim da sessão: {pos_id} ({status})")
            session_summary["trades"].append({
                "signal_id": pos_id,
                "direction": "UNKNOWN",
                "entry_ts": None,
                "exit_ts": None,
                "outcome": "pending",
                "latency_s": None,
                "payout": None,
            })
            session_summary["total_trades"] += 1
            session_summary["pending"] += 1
            # pending NÃO conta como void, NÃO altera WR nem denominador de resolvidas

    async def _fill_entries_for_session(self, pos_ids: list[str]) -> None:
        """Preenche entradas apenas para position_ids desta sessão."""
        if not pos_ids:
            return
        placeholders = ",".join("?" * len(pos_ids))
        rows = self.conn.execute(
            f"SELECT position_id, symbol, decided_ts FROM paper_positions"
            f" WHERE status='awaiting_entry' AND position_id IN ({placeholders})",
            pos_ids
        ).fetchall()
        for position_id, symbol, decided_ts in rows:
            hit = self.conn.execute(
                "SELECT epoch, quote FROM ticks WHERE symbol=? AND epoch BETWEEN ? AND ?"
                " ORDER BY epoch LIMIT 1",
                (symbol, decided_ts + 1, min(decided_ts + 5, int(time.time())))
            ).fetchone()
            if hit is not None:
                self.conn.execute(
                    "UPDATE paper_positions SET entry_ts=?, entry_spot=?,"
                    " status='pending' WHERE position_id=?",
                    (hit[0], hit[1], position_id)
                )
        self.conn.commit()

    async def _wait_and_reconcile_until(
        self, pos_ids: list[str], session_summary: dict, deadline: float = None
    ) -> None:
        """Espera ticks de vencimento e reconcilia periodicamente até deadline.
        
        REPRO 1: durante a espera até o deadline, continuar processando queue/entradas
        (persistir ticks, re-preencher entradas) - SEM tomar novas decisões de trade.
        """
        from engine.agents.paper_reconciler import PaperPosition, reconcile_many

        # If no deadline provided, use a far future time (for test compatibility)
        effective_deadline = deadline if deadline is not None else (time.monotonic() + 86400)
        while time.monotonic() < effective_deadline:
            # REPRO 1: processar ticks disponíveis na fila durante o drain
            self._process_available_ticks(session_summary)
            
            # Re-preencher entradas para posições awaiting_entry que receberam tick durante a espera
            await self._fill_entries_for_session(pos_ids)

            # Filtra posições pendentes desta sessão
            placeholders = ",".join("?" * len(pos_ids))
            rows = self.conn.execute(
                f"SELECT position_id, symbol, direction, entry_ts, entry_spot, duration_s"
                f" FROM paper_positions WHERE status='pending' AND position_id IN ({placeholders})",
                pos_ids
            ).fetchall()

            if not rows:
                break  # todas resolvidas ou sem pendentes

            positions = [PaperPosition(*r) for r in rows]

            def spot_at(symbol: str, earliest: int, latest: int):
                row = self.conn.execute(
                    "SELECT epoch, quote FROM ticks WHERE symbol=? AND epoch BETWEEN ? AND ?"
                    " ORDER BY epoch LIMIT 1",
                    (symbol, earliest, min(latest, int(time.time())))
                ).fetchone()
                return (int(row[0]), float(row[1])) if row else None

            outcomes, still_pending = reconcile_many(positions, spot_at, tolerance_s=5)

            for out in outcomes:
                # Verifica se ainda pertence a esta sessão (proteção extra)
                pos_row = self.conn.execute(
                    "SELECT direction, entry_ts, payout FROM paper_positions"
                    " WHERE position_id=? AND session_id=?",
                    (out.position_id, self.session_id)
                ).fetchone()
                if pos_row is None:
                    # Posição não pertence a esta sessão: NÃO inventa fallback, ignora
                    continue
                actual_direction, actual_entry_ts, actual_payout = pos_row

                # void = sem medição (None), não -1 nem 0 silencioso
                payout_val = (actual_payout - 1.0) if out.outcome == "win" else (None if out.outcome == "void" else -1.0)  # lucro = total-1

                trade_info = {
                    "signal_id": out.position_id,
                    "direction": actual_direction,
                    "entry_ts": actual_entry_ts,
                    "exit_ts": out.exit_ts,
                    "outcome": out.outcome,
                    "latency_s": out.latency_s,
                    "payout": payout_val,
                }
                session_summary["trades"].append(trade_info)
                session_summary["total_trades"] += 1

                if out.outcome == "win":
                    session_summary["wins"] += 1
                    session_summary["total_pnl"] += actual_payout
                elif out.outcome == "loss":
                    session_summary["losses"] += 1
                    session_summary["total_pnl"] -= 1.0
                else:
                    session_summary["voids"] += 1

                print(f"    Resolvido (drain): {out.outcome.upper()} (latência {out.latency_s}s)")

                # Atualiza a posição no banco para marcá-la como resolvida
                self.conn.execute(
                    "UPDATE paper_positions SET status='resolved', exit_ts=?, exit_spot=?,"
                    " outcome=?, latency_s=?, recorded_ts=? WHERE position_id=?",
                    (out.exit_ts, out.exit_spot, out.outcome, out.latency_s,
                     int(time.time()), out.position_id)
                )
                self.conn.commit()

            if not still_pending:
                break

            # Pequena pausa antes de tentar de novo (evita busy loop)
            await asyncio.sleep(0.1)

    async def _run_paper_cycle(self, session_summary: dict):
        """Executa um ciclo do paper trading."""
        # PROXY SINTÉTICO: decisões simuladas para demonstração offline
        # Origem: synthetic_proxy — NÃO é orquestrador nem conta demo autenticada
        direction = "CALL" if self.decisions_made % 2 == 0 else "PUT"

        payout = 1.95  # payout TOTAL (stake+lucro); equivale a taxa 0.95
        duration_s = 60

        signal_id = f"{self.session_id}_dec_{self.decisions_made}"
        decided_ts = int(time.time())

        votes = [
            Vote(agent_name="favor", approve=True, confidence=0.8, rationale="tendência"),
            Vote(agent_name="contra", approve=False, confidence=0.6, rationale="exaustão"),
        ]

        # Registra a decisão no paper cycle com session_id
        recorded = self.paper_cycle.record_decision(
            signal_id=signal_id,
            symbol=self.symbol,
            direction=direction,
            regime="trend",
            duration_s=duration_s,
            payout=payout,
            votes=votes,
            decided_ts=decided_ts,
        )

        if recorded:
            # Atualiza session_id na posição recém-criada
            self.conn.execute(
                "UPDATE paper_positions SET session_id=? WHERE position_id=?",
                (self.session_id, signal_id)
            )
            self.conn.commit()
            self.decisions_made += 1
            print(f"  Decisão #{self.decisions_made}: {direction} @ {decided_ts} [synthetic_proxy]")

        # Processa entradas pendentes e resolve posições vencidas APENAS desta sessão
        # BLOQUEIO 2: PaperCycle.on_new_prices() opera GLOBALMENTE.
        # Precisamos filtrar por session_id ANTES de reconciliar.
        # Usamos implementação local filtrada em vez de chamar o método global.
        await self._process_session_positions(session_summary)

    async def _process_session_positions(self, session_summary: dict):
        """Processa entradas pendentes e resolve posições vencidas APENAS desta sessão.
        Substitui PaperCycle.on_new_prices() que opera globalmente.
        """
        from engine.agents.paper_reconciler import PaperPosition, reconcile_many

        # 1. Preenche entradas (awaiting_entry -> pending) apenas desta sessão
        awaiting = self.conn.execute(
            "SELECT position_id, symbol, decided_ts FROM paper_positions"
            " WHERE status='awaiting_entry' AND session_id=?",
            (self.session_id,)
        ).fetchall()
        for position_id, symbol, decided_ts in awaiting:
            hit = self.conn.execute(
                "SELECT epoch, quote FROM ticks WHERE symbol=? AND epoch BETWEEN ? AND ?"
                " ORDER BY epoch LIMIT 1",
                (symbol, decided_ts + 1, min(decided_ts + 5, int(time.time())))
            ).fetchone()
            if hit is not None:
                self.conn.execute(
                    "UPDATE paper_positions SET entry_ts=?, entry_spot=?,"
                    " status='pending' WHERE position_id=?",
                    (hit[0], hit[1], position_id)
                )
        self.conn.commit()

        # 2. Reconcilia posições pending desta sessão
        rows = self.conn.execute(
            "SELECT position_id, symbol, direction, entry_ts, entry_spot, duration_s"
            " FROM paper_positions WHERE status='pending' AND session_id=?",
            (self.session_id,)
        ).fetchall()

        if not rows:
            return

        positions = [PaperPosition(*r) for r in rows]

        def spot_at(symbol: str, earliest: int, latest: int):
            row = self.conn.execute(
                "SELECT epoch, quote FROM ticks WHERE symbol=? AND epoch BETWEEN ? AND ?"
                " ORDER BY epoch LIMIT 1",
                (symbol, earliest, min(latest, int(time.time())))
            ).fetchone()
            return (int(row[0]), float(row[1])) if row else None

        outcomes, still_pending = reconcile_many(positions, spot_at, tolerance_s=5)

        for out in outcomes:
            # Verifica se ainda pertence a esta sessão (proteção extra)
            pos_row = self.conn.execute(
                "SELECT direction, entry_ts, payout FROM paper_positions"
                " WHERE position_id=? AND session_id=?",
                (out.position_id, self.session_id)
            ).fetchone()
            if pos_row is None:
                # Posição não pertence a esta sessão: NÃO inventa fallback, ignora
                continue
            actual_direction, actual_entry_ts, actual_payout = pos_row

            # void = sem medição (None), não -1 nem 0 silencioso
            payout_val = actual_payout if out.outcome == "win" else (None if out.outcome == "void" else -1.0)

            trade_info = {
                "signal_id": out.position_id,
                "direction": actual_direction,
                "entry_ts": actual_entry_ts,
                "exit_ts": out.exit_ts,
                "outcome": out.outcome,
                "latency_s": out.latency_s,
                "payout": payout_val,
            }
            session_summary["trades"].append(trade_info)
            session_summary["total_trades"] += 1

            if out.outcome == "win":
                session_summary["wins"] += 1
                session_summary["total_pnl"] += actual_payout
            elif out.outcome == "loss":
                session_summary["losses"] += 1
                session_summary["total_pnl"] -= 1.0
            else:
                session_summary["voids"] += 1

            print(f"    Resolvido: {out.outcome.upper()} (latência {out.latency_s}s)")

            # Atualiza a posição no banco para marcá-la como resolvida
            self.conn.execute(
                "UPDATE paper_positions SET status='resolved', exit_ts=?, exit_spot=?,"
                " outcome=?, latency_s=?, recorded_ts=? WHERE position_id=?",
                (out.exit_ts, out.exit_spot, out.outcome, out.latency_s,
                 int(time.time()), out.position_id)
            )
            self.conn.commit()

    def generate_report(self, summary: dict) -> str:
        """Gera relatório textual da sessão."""
        start_dt = datetime.fromtimestamp(summary["start_ts"], tz=timezone.utc)
        end_dt = datetime.fromtimestamp(summary["end_ts"], tz=timezone.utc)
        duration_s = summary["end_ts"] - summary["start_ts"]

        lines = []
        lines.append("=" * 60)
        lines.append("RELATÓRIO DE SESSÃO PAPER TRADING — R_100 (PAPER/synthetic_proxy)")
        lines.append("=" * 60)
        lines.append("")
        lines.append(f"Período: {start_dt.strftime('%d/%m/%Y %H:%M:%S')} – "
                     f"{end_dt.strftime('%H:%M:%S')} UTC")
        lines.append(f"Duração: {duration_s}s ({duration_s/60:.1f} min)")
        lines.append(f"Símbolo: {self.symbol}")
        lines.append(f"Intervalo de ciclo: {self.cycle_interval_s}s")
        lines.append(f"Duração por operação: 60s")
        lines.append(f"Session ID: {summary.get('session_id', 'N/A')}")
        lines.append(f"Status da sessão: {summary.get('status', 'desconhecido')}")
        if summary.get("stream_error"):
            lines.append(f"Erro de stream: {summary['stream_error']}")
        lines.append("")
        lines.append("-" * 60)
        lines.append("RESUMO AGREGADO")
        lines.append("-" * 60)
        lines.append(f"Ticks recebidos:     {summary['ticks_received']}")
        lines.append(f"Decisões registradas: {summary['decisions_made']}")
        # GAP: pending != void - excluir do denominador
        # CORREÇÃO MÉTRICA: WR binário sobre wins+losses (voids excluídos)
        resolved_binary = summary['wins'] + summary['losses']
        lines.append(f"Operações resolvidas (win/loss/void): {summary['total_trades'] - summary.get('pending', 0)}")
        lines.append(f"  Vitórias (WIN):     {summary['wins']}")
        lines.append(f"  Derrotas (LOSS):    {summary['losses']}")
        lines.append(f"  Empates (VOID):     {summary['voids']}")
        if summary.get("pending", 0):
            lines.append(f"  Pendentes (sem preço): {summary['pending']}")
        lines.append("")

        if resolved_binary > 0:
            win_rate = summary['wins'] / resolved_binary * 100
            lines.append(f"Taxa de acerto (binária, win/loss): {win_rate:.1f}% (voids excluídos: {summary['voids']})")
        elif summary['total_trades'] - summary.get('pending', 0) > 0:
            # Apenas voids
            lines.append("Taxa de acerto (binária, win/loss): N/A (apenas voids, sem wins/losses)")

        # Unidade: pontos de payout (não moeda) — apenas operações resolvidas
        lines.append(f"P&L Paper (payout pts): {summary['total_pnl']:+.2f}")
        lines.append("")

        lines.append("-" * 60)
        lines.append("DETALHE DAS OPERAÇÕES")
        lines.append("-" * 60)

        if not summary["trades"]:
            lines.append("Nenhuma operação resolvida no período.")
        else:
            for i, t in enumerate(summary["trades"], 1):
                entry_str = "N/A" if t["entry_ts"] is None else datetime.fromtimestamp(t["entry_ts"], tz=timezone.utc).strftime('%H:%M:%S')
                exit_str = "N/A" if t["exit_ts"] is None else datetime.fromtimestamp(t["exit_ts"], tz=timezone.utc).strftime('%H:%M:%S')
                pnl_str = "N/A" if t["payout"] is None else f"{t['payout']:+.2f}"
                lat_str = "N/A" if t["latency_s"] is None else f"{t['latency_s']}s"
                lines.append(
                    f"{i:2d}. {t['signal_id']} | "
                    f"Entrada: {entry_str} | "
                    f"Saída: {exit_str} | "
                    f"{t['outcome'].upper():7s} | "
                    f"Lat: {lat_str} | "
                    f"P&L: {pnl_str}"
                )

        lines.append("")
        lines.append("-" * 60)
        lines.append("NOTAS")
        lines.append("-" * 60)
        lines.append("• Sessão em modo PAPER/synthetic_proxy (simulação por preço, proxy=True, calibrated=False)")
        lines.append("• Stream público da Deriv (wss://ws.derivws.com), sem token, sem authorize (conta virtual)")
        lines.append("• Ciclo paper: engine.jobs.paper_cycle.PaperCycle + paper_reconciler")
        lines.append("• Payout assumido: 1.95 (total; taxa 0.95) para R_100 rise/fall")
        lines.append("• ORIGEM DAS DECISÕES: PAPER/synthetic_proxy (CALL/PUT alternado, votos fictícios)")
        lines.append("  – NÃO é orquestrador/ecossistema, NÃO é conta DEMO autenticada")
        lines.append("  – confidence 0.8/0.6 e payout 1.95 (total; taxa 0.95) são ASSUMIDOS para demonstração")
        lines.append("• VOID = sem medição (null), não -1 nem 0 silencioso")
        lines.append("• Pendentes = sem preço de vencimento; NÃO entram no denominador do WR")
        lines.append("• Unidade de P&L: pontos de payout (adimensional), NÃO moeda (R$)")
        lines.append("")
        lines.append("=" * 60)
        lines.append(f"Gerado em: {datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M:%S')} UTC")
        lines.append("=" * 60)

        return "\n".join(lines)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=DEFAULT_DURATION_S,
                        help=f"Duração da sessão em segundos (padrão: {DEFAULT_DURATION_S})")
    parser.add_argument("--db", default=DEFAULT_DB,
                        help=f"Caminho do banco SQLite (padrão: {DEFAULT_DB})")
    parser.add_argument("--report", default=DEFAULT_REPORT,
                        help=f"Caminho do arquivo de relatório (padrão: {DEFAULT_REPORT})")
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL,
                        help=f"Símbolo (padrão: {DEFAULT_SYMBOL})")
    parser.add_argument("--cycle-interval", type=int, default=CYCLE_INTERVAL_S,
                        help=f"Intervalo entre ciclos paper em segundos (padrão: {CYCLE_INTERVAL_S})")
    args = parser.parse_args()

    # Validações
    if args.duration < 60:
        print("ERRO: Duração mínima 60s", file=sys.stderr)
        return 1
    if args.cycle_interval < 10:
        print("ERRO: Intervalo mínimo 10s", file=sys.stderr)
        return 1

    # Garante diretórios
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)

    runner = PaperSessionRunner(
        db_path=args.db,
        symbol=args.symbol,
        cycle_interval_s=args.cycle_interval,
        session_duration_s=args.duration,
    )

    try:
        runner.setup_database()
        try:
            await runner.setup_client()
        except Exception:
            # REPRO 4: Cleanup simétrico - fecha client E DB mesmo se client.close() levantar
            client_close_error = None
            if runner.client:
                try:
                    await runner.client.close()
                except Exception as e:
                    client_close_error = e
            if runner.conn:
                runner.conn.close()
            if client_close_error:
                raise client_close_error
            raise
        summary = await runner.run_session()
        # DB already closed by run_session
        report = runner.generate_report(summary)

        # Salva relatório
        Path(args.report).write_text(report, encoding="utf-8")
        print(f"\nRelatório salvo em: {args.report}")
        print(report)

        return 0
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.")
        if runner.conn:
            runner.conn.close()
        return 130
    except Exception as e:
        # REPRO 3: Normaliza erro: classe + código em vez de traceback cru
        # NUNCA imprimir a mensagem bruta (pode conter token/URL/dados sensíveis)
        error_code = type(e).__name__.upper()
        print(f"ERRO [{error_code}]", file=sys.stderr)
        if runner.conn:
            runner.conn.close()
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
