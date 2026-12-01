"""Ledger durável de lacunas do stream público (spec §6).

Regras (v2, após veredito do dev A):
- Quem manda é o WATERMARK DURÁVEL: último epoch confirmado APÓS commit do
  writer (stream_base.watermark_epoch). Lacuna abre a partir dele, não do
  último tick visto em buffer.
- Lacuna só fecha no primeiro tick DURÁVEL recebido DEPOIS da quebra
  (received_ms > opened_ms e epoch > início). Tick antigo em buffer que
  grava depois não fecha nada.
- "Nenhum gap conhecido" NÃO é cobertura: coverage exige base (primeiro tick
  durável do stream), janela dentro de [base, watermark], sem gap sobreposto
  e sem estado unknown. Falha ao persistir gap = unknown STICKY (só limpa por
  clear_unknown explícito).
- Marcação diagnóstica; NÃO libera ordem. Nunca preenche preço."""
from __future__ import annotations

import sqlite3

REASONS = frozenset({
    "first_data_timeout", "stale_data", "pong_timeout", "transport_closed",
    "process_restart", "writer_failed", "transient_other", "connect_failed",
    "send_failed", "socket_closed", "handshake_failed"})
MAX_LISTED_GAPS = 50

_DDL = """
CREATE TABLE IF NOT EXISTS stream_gaps(
  gap_id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  start_epoch INTEGER,
  end_epoch INTEGER,
  reason TEXT NOT NULL,
  opened_ms INTEGER NOT NULL,
  closed_ms INTEGER);
CREATE INDEX IF NOT EXISTS stream_gaps_open ON stream_gaps(symbol, end_epoch);
CREATE TABLE IF NOT EXISTS stream_base(
  symbol TEXT PRIMARY KEY,
  first_epoch INTEGER NOT NULL,
  watermark_epoch INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS stream_coverage_state(
  k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


def safe_reason(reason) -> str:
    return reason if reason in REASONS else "transient_other"


class GapLedger:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_DDL)
        conn.commit()
        self._unknown: str | None = None   # sticky em memória (persistência pode falhar)
        row = conn.execute(
            "SELECT v FROM stream_coverage_state WHERE k='unknown'").fetchone()
        if row:
            self._unknown = row[0]

    # --- estado unknown sticky ---
    def mark_unknown(self, reason: str) -> None:
        self._unknown = safe_reason(reason) if reason else "transient_other"
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT OR REPLACE INTO stream_coverage_state VALUES('unknown',?)",
                    (self._unknown,))
        except sqlite3.Error:
            pass  # a flag em memória já vale; persistência é melhor-esforço

    def clear_unknown(self) -> None:
        """Explícito (revisão humana/reconciliação): nunca automático."""
        with self.conn:   # erro aqui mantém a flag (memória só limpa após commit)
            self.conn.execute(
                "DELETE FROM stream_coverage_state WHERE k='unknown'")
        self._unknown = None

    @property
    def unknown(self) -> str | None:
        return self._unknown

    # --- watermark durável ---
    def watermark(self, symbol: str):
        row = self.conn.execute(
            "SELECT watermark_epoch FROM stream_base WHERE symbol=?",
            (symbol,)).fetchone()
        return None if row is None else row[0]

    def open_gap(self, symbol: str, start_epoch, reason: str,
                 now_ms: int) -> bool:
        """Idempotente: gap aberto do símbolo mantém o MAIS ANTIGO."""
        if self.conn.execute(
                "SELECT 1 FROM stream_gaps WHERE symbol=? AND closed_ms IS NULL",
                (symbol,)).fetchone():
            return False
        with self.conn:
            self.conn.execute(
                "INSERT INTO stream_gaps(symbol, start_epoch, reason, opened_ms)"
                " VALUES(?,?,?,?)",
                (symbol, None if start_epoch is None else int(start_epoch),
                 safe_reason(reason), int(now_ms)))
        return True

    def open_from_watermark(self, symbols, reason: str, now_ms: int) -> int:
        """Abre lacuna de cada símbolo a partir do WATERMARK durável (sem
        watermark: início desconhecido = NULL, conservador)."""
        n = 0
        for s in symbols:
            if self.open_gap(s, self.watermark(s), reason, now_ms):
                n += 1
        return n

    def open_on_boot(self, symbols, now_ms: int) -> int:
        """Restart: a lacuna começa no último tick DURÁVEL conhecido (stream
        ou tabela ticks). Gap aberto de crash anterior é preservado. Símbolo
        sem nenhum tick não tem o que perder (e coverage exige base)."""
        n = 0
        for s in symbols:
            last = self.watermark(s)
            if last is None:
                try:
                    last = self.conn.execute(
                        "SELECT MAX(epoch) FROM ticks WHERE symbol=?",
                        (s,)).fetchone()[0]
                except sqlite3.OperationalError:
                    last = None
            if last is not None and self.open_gap(s, last, "process_restart",
                                                  now_ms):
                n += 1
        return n

    def record_durable(self, batch, now_ms: int) -> int:
        """Chamado SÓ depois do commit do writer. batch = linhas (symbol,
        epoch, quote, pip_size, received_ms). Atualiza base/watermark e fecha
        gaps com o primeiro tick durável recebido depois da quebra. Devolve
        quantos gaps fechou."""
        by_sym: dict[str, list] = {}
        for sym, epoch, _q, _p, rcv in batch:
            by_sym.setdefault(sym, []).append((int(epoch), int(rcv)))
        closed = 0
        with self.conn:
            for sym, rows in by_sym.items():
                lo = min(e for e, _ in rows)
                hi = max(e for e, _ in rows)
                self.conn.execute(
                    "INSERT INTO stream_base(symbol, first_epoch, watermark_epoch)"
                    " VALUES(?,?,?) ON CONFLICT(symbol) DO UPDATE SET"
                    " watermark_epoch=MAX(watermark_epoch, excluded.watermark_epoch)",
                    (sym, lo, hi))
                for gap_id, start, opened in self.conn.execute(
                        "SELECT gap_id, start_epoch, opened_ms FROM stream_gaps"
                        " WHERE symbol=? AND closed_ms IS NULL", (sym,)).fetchall():
                    post = [e for e, rcv in rows if rcv > opened
                            and (start is None or e > start)]
                    if post:
                        self.conn.execute(
                            "UPDATE stream_gaps SET end_epoch=?, closed_ms=?"
                            " WHERE gap_id=?", (min(post), int(now_ms), gap_id))
                        closed += 1
        return closed

    def coverage(self, symbol: str, start_epoch: int, end_epoch: int) -> dict:
        """covered=True só com TODAS: sem unknown, base conhecida, janela dentro
        de [first_epoch, watermark durável] e nenhum gap sobreposto. Qualquer
        outra coisa = False com status explícito. Lista de gaps limitada."""
        if not (type(start_epoch) is int and type(end_epoch) is int
                and start_epoch < end_epoch):
            raise ValueError("janela inválida")

        def no(status, **kw):
            return {"covered": False, "status": status, "gaps": [], **kw}
        if self._unknown is not None:
            return no("unknown", reason=self._unknown)
        base = self.conn.execute(
            "SELECT first_epoch, watermark_epoch FROM stream_base WHERE symbol=?",
            (symbol,)).fetchone()
        if base is None:
            return no("no_base")
        if start_epoch < base[0]:
            return no("before_base", first_epoch=base[0])
        if end_epoch > base[1]:
            return no("beyond_watermark", watermark_epoch=base[1])
        rows = self.conn.execute(
            "SELECT gap_id, start_epoch, end_epoch, reason FROM stream_gaps"
            " WHERE symbol=? AND (start_epoch IS NULL OR start_epoch<?)"
            " AND (end_epoch IS NULL OR end_epoch>?) ORDER BY gap_id LIMIT ?",
            (symbol, end_epoch, start_epoch, MAX_LISTED_GAPS + 1)).fetchall()
        if rows:
            return {"covered": False, "status": "gap",
                    "gaps": [{"gap_id": r[0], "start_epoch": r[1],
                              "end_epoch": r[2], "reason": r[3],
                              "open": r[2] is None}
                             for r in rows[:MAX_LISTED_GAPS]],
                    "gaps_truncated": len(rows) > MAX_LISTED_GAPS}
        return {"covered": True, "status": "covered", "gaps": []}
