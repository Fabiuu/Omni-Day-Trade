"""Dados do stream: writer SQLite em lote (contagem OU prazo), agregador
tick->60s local, catálogo read-only com cache/pacing e backfill paginado com
dedup/overlap. Puro: sleep/relógio/funções de fetch injetados.

- Overflow nunca descarta silenciosamente dado de settlement ou candle:
  fila cheia é erro explícito (QueueFull propagado), o supervisor marca gap.
- Vela local é `local_tick_aggregate`, NUNCA broker OHLC nem settlement.
- Backfill não preenche buraco com preço inventado: intervalo sem dado
  continua gap/unavailable.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3

# ---- writer --------------------------------------------------------------


class TickWriter:
    """Grava ticks em lote por contagem OU prazo; flush no shutdown. Sem o
    padrão antigo que só gravava ao chegar N ticks e deixava restos pendentes."""

    def __init__(self, conn: sqlite3.Connection, *, max_batch: int = 20,
                 max_delay_s: float = 1.0, clock, sleep=asyncio.sleep,
                 on_flush=None):
        if type(max_batch) is not int or max_batch < 1:
            raise ValueError("max_batch inválido")
        self.conn = conn
        self.max_batch, self.max_delay_s = max_batch, float(max_delay_s)
        self._clock, self._sleep = clock, sleep
        self._on_flush = on_flush  # chamado SÓ após commit; falha nunca perde o lote
        self._buf: list[tuple] = []
        self.flushed_batches = 0

    MAX_BACKLOG = 10_000

    def _flush(self) -> int:
        if not self._buf:
            return 0
        batch = list(self._buf)
        # Schema real: received_ms NOT NULL. OR REPLACE só resolve conflito de
        # PK (symbol, epoch); violação NOT NULL/tipo LEVANTA — nunca engolida.
        # O buffer SÓ é liberado depois do commit: falha preserva o lote.
        with self.conn:  # commit ao sair; ROLLBACK em exceção (nada parcial)
            self.conn.executemany(
                "INSERT OR REPLACE INTO ticks (symbol, epoch, quote, pip_size, received_ms)"
                " VALUES (?,?,?,?,?)",
                batch)
        del self._buf[:len(batch)]
        self.flushed_batches += 1
        if self._on_flush is not None:
            try:
                self._on_flush(batch)
            except Exception:
                pass  # o consumidor (gap ledger) marca unknown por conta própria
        return len(batch)

    def add(self, symbol: str, epoch: int, quote: float, pip_size=None) -> None:
        """Sem flush síncrono por tick; o run() garante o prazo.
        received_ms é o recebimento real do tick (relógio injetado)."""
        if len(self._buf) >= self.MAX_BACKLOG:
            raise RuntimeError("writer_backlog")
        self._buf.append((symbol, int(epoch), float(quote), pip_size,
                          int(self._clock() * 1000)))
        if len(self._buf) >= self.max_batch:
            self._flush()

    async def run(self, should_stop) -> None:
        """Flush por prazo até should_stop(); ao sair, flush final limitado."""
        try:
            while not should_stop():
                await self._sleep(self.max_delay_s)
                self._flush()
        except asyncio.CancelledError:
            pass
        finally:
            self._flush()  # shutdown: nada pendente


# ---- velas locais --------------------------------------------------------


class CandleAggregator60:
    """Ticks -> velas 60s UTC, marcadas local_tick_aggregate. A primeira vela
    parcial é excluída; a última fica aberta (open_bucket). Tick atrasado ou
    fora de ordem NÃO reescreve vela já fechada: é contado como late."""

    def __init__(self, symbol: str):
        self.symbol = symbol
        self._bucket: int | None = None
        self._cur: dict | None = None
        self._started_partial = True  # até o primeiro boundary completo
        self.late_ticks = 0

    def add_tick(self, epoch: int, quote: float) -> list[dict]:
        bucket = epoch - (epoch % 60)
        if self._bucket is not None and bucket < self._bucket:
            self.late_ticks += 1
            return []  # nunca reescreve vela fechada/consumida
        closed: list[dict] = []
        if self._bucket is None:
            self._bucket = bucket
            self._cur = None
        if bucket > self._bucket:
            # fecha todas as velas intermediárias (gap vira vela ausente, não inventada)
            if self._cur is not None and not self._started_partial:
                closed.append(self._seal(self._bucket, self._cur))
            self._started_partial = False
            self._bucket = bucket
            self._cur = None
        if self._cur is None:
            self._cur = {"open": quote, "high": quote, "low": quote, "close": quote,
                         "ticks": 0}
        c = self._cur
        c["high"] = max(c["high"], quote)
        c["low"] = min(c["low"], quote)
        c["close"] = quote
        c["ticks"] += 1
        return closed

    def _seal(self, bucket: int, c: dict) -> dict:
        return {"symbol": self.symbol, "granularity_s": 60, "epoch": bucket,
                "open": c["open"], "high": c["high"], "low": c["low"],
                "close": c["close"], "ticks": c["ticks"],
                "source": "local_tick_aggregate"}

    def open_bucket(self) -> dict | None:
        if self._bucket is None or self._cur is None:
            return None
        return {**self._seal(self._bucket, self._cur), "closed": False}


# ---- catálogo ------------------------------------------------------------


class AssetCatalog:
    """active_symbols read-only com cache TTL e pacing pelo RateBudget.
    Lista humana de ativos NÃO é ID de símbolo: só o catálogo atual
    valida símbolo exato, mercado e disponibilidade."""

    CACHE_TTL_S = 3600

    def __init__(self, fetch, *, budget, clock, cache_ttl_s: int = CACHE_TTL_S):
        """fetch() -> lista de dicts active_symbols (injetada)."""
        self._fetch, self._budget, self._clock = fetch, budget, clock
        self.cache_ttl_s = cache_ttl_s
        self._cache: dict | None = None
        self._cache_at: int | None = None

    def symbols(self) -> dict:
        now = int(self._clock())
        if (self._cache is not None and self._cache_at is not None
                and now - self._cache_at < self.cache_ttl_s):
            return self._cache
        if not self._budget.acquire(now):
            raise RuntimeError("rate_budget_exhausted")
        raw = self._fetch()
        if not isinstance(raw, list):
            raise RuntimeError("catalog_invalid")
        out = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            sym = item.get("symbol")
            if not isinstance(sym, str) or not sym or len(sym) > 64:
                continue
            out[sym] = {"market": item.get("market"),
                        "submarket": item.get("submarket"),
                        "open": item.get("exchange_is_open")}
        self._cache, self._cache_at = out, now
        return out

    def select(self, allowlist, *, max_assets: int) -> dict:
        """Interseção allowlist aprovada pelo host com o catálogo atual,
        limitada a max_assets (limite técnico inicial, expansão por medição)."""
        if type(max_assets) is not int or max_assets < 1:
            raise ValueError("max_assets inválido")
        catalog = self.symbols()
        picked, unsupported = {}, []
        for sym in allowlist:
            if sym in catalog:
                if len(picked) < max_assets:
                    picked[sym] = catalog[sym]
            else:
                unsupported.append(sym)  # ex.: ativo ausente do catalogo -> unsupported
        return {"selected": picked, "unsupported": unsupported}


# ---- backfill ------------------------------------------------------------


class GapBackfiller:
    """Backfill paginado com overlap controlado e dedup. Checkpoint durável
    por símbolo/fonte; intervalo sem dado suficiente continua gap."""

    PAGE_LIMIT = 5000

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS stream_checkpoints ("
            " source TEXT NOT NULL, symbol TEXT NOT NULL, granularity_s INT NOT NULL,"
            " last_epoch INT NOT NULL, digest TEXT NOT NULL,"
            " PRIMARY KEY (source, symbol, granularity_s))")
        self.conn.commit()

    def checkpoint(self, source: str, symbol: str, granularity_s: int) -> dict | None:
        row = self.conn.execute(
            "SELECT last_epoch, digest FROM stream_checkpoints"
            " WHERE source=? AND symbol=? AND granularity_s=?",
            (source, symbol, granularity_s)).fetchone()
        return {"last_epoch": row[0], "digest": row[1]} if row else None

    def save_checkpoint(self, source: str, symbol: str, granularity_s: int,
                        last_epoch: int, digest: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO stream_checkpoints VALUES (?,?,?,?,?)",
            (source, symbol, granularity_s, last_epoch, digest))
        self.conn.commit()

    def backfill(self, source: str, symbol: str, granularity_s: int,
                 start_epoch: int, end_epoch: int, *, fetch_page,
                 overlap_bars: int = 2) -> dict:
        """fetch_page(symbol, granularity_s, start, end) -> lista de candles
        (injetada, já paginada pela API). Dedup por epoch; overlap limitado;
        cobertura real é reportada — buraco NÃO é preenchido."""
        if not (type(start_epoch) is int and type(end_epoch) is int
                and 0 <= start_epoch < end_epoch):
            raise ValueError("janela de backfill inválida")
        if type(overlap_bars) is not int or not 0 <= overlap_bars <= 10:
            raise ValueError("overlap inválido")
        seen: dict[int, tuple] = {}
        cursor = start_epoch
        while cursor < end_epoch:
            page = fetch_page(symbol, granularity_s, cursor, end_epoch)
            if not isinstance(page, list) or len(page) > self.PAGE_LIMIT:
                raise ValueError("página de backfill inválida")
            if not page:
                break
            newest = None
            for candle in page:
                epoch = candle.get("epoch") if isinstance(candle, dict) else None
                if type(epoch) is not int or epoch % granularity_s != 0:
                    continue
                if epoch < start_epoch or epoch >= end_epoch:
                    continue
                if epoch not in seen:  # dedup: overlap nunca duplica
                    seen[epoch] = (candle["open"], candle["high"],
                                   candle["low"], candle["close"])
                newest = epoch if newest is None else max(newest, epoch)
            if newest is None or newest < cursor:
                break  # sem progresso: intervalo restante continua gap
            cursor = newest + granularity_s
        epochs = sorted(seen)
        digest = hashlib.sha256(
            json.dumps([[e, *seen[e]] for e in epochs],
                       separators=(",", ":")).encode()).hexdigest()
        if epochs:
            self.save_checkpoint(source, symbol, granularity_s, epochs[-1], digest)
        expected = (end_epoch - start_epoch) // granularity_s
        gaps = [{"start": a, "end": b}
                for a, b in zip(epochs, epochs[1:])
                if b - a > granularity_s]
        covered = len(epochs)
        return {"symbol": symbol, "granularity_s": granularity_s,
                "candles": covered, "gaps": gaps,
                "partial": covered < expected or bool(gaps),
                "first_epoch": epochs[0] if epochs else None,
                "last_epoch": epochs[-1] if epochs else None,
                "digest_sha256": digest}
