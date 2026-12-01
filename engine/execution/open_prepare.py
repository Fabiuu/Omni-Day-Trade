"""PROPOSTA offline (lote 2, fases async): PREPARADOR fora do owner. Registro tecnico; aprovacao vive nas mensagens do revisor.

Roda em thread (executor): so le o SQLite em conexao PROPRIA ro (criada, usada e fechada nesta funcao, na mesma thread,
sem check_same_thread=False) e devolve um DTO. NAO recebe client, STOP nem loop: so o Job minimo. Nao autentica; stat e
SQLite sincronos; timeout 0 nao e deadline de FS; cancelar a coroutine NAO para a thread (a conclusao tardia so cai no
publish com tentativa velha e e recusada)."""
from __future__ import annotations

import contextlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from engine.execution.buy_latch import LatchUnreadable, read_latch
from engine.execution.executor import INTENT_SCHEMA_VERSION, require_intent_schema
from engine.execution.intent_guard import GuardRefused, _stat_key, read_cut_strict


@dataclass(frozen=True)
class Job:
    ticket: object          # token privado da tentativa (o owner compara por identidade)
    nonce: int
    origin_id: str
    path: str
    db_identity: str


@dataclass(frozen=True)
class Prepared:
    ticket: object
    nonce: int
    origin_id: str
    path: str
    dev: int
    ino: int
    db_identity: str
    cut_epoch: int
    schema_version: str
    latch_state: str


_connect = sqlite3.connect          # ponto unico de abertura (testes injetam falhas de cleanup aqui)


def _mark(exc, what) -> None:
    with contextlib.suppress(Exception):
        exc.cleanup_failure = what       # so um codigo fixo, sem mensagem nem segredo


def read_manifest_ro(job) -> Prepared:
    """Nao emite Prepared se o cleanup falhar: o retorno so acontece DEPOIS do rollback e do close confirmados.
    Rollback e close rodam cada um no seu proprio try (o close roda SEMPRE). Com excecao do corpo, a ORIGINAL segue
    (a falha de cleanup fica em exc.cleanup_failure, codigo fixo); sem excecao do corpo, Exception do cleanup vira
    GuardRefused('cleanup_failed') e Cancelled/KeyboardInterrupt propagam DEPOIS de fechar o handle."""
    if type(job) is not Job:
        raise GuardRefused("job_invalid")
    pre = _stat_key(job.path)
    try:
        conn = _connect(Path(job.path).as_uri() + "?mode=ro", uri=True, isolation_level=None)
    except (sqlite3.Error, OSError):
        raise GuardRefused("open_failed") from None
    result = None
    body_exc = None
    try:
        try:
            conn.execute("PRAGMA busy_timeout = 0")
            conn.execute("BEGIN")                                # leitura consistente sem tomar o lock de escrita
            try:
                state = read_latch(conn, job.db_identity)
                require_intent_schema(conn)                      # so DDL; nunca o probe mutante
            except LatchUnreadable as exc:
                raise GuardRefused(f"latch:{exc}") from None
            except (RuntimeError, sqlite3.Error):
                raise GuardRefused("intent_schema_invalid") from None
            cut = read_cut_strict(conn)
            post = _stat_key(job.path)
            if pre != post:
                raise GuardRefused("file_changed_during_read")
            result = Prepared(job.ticket, job.nonce, job.origin_id, job.path, post[0], post[1], job.db_identity, cut,
                              INTENT_SCHEMA_VERSION, state)
        except sqlite3.Error:
            raise GuardRefused("db_unreadable") from None
    except BaseException as exc:
        body_exc = exc
        raise
    finally:
        rb_exc = close_exc = None
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        except BaseException as exc:
            rb_exc = exc
        try:
            conn.close()                                          # SEMPRE tenta fechar, mesmo se o rollback falhou
        except BaseException as exc:
            close_exc = exc
        if rb_exc is not None or close_exc is not None:
            result = None                                         # nunca emite Prepared com cleanup falho
            if body_exc is not None:
                _mark(body_exc, "rollback_failed" if rb_exc is not None else "close_unconfirmed")
            else:
                first = rb_exc if rb_exc is not None else close_exc
                if not isinstance(first, Exception):
                    raise first                                   # cancelamento propaga DEPOIS do cleanup
                if close_exc is not None and not isinstance(close_exc, Exception):
                    raise close_exc
                raise GuardRefused("cleanup_failed") from None
    return result
