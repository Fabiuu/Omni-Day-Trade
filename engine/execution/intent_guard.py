"""PROTOTIPO OFFLINE do guard do DB da intent (lote 2). Registro tecnico; aprovacao vive nas mensagens do revisor.

Prepara (NAO integra): nada aqui e chamado por owner, BuyPort, reserva, rearm ou composer. Gate False. Nao e prova de
producao, de identidade autentica nem de responsividade: faz stat e SQLite SINCRONOS (so preparacao cooperativa;
NUNCA chamar dentro de owner.exclusion/authorize_write nem com um await no meio de uma transacao).

O que faz:
- O guard CRIA e controla o handle SQLite (privado, mode=rw: nunca cria arquivo, check_same_thread padrao, uma thread,
  busy_timeout 0 explicito, sem fallback para outra conexao) e executa ele mesmo o BEGIN IMMEDIATE.
- Dentro da MESMA transacao le (somente leitura): latch estrito (buy_latch.read_latch), DDL do intent
  (require_intent_schema, leitura de sqlite_master; NUNCA o probe mutante) e o cut estrito. Nao escreve nada.
- Vinculo handle->arquivo: stat (st_dev, st_ino) antes e depois da abertura+primeira leitura (iguais e ino != 0) e a cada
  transacao. Detecta troca de arquivo (rename) DEPOIS da abertura. NAO detecta: troca dentro da janela de abertura,
  reuso de inode (ABA) nem latch/cut reescritos de forma consistente. Nao e autenticidade.
- A transacao do prototipo SEMPRE termina em ROLLBACK (so leitura). Nao ha commit nem SQL arbitrario expostos.
"""
from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from engine.execution.buy_latch import LatchUnreadable, read_latch
from engine.ops.linkguard import is_link
from engine.execution.executor import INTENT_SCHEMA_VERSION, require_intent_schema
from engine.ops.cut_epoch import KEY as CUT_KEY

_CANON = re.compile(r"[1-9][0-9]{0,17}")


