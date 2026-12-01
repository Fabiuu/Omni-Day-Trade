"""Ligação do stream público 24/7 ao motor (_serve).

Substitui o caminho legacy (DerivClient + TickRecorder) na ingesta de ticks:
UM socket público supervisionado -> TickWriter (schema real) -> tabela ticks.
Velas agregadas de ticks NUNCA tocam a tabela oficial candles (OHLC da
corretora): ficam em candles_local_ticks com source explícito, e consumidores
escolhem a fonte conscientemente. Sem token, sem auth: dados públicos.

Lacunas: GapLedger (queda/restart/writer abrem gap, 1º tick fecha).
AINDA NÃO INTEGRADOS (documentado, não é completo): RateBudget/pacing do
catálogo (AssetCatalog), GapBackfiller e retention. O supervisor cuida de
ticks ao vivo; histórico/6 meses vêm do caminho de candles já existente.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import time

from engine.data.stream.core import ReconnectBudget, Registry, TickValidator
from engine.data.stream.data import CandleAggregator60, TickWriter
from engine.data.stream.gaps import GapLedger
from engine.data.stream.supervisor import (SessionRefusalBudget, StreamLatched,
                                           StreamSupervisor,
                                           TransientDisconnect)

_LOCAL_CANDLES_DDL = """
CREATE TABLE IF NOT EXISTS candles_local_ticks(
  symbol TEXT NOT NULL,
  granularity_s INTEGER NOT NULL,
  epoch INTEGER NOT NULL,
  open REAL NOT NULL,
  high REAL NOT NULL,
  low REAL NOT NULL,
  close REAL NOT NULL,
  ticks INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'local_tick_aggregate',
  PRIMARY KEY (symbol, granularity_s, epoch));
