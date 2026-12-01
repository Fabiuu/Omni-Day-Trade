"""Allowlist SQL por fase via sqlite3 authorizer (ensaio caçador fase 0).

Contrato (plano v3 + precisões Dev A 13:18): fases SETUP (DDL/schema),
FIXTURE (só INSERT em candles) e EXECUÇÃO (só SELECT/READ em candles e
journal, INSERT em journal, TRANSACTION, SAVEPOINT e funções listadas) com
actions/tabela/coluna/função enumerados; todo o resto é NEGADO e registrado
em `denied` (DDL/ATTACH/PRAGMA/UPDATE/DELETE/outras tabelas). O authorizer
NUNCA é desligado dentro de uma fase; a troca de fase instala a allowlist
da nova fase e a anterior não volta. SETUP e FIXTURE encerram antes da fase
auditada (EXECUÇÃO).
"""
from __future__ import annotations

import re
import sqlite3

_CANDLES_COLS = frozenset({"symbol", "granularity_s", "epoch", "open", "high", "low", "close"})
_JOURNAL_COLS = frozenset({"ts", "kind", "payload"})
_FUNCTIONS = frozenset({"max", "min", "count", "json_valid", "json_extract", "abs", "hex",
                        "length", "coalesce", "ifnull", "substr", "typeof"})
_PRAGMAS_SETUP = frozenset({"foreign_keys", "journal_mode", "synchronous", "user_version"})
_PHASES = ("setup", "fixture", "execution")


class SqlAllowlist:
    """Authorizer enumerado por fase. `denied`: [(action, arg1, arg2), ...]."""

    def __init__(self, phase: str):
        if phase not in _PHASES:
            raise ValueError("fase desconhecida: %r" % (phase,))
        self.phase = phase
        self.denied: list = []

    def install(self, conn: sqlite3.Connection) -> None:
        """Instala o authorizer da fase. Nunca desliga (não há set_authorizer(None))."""
        conn.set_authorizer(self._authorize)

    def _deny(self, action, arg1, arg2):
        self.denied.append((action, arg1, arg2))
        return sqlite3.SQLITE_DENY

    def _authorize(self, action, arg1, arg2, _dbname, _source):
        A = sqlite3
        if action == A.SQLITE_SELECT:
            return A.SQLITE_OK
        if action == A.SQLITE_TRANSACTION:
            return A.SQLITE_OK if arg1 in ("BEGIN", "COMMIT", "ROLLBACK") else self._deny(action, arg1, arg2)
        if action == A.SQLITE_SAVEPOINT:
            return A.SQLITE_OK if arg1 in ("BEGIN", "RELEASE", "ROLLBACK") else self._deny(action, arg1, arg2)
        if action == A.SQLITE_FUNCTION:
            return A.SQLITE_OK if (arg2 or "").lower() in _FUNCTIONS else self._deny(action, arg1, arg2)
        if action == A.SQLITE_READ:
            if arg1 == "sqlite_master" and self.phase == "setup":
                return A.SQLITE_OK  # DDL precisa consultar o catálogo
            if arg2 in ("", None):  # COUNT(*) / SELECT *: expansão sem coluna
                if arg1 in ("candles", "journal"):
                    return A.SQLITE_OK
                return self._deny(action, arg1, arg2)
            if arg1 == "candles" and arg2 in _CANDLES_COLS:
                return A.SQLITE_OK
            if arg1 == "journal" and arg2 in _JOURNAL_COLS:
                return A.SQLITE_OK
            return self._deny(action, arg1, arg2)
        if self.phase == "setup":
            if action in (A.SQLITE_CREATE_TABLE, A.SQLITE_CREATE_INDEX):
                return A.SQLITE_OK
            if action in (A.SQLITE_INSERT, A.SQLITE_UPDATE) and arg1 == "sqlite_master":
                return A.SQLITE_OK  # DDL escreve o catálogo
            if action == A.SQLITE_PRAGMA:
                return A.SQLITE_OK if (arg1 or "").lower() in _PRAGMAS_SETUP else self._deny(action, arg1, arg2)
            return self._deny(action, arg1, arg2)
        if self.phase == "fixture":
            if action == A.SQLITE_INSERT:
                return A.SQLITE_OK if arg1 == "candles" else self._deny(action, arg1, arg2)
            return self._deny(action, arg1, arg2)
        # execution
        if action == A.SQLITE_INSERT:
            return A.SQLITE_OK if arg1 == "journal" else self._deny(action, arg1, arg2)
        return self._deny(action, arg1, arg2)


class JournalKindGuard:
    """API FECHADA sobre a conn auditada. Somente:
    (a) os DOIS statements INSERT journal fixos, com kind enumerado em
        nível de record (parâmetro ou literal casado por igualdade exata
        do statement normalizado — NUNCA regex sobre SQL arbitrário);
    (b) verbos read-only/tx: SELECT, SAVEPOINT, RELEASE, BEGIN, COMMIT,
        ROLLBACK (statement único, sem ';' interno).
    INSERT OR REPLACE, comentários, quotes escondidos, shapes fora do
    enumerado e métodos mutantes (executescript, executemany, __getattr__
    de passthrough) NÃO EXISTEM nesta API. NÃO é guard universal de SQL:
    só as formas enumeradas passam; todo o resto é negado e registrado."""

    _INSERT_PARAM = "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)"
    _INSERT_LITERAL = ("INSERT INTO journal (ts, kind, payload) "
                       "VALUES (?, 'hunter_observation', ?)")
    _VERBS = frozenset({"SELECT", "SAVEPOINT", "RELEASE", "BEGIN",
                        "COMMIT", "ROLLBACK"})

    def __init__(self, conn: sqlite3.Connection, allowed_kinds):
        self._conn = conn
        self._allowed = frozenset(allowed_kinds)
        self.denied: list = []

    @staticmethod
    def _normalize(sql) -> str:
        return " ".join(sql.split()).rstrip(";").strip()

    def _deny(self, kind):
        self.denied.append((kind,))
        raise ValueError("statement fora da API fechada do guard (kind=%r)"
                         % (kind,))

    def execute(self, sql, params=()):
        params = tuple(params or ())
        norm = self._normalize(sql if isinstance(sql, str) else "")
        if norm == self._INSERT_PARAM:
            if len(params) != 3:
                self._deny(None)
            if params[1] not in self._allowed:
                self._deny(params[1])
            return self._conn.execute(self._INSERT_PARAM, params)
        if norm == self._INSERT_LITERAL:
            if len(params) != 2:
                self._deny(None)
            if "hunter_observation" not in self._allowed:
                self._deny("hunter_observation")
            return self._conn.execute(self._INSERT_LITERAL, params)
        verb = norm.split(" ", 1)[0].upper() if norm else ""
        if verb in self._VERBS and ";" not in norm:
            return self._conn.execute(sql, params)
        self._deny(None)