class GuardRefused(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def read_cut_strict(conn) -> int:
    """Leitura ESTRITA da MESMA chave engine_state.cut_epoch_signal_id (sem fallback): exatamente 1 linha, texto decimal
    canonico ASCII >= 1. 0, ausente, malformado ou ilegivel = recusa (0 = sem sessao valida)."""
    try:
        rows = conn.execute("SELECT value FROM engine_state WHERE key=?", (CUT_KEY,)).fetchall()
    except sqlite3.Error as exc:
        raise GuardRefused(f"cut_unreadable:{type(exc).__name__}") from None
    if len(rows) != 1:
        raise GuardRefused("cut_row_missing")
    v = rows[0][0]
    if type(v) is not str or _CANON.fullmatch(v) is None:
        raise GuardRefused("cut_invalid")
    return int(v)


def _stat_key(path: str):
    try:
        st = os.stat(path)
    except OSError:
        raise GuardRefused("file_unavailable") from None
    if not st.st_ino:
        raise GuardRefused("inode_unavailable")                  # sem inode confiavel (ex.: Windows antigo): recusa
    return (st.st_dev, st.st_ino)


def _check_path(path) -> str:
    if type(path) is not str or not path or "\x00" in path or "?" in path or path == ":memory:" \
            or path.startswith("file:"):
        raise GuardRefused("db_file_path_required")
    p = Path(path).absolute()
    if any(is_link(n) for n in (p, *p.parents)):
        raise GuardRefused("db_file_without_symlink_required")
    if not p.parent.is_dir() or not os.path.isfile(p):
        raise GuardRefused("db_file_missing")                    # nunca cria
    return str(p)


@dataclass(frozen=True)
class IntentDbSnapshot:
    latch_state: str
    db_identity: str
    cut_epoch: int
    schema_version: str


class _GuardTx:
    """Valor opaco de uma transacao do guard. Nao expoe SQL, commit nem rollback; so o que foi lido na transacao."""
    __slots__ = ("_snap", "_alive")

    def __init__(self, snap):
        object.__setattr__(self, "_snap", snap)
        object.__setattr__(self, "_alive", True)

    def __setattr__(self, k, v):
        raise AttributeError("imutavel")

    @property
    def snap(self) -> IntentDbSnapshot:
        if not self._alive:
            raise GuardRefused("tx_closed")
        return self._snap


class IntentDbGuard:
    def __init__(self, path):
        self._path = _check_path(path)
        self._tid = threading.get_ident()
        self._in_tx = False
        self._closed = False
        self._conn = None
        self.origin_id = uuid.uuid4().hex                        # identidade desta ORIGEM (comparada pelo owner)
        self.last_failure = None
        self.close_confirmed = None
        pre = _stat_key(self._path)
        uri = Path(self._path).as_uri() + "?mode=rw"             # mode=rw: nunca cria; caminho com encoding de URI
        try:
            conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        except (sqlite3.Error, OSError):
            raise GuardRefused("open_failed") from None
        try:
            conn.execute("PRAGMA busy_timeout = 0")
            conn.execute("SELECT 1 FROM sqlite_master").fetchone()   # fixa o fd no arquivo
            post = _stat_key(self._path)
            if pre != post:
                raise GuardRefused("file_changed_during_open")
        except BaseException as exc:
            with contextlib.suppress(Exception):
                conn.close()
            if isinstance(exc, sqlite3.Error):
                raise GuardRefused("open_failed") from None
            raise
        self._conn, self._key = conn, post

    @property
    def origin_key(self):
        """(caminho, st_dev, st_ino) registrados na abertura. So dado; nao e autenticidade."""
        return (self._path, *self._key)

    def _alive(self):
        if self._closed or self._conn is None:
            raise GuardRefused("closed")
        if threading.get_ident() != self._tid:
            raise GuardRefused("wrong_thread")

    @contextlib.contextmanager
    def transaction(self, *, db_identity):
        """SINCRONO. Nunca fazer await dentro. BEGIN IMMEDIATE do proprio guard (timeout 0); ROLLBACK e fechamento em
        qualquer saida (inclusive BaseException). Rende um _GuardTx com o que foi lido dentro da transacao."""
        self._alive()
        if self._in_tx:
            raise GuardRefused("transaction_active")
        if type(db_identity) is not str or not db_identity:
            raise GuardRefused("db_identity_invalid")
        if _stat_key(self._path) != self._key:
            raise GuardRefused("file_replaced")
        self._in_tx = True
        tx = None
        body_exc = None
        try:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error:
                raise GuardRefused("db_busy_or_unavailable") from None   # sem retry
            if _stat_key(self._path) != self._key:
                raise GuardRefused("file_replaced")
            try:
                state = read_latch(self._conn, db_identity)
                require_intent_schema(self._conn)
            except LatchUnreadable as exc:
                raise GuardRefused(f"latch:{exc}") from None
            except (RuntimeError, sqlite3.Error):
                raise GuardRefused("intent_schema_invalid") from None
            cut = read_cut_strict(self._conn)
            tx = _GuardTx(IntentDbSnapshot(state, db_identity, cut, INTENT_SCHEMA_VERSION))
            yield tx
        except BaseException as exc:
            body_exc = exc                                      # a excecao ORIGINAL nunca e substituida
            raise
        finally:
            if tx is not None:
                object.__setattr__(tx, "_alive", False)
            cleanup_exc = None
            try:
                if not self._closed:                            # close() dentro do contexto ja encerrou o handle
                    try:
                        if self._conn.in_transaction:
                            self._conn.execute("ROLLBACK")
                    except BaseException as exc:                # inclui CancelledError/KeyboardInterrupt no PROPRIO cleanup
                        cleanup_exc = exc
            finally:
                self._in_tx = False                             # estado nunca fica preso
            if cleanup_exc is not None:
                close_exc = self._discard()                     # descarta o handle SEMPRE; guard inutilizavel
                self.last_failure = "rollback_failed"
                if body_exc is None:                            # com excecao do corpo, a ORIGINAL segue intacta
                    if not isinstance(cleanup_exc, Exception):
                        raise cleanup_exc                       # cancelamento nunca vira sucesso
                    if close_exc is not None and not isinstance(close_exc, Exception):
                        raise close_exc
                    raise GuardRefused("rollback_failed") from None

    def _discard(self):
        """Marca o guard como inutilizavel ANTES de fechar. Devolve a excecao de close() (ou None); NUNCA a levanta aqui,
        para nao substituir uma excecao em curso. close_confirmed so e True se conn.close() concluiu."""
        self._closed = True
        self.close_confirmed = False
        try:
            self._conn.close()
        except BaseException as exc:
            if self.last_failure is None:
                self.last_failure = "close_unconfirmed"
            return exc
        self.close_confirmed = True
        return None

    def close(self) -> None:
        if self._closed:
            return
        if threading.get_ident() != self._tid:
            raise GuardRefused("wrong_thread")
        exc = self._discard()
        if exc is not None and not isinstance(exc, Exception):
            raise exc                                           # BaseException de close() nao e engolida (estado ja marcado)