"""


def current_rss_kb() -> int:
    """RSS CORRENTE do processo (não o pico histórico ru_maxrss, que latcheia
    o supervisor para sempre depois de qualquer pico)."""
    try:
        with open("/proc/self/statm") as fh:
            resident_pages = int(fh.read().split()[1])
        return resident_pages * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except (OSError, ValueError, IndexError):
        return 0


class WsTransport:
    """Transporte real: 1 websocket público. recv com timeout é daqui — o
    supervisor nunca envolve o iterador em wait_for. Fechamento/falha de rede
    vira TransientDisconnect (reconexão com backoff é do supervisor)."""

    def __init__(self, ws):
        self._ws = ws

    async def send(self, data: str) -> None:
        import websockets
        try:
            await self._ws.send(data)
        except (websockets.ConnectionClosed, OSError) as exc:
            raise TransientDisconnect("send_failed") from exc

    async def recv(self, timeout_s: float):
        import websockets
        try:
            return await asyncio.wait_for(self._ws.recv(), timeout=timeout_s)
        except (websockets.ConnectionClosed, OSError) as exc:
            raise TransientDisconnect("socket_closed") from exc

    async def close(self) -> None:
        try:
            await self._ws.close()
        except Exception:
            pass


def _handshake_status(exc: BaseException):
    """Status HTTP de handshake recusado (InvalidStatus/InvalidStatusCode do
    websockets — NÃO são OSError). None quando não é recusa de handshake."""
    if type(exc).__name__ not in ("InvalidStatus", "InvalidStatusCode"):
        return None
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(exc, "status_code", None)
    return status


def boot_memory_ceiling_kb(*, cgroup_v2="/sys/fs/cgroup/memory.max",
                           cgroup_v1="/sys/fs/cgroup/memory/memory.limit_in_bytes") -> int:
    """Teto REAL de memória do ambiente, medido no boot (cgroup v2/v1), com
    margem de 20% para o resto do sistema. Sem cgroup legível, cai no
    fallback conservador de 128MiB — qualquer claim 24/7 exige esta medição
    registrada no boot, nunca a constante crua."""
    for path in (cgroup_v2, cgroup_v1):
        try:
            raw = open(path).read().strip()
        except OSError:
            continue
        if raw and raw != "max":
            try:
                ceiling = int(raw)
            except ValueError:
                continue
            if ceiling > 0 and ceiling < 1 << 60:  # limites "infinitos" do v1
                return int(ceiling * 0.8) // 1024
    return 128 * 1024


def public_ws_factory(ws_url: str, app_id: int):
    """Socket público NOVO por (re)conexão. Sem token: stream de ticks público.
    DNS/connect falham como transitório; 401/403/429/challenge = latch, NUNCA
    retry nem contorno."""

    async def factory() -> WsTransport:
        import websockets
        try:
            ws = await websockets.connect(f"{ws_url}?app_id={int(app_id)}")
        except OSError as exc:
            status = getattr(exc, "status_code", None)
            if status is None:
                response = getattr(exc, "response", None)
                status = getattr(response, "status_code", None)
            if status in (401, 403, 429):
                raise StreamLatched(f"provider_latch:{status}")
            raise TransientDisconnect("connect_failed") from exc
        except Exception as exc:
            # handshake recusado (InvalidStatus/InvalidStatusCode NÃO é
            # OSError): 401/403/429/challenge = latch SEM retry; demais
            # status = transitório dentro do budget de reconexão
            status = _handshake_status(exc)
            if status is None:
                raise
            if status in (401, 403, 429):
                raise StreamLatched(f"provider_latch:{status}") from exc
            raise TransientDisconnect("handshake_failed") from exc
        return WsTransport(ws)

    return factory


def _latched_refusal_state() -> dict:
    """Estado de LATCH PERMANENTE (latch_until None), registro completo."""
    return {"refusals": [], "latched": True, "latch_until": None,
            "cooldown_until": None, "market_closed_until": None,
            "last_seen": 0}


class _PersistedRefusalBudget(SessionRefusalBudget):
    """Escada de recusa de sessão DURÁVEL: sobrevive a reinício do processo
    (foi o que manteve restart_eligible=false no incidente de 17:55)."""

    def __init__(self, conn: sqlite3.Connection, latch_file=None):
        self._conn = conn
        # Sentinel em ARQUIVO SEPARADO do DB (revisao Driver, v15): default
        # <db>.session_refusal_latch ao lado do banco; ':memory:' = sem
        # arquivo (resta o fallback de row no proprio DB).
        self._latch_file = latch_file
        if self._latch_file is None:
            try:
                for _, name, dbfile in conn.execute("PRAGMA database_list"):
                    if name == "main" and dbfile:
                        self._latch_file = dbfile + ".session_refusal_latch"
            except sqlite3.Error:
                self._latch_file = None
        row = None
        db_error = False
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS stream_state"
                "(k TEXT PRIMARY KEY, v TEXT)")
            row = conn.execute(
                "SELECT v FROM stream_state WHERE k='session_refusal_budget'"
            ).fetchone()
            conn.commit()
        except sqlite3.Error:
            # Banco ILEGIVEL no boot: durabilidade nao comprovada = LATCH
            # permanente em memoria (fail-closed; nao ha onde gravar).
            db_error = True
        sentinel = self._sentinel_present()
        corrupt = False
        if db_error or sentinel:
            state = _latched_refusal_state()
        elif row is None:
            state = None  # ausencia de registro: base inicia registro COMPLETO
        else:
            try:
                parsed = json.loads(row[0])
            except ValueError:
                parsed = None
            if (type(parsed) is not dict
                    or set(parsed) != SessionRefusalBudget._STATE_KEYS):
                # JSON null, lista, objeto parcial ou com chave estranha:
                # latch permanente CONTROLADO (revisao Driver, v15).
                state = _latched_refusal_state()
                corrupt = True
            else:
                state = parsed
        super().__init__(state=state)
        # Consolida de forma duravel SÓ corrupcao real / latch PERMANENTE
        # (latch_until None). Latch TEMPORARIO valido (teto 3/24h com
        # latch_until) NAO vira sentinel permanente (revisao Driver, v15).
        permanente = (state is not None and state.get("latched") is True
                      and state.get("latch_until") is None)
        if corrupt or (permanente and not sentinel):
            self._persist_corrupt()

    def _sentinel_present(self) -> bool:
        if self._latch_file:
            try:
                # PRESENCA do arquivo trava, INDEPENDENTE do conteudo; leitura
                # binaria de 1 byte evita UnicodeDecodeError; qualquer erro
                # que nao seja FileNotFoundError (PermissionError,
                # IsADirectoryError, ...) tambem TRAVA — erro nunca prova
                # ausencia (revisao Driver, v15: fail-CLOSED).
                with open(self._latch_file, "rb") as f:
                    f.read(1)
                return True
            except FileNotFoundError:
                pass
            except OSError:
                return True
        try:
            return self._conn.execute(
                "SELECT v FROM stream_state WHERE k='session_refusal_latch'"
            ).fetchone() is not None
        except sqlite3.Error:
            return False

    def _latch_sentinel(self) -> None:
        """Sentinel DURAVEL de latch, INDEPENDENTE do save que falhou:
        arquivo separado com fsync + verificacao de leitura (primario); a
        row no DB fica como fallback. Se AMBOS falharem (read-only, disco
        cheio, lock), resta o latch permanente em memoria — limite
        documentado, o processo atual nunca retenta (revisao Driver, v15)."""
        ok = False
        if self._latch_file:
            try:
                tmp = self._latch_file + ".tmp"
                with open(tmp, "w", encoding="ascii") as f:
                    f.write("latched\n")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self._latch_file)
                with open(self._latch_file, "r", encoding="ascii") as f:
                    ok = (f.read() == "latched\n")
            except OSError:
                ok = False
        if not ok:
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO stream_state(k, v)"
                    " VALUES('session_refusal_latch', '1')")
                self._conn.commit()
            except Exception:
                pass

    def _persist_corrupt(self) -> None:
        try:
            self._save()
        except Exception:
            pass
        self._latch_sentinel()

    def _save(self) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO stream_state(k, v)"
            " VALUES('session_refusal_budget', ?)",
            (json.dumps(self.state),))
        self._conn.commit()

    def record(self, now_epoch: int) -> int:
        cooldown = super().record(now_epoch)
        try:
            self._save()
        except Exception:
            # Falha ao PERSISTIR a recusa: sem durabilidade a escada nao e
            # confiavel — LATCH (-1) permanente em memoria + sentinel
            # duravel independente para o boot seguinte (fail-closed).
            self.state.update(refusals=[], latched=True, latch_until=None,
                              cooldown_until=None, market_closed_until=None,
                              last_seen=now_epoch)
            self._latch_sentinel()
            return -1
        return cooldown

    def record_market_closed(self, now_epoch: int) -> int:
        wait_s = super().record_market_closed(now_epoch)
        if wait_s < 0:
            return wait_s
        try:
            self._save()
        except Exception:
            # Espera de mercado fechado NAO persistida: reboot tentaria
            # cedo demais — LATCH permanente + sentinel (fail-closed).
            self.state.update(refusals=[], latched=True, latch_until=None,
                              cooldown_until=None, market_closed_until=None,
                              last_seen=now_epoch)
            self._latch_sentinel()
            return -1
        return wait_s


class _PersistedBudget(ReconnectBudget):
    """Reconnect budget DURÁVEL: estado sobrevive a reinício do processo."""

    def __init__(self, conn: sqlite3.Connection, *, max_attempts: int,
                 window_s: int):
        conn.execute(
            "CREATE TABLE IF NOT EXISTS stream_state(k TEXT PRIMARY KEY, v TEXT)")
        row = conn.execute(
            "SELECT v FROM stream_state WHERE k='reconnect_budget'").fetchone()
        conn.commit()
        super().__init__(max_attempts=max_attempts, window_s=window_s,
                         state=json.loads(row[0]) if row else None)
        self._conn = conn

    def _save(self) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO stream_state(k, v) VALUES('reconnect_budget', ?)",
            (json.dumps(self.state),))
        self._conn.commit()

    def allow(self, now_epoch: int) -> bool:
        allowed = super().allow(now_epoch)
        self._save()
        return allowed

    def stable(self, now_epoch: int) -> None:
        super().stable(now_epoch)
        self._save()


class PublicStreamStack:
    """Supervisor + writer + agregadores prontos para run(). Falha do writer
    é compartilhada fail-closed: o supervisor para, os dados são retidos e
    readiness NÃO fica live com writer morto."""

    def __init__(self, conn: sqlite3.Connection, symbols: list[str], *,
                 transport_factory, clock=time.time, monotonic=time.monotonic,
                 sleep=asyncio.sleep, rss_kb=None, rss_limit_kb=None,
                 heartbeat_s: float = 30.0, stale_after_s: float = 120.0,
                 max_reconnects: int = 3, reconnect_window_s: int = 600,
                 budget_state: dict | None = None, market_closed=None):
        self.conn = conn
        self.symbols = list(symbols)
        self.conn.executescript(_LOCAL_CANDLES_DDL)
        self.conn.commit()
        self.gaps = GapLedger(conn)
        self.writer = TickWriter(conn, clock=clock, sleep=sleep,
                                 on_flush=self._on_durable)
        try:
            self.gaps.open_on_boot(self.symbols, int(clock() * 1000))
        except sqlite3.Error:
            self.gaps.mark_unknown("process_restart")
        self.aggregators = {s: CandleAggregator60(s) for s in self.symbols}
        self.validator = TickValidator(frozenset(self.symbols))
        if budget_state is not None:
            budget = ReconnectBudget(max_attempts=max_reconnects,
                                     window_s=reconnect_window_s,
                                     state=budget_state)
            refusal_budget = SessionRefusalBudget()
        else:
            budget = _PersistedBudget(conn, max_attempts=max_reconnects,
                                      window_s=reconnect_window_s)
            refusal_budget = _PersistedRefusalBudget(conn)
        self.supervisor = StreamSupervisor(
            transport_factory, registry=Registry(), clock=clock,
            monotonic=monotonic, sleep=sleep, budget=budget,
            refusal_budget=refusal_budget,
            heartbeat_s=heartbeat_s, stale_after_s=stale_after_s,
            rss_kb=rss_kb, rss_limit_kb=rss_limit_kb,
            on_disconnect=self._on_disconnect, market_closed=market_closed)
        self._clock = clock
        self._writer_task: asyncio.Task | None = None
        self._writer_failed: Exception | None = None
        self.iteration_hook = None   # opcional: progresso do laco (usado pelo runner read-only)

    def _on_durable(self, batch) -> None:
        """Pós-commit do writer: watermark durável e fechamento de gaps."""
        try:
            self.gaps.record_durable(batch, int(self._clock() * 1000))
        except Exception:
            self.gaps.mark_unknown("transient_other")  # observável, sticky

    def _on_disconnect(self, reason: str) -> None:
        """Queda transitória: lacuna desconhecida a partir do WATERMARK
        durável. Falha ao persistir = coverage unknown sticky (observável)."""
        try:
            self.gaps.open_from_watermark(self.symbols, reason,
                                          int(self._clock() * 1000))
        except Exception:
            self.gaps.mark_unknown(reason)

    @property
    def coverage_unknown(self):
        return self.gaps.unknown

    def on_tick(self, clean: dict) -> None:
        self.writer.add(clean["symbol"], clean["epoch"], clean["quote"],
                        clean.get("pip_size"))
        agg = self.aggregators.get(clean["symbol"])
        if agg is None:
            return
        for candle in agg.add_tick(clean["epoch"], clean["quote"]):
            # NUNCA a tabela oficial candles (OHLC da corretora): fonte
            # separada e explícita; consumidor escolhe conscientemente.
            self.conn.execute(
                "INSERT OR REPLACE INTO candles_local_ticks"
                " (symbol, granularity_s, epoch, open, high, low, close, ticks, source)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (candle["symbol"], candle["granularity_s"], candle["epoch"],
                 candle["open"], candle["high"], candle["low"], candle["close"],
                 candle["ticks"], "local_tick_aggregate"))
        self.conn.commit()

    def _on_tick_guarded(self, clean: dict) -> None:
        """Falha de escrita NÃO mata o leitor no meio do frame: marca a falha
        (fail-closed via combined_stop) e para de aceitar dado novo."""
        if self._writer_failed is not None:
            return
        try:
            self.on_tick(clean)
        except Exception as exc:
            self._writer_failed = exc

    async def run(self, should_stop) -> str:
        writer_task = asyncio.create_task(self.writer.run(should_stop))
        self._writer_task = writer_task

        def combined_stop() -> bool:
            return (should_stop() or writer_task.done()
                    or self._writer_failed is not None)

        try:
            reason = await self.supervisor.run(
                self.symbols, validator=self.validator,
                on_tick=self._on_tick_guarded, should_stop=combined_stop,
                on_iteration=self.iteration_hook)
        finally:
            writer_task.cancel()
            await asyncio.gather(writer_task, return_exceptions=True)
        if not should_stop():
            exc = self._writer_failed
            if exc is None and not writer_task.cancelled():
                exc = writer_task.exception()
            if exc is not None:
                try:
                    self.gaps.open_from_watermark(
                        self.symbols, "writer_failed", int(self._clock() * 1000))
                except Exception:
                    self.gaps.mark_unknown("writer_failed")
                # writer morreu: dados retidos (buffer preservado + flush final
                # do writer), falha compartilhada fail-closed com latch claro
                raise StreamLatched("writer_failed") from exc
        return reason

    @property
    def readiness(self) -> str:
        if self._writer_failed is not None:
            return "offline"
        task = self._writer_task
        if task is not None and task.done():
            return "offline"  # nunca live com writer parado
        return self.supervisor.readiness
