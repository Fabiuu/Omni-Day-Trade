"""Durable offline attempt budget. No requests, reset, refund or pruning API."""
from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


class ProviderBudgetError(RuntimeError):
    """Fail closed: callers must not attempt a provider request."""


@dataclass(frozen=True)
class ReservationResult:
    allowed: bool
    remaining: int
    reservation_id: str
    timestamp: int
    reason: str


def _epoch(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProviderBudgetError("clock must return finite epoch, not bool")
    try:
        if not math.isfinite(value) or value < 0 or value > 2**53:
            raise ProviderBudgetError("invalid clock epoch")
    except (OverflowError, ValueError) as exc:
        raise ProviderBudgetError("invalid clock epoch") from exc
    return int(value)


class ProviderBudget:
    """SQLite file shared by this app's callers for Myfxbook, never account-global.

    Each reserve is one attempt, made before any request. Reusing an ID is denied,
    not permission to make the same request twice. Ledger entries never refunded.
    A trusted clock is injected for tests, not chosen per reservation.
    """
    def __init__(self, database: str | Path, *, provider: str = "myfxbook",
                 ceiling: int = 100, window_s: int = 86400,
                 clock: Callable[[], float] = time.time, timeout_s: float = 1.0):
        if provider != "myfxbook":
            raise ProviderBudgetError("unsupported provider")
        if isinstance(ceiling, bool) or not isinstance(ceiling, int) or not 1 <= ceiling <= 100:
            raise ProviderBudgetError("ceiling must be 1..100")
        if isinstance(window_s, bool) or not isinstance(window_s, int) or not 86400 <= window_s <= 2**31:
            raise ProviderBudgetError("window must be >= 86400 and <= 2**31")
        if not callable(clock):
            raise ProviderBudgetError("clock must be callable")
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int,float)) or not math.isfinite(timeout_s) or not 0 <= timeout_s <= 30:
            raise ProviderBudgetError("timeout must be 0..30")
        if str(database) == ":memory:" or not str(database) or str(database).startswith("file:"):
            raise ProviderBudgetError("persistent filesystem database required")
        self.database = str(Path(database).resolve())
        self.provider, self.ceiling, self.window_s = provider, ceiling, window_s
        self.clock, self.timeout_s = clock, timeout_s
        self._initialize()

    def _connect(self):
        return sqlite3.connect(self.database, timeout=self.timeout_s, isolation_level=None)

    def _initialize(self):
        conn = None
        try:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS provider_budget_state (
                provider TEXT PRIMARY KEY, ceiling INTEGER NOT NULL,
                window_s INTEGER NOT NULL, high_water INTEGER NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS provider_budget_attempts (
                provider TEXT NOT NULL, reservation_id TEXT NOT NULL,
                attempted_at INTEGER NOT NULL,
                PRIMARY KEY(provider,reservation_id))""")
            conn.execute("CREATE INDEX IF NOT EXISTS provider_budget_attempt_time ON provider_budget_attempts(provider,attempted_at)")
            conn.execute("INSERT OR IGNORE INTO provider_budget_state VALUES(?,?,?,?)",
                         (self.provider,self.ceiling,self.window_s,0))
            self._state(conn)
            conn.commit()
        except sqlite3.Error as exc:
            raise ProviderBudgetError("budget database unavailable") from exc
        finally:
            if conn is not None:
                conn.close()  # rollback open transaction on all failures

    def _state(self, conn):
        row=conn.execute("SELECT ceiling,window_s,high_water FROM provider_budget_state WHERE provider=?",(self.provider,)).fetchone()
        if row is None or row[:2] != (self.ceiling,self.window_s):
            raise ProviderBudgetError("stored budget configuration mismatch")
        return row[2]

    def reserve(self, reservation_id: str) -> ReservationResult:
        if not isinstance(reservation_id,str) or not reservation_id.strip() or len(reservation_id)>128:
            raise ProviderBudgetError("reservation_id must be 1..128 characters")
        now=_epoch(self.clock())
        conn=None
        try:
            conn=self._connect()
            conn.execute("BEGIN IMMEDIATE")
            high_water=self._state(conn)
            if now < high_water:
                raise ProviderBudgetError("clock moved backward")
            used=conn.execute("SELECT COUNT(*) FROM provider_budget_attempts WHERE provider=? AND attempted_at>?",(self.provider,now-self.window_s)).fetchone()[0]
            duplicate=conn.execute("SELECT 1 FROM provider_budget_attempts WHERE provider=? AND reservation_id=?",(self.provider,reservation_id)).fetchone() is not None
            reason="duplicate" if duplicate else "exhausted" if used>=self.ceiling else "reserved"
            if reason=="reserved":
                conn.execute("INSERT INTO provider_budget_attempts VALUES(?,?,?)",(self.provider,reservation_id,now))
                used+=1
            conn.execute("UPDATE provider_budget_state SET high_water=? WHERE provider=?",(now,self.provider))
            conn.commit()
            return ReservationResult(reason=="reserved",max(0,self.ceiling-used),reservation_id,now,reason)
        except sqlite3.Error as exc:
            raise ProviderBudgetError("budget reservation failed closed") from exc
        finally:
            if conn is not None:
                conn.close()
