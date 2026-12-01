"""PROPOSTA offline (lote 2): OP_STARTUP_READ ISOLADA. Registro tecnico; aprovacao vive nas mensagens do revisor.

NAO integra: nada aqui e chamado por BuyPort, owner, composer ou rearm; nao muda classe/constructor do port. Gate False.
Faz UMA leitura estrita do DB da intent e devolve um DTO imutavel. Nao escreve (conexao mode=ro, so SELECT/BEGIN/ROLLBACK).

Escolha: FUNCAO que cria, usa e fecha o handle na mesma thread (sem guard persistente). Menor: nao ha handle vivo entre
chamadas, nao ha estado a limpar alem do proprio retorno, e o cleanup e confirmado ANTES do retorno.

O que le (numa transacao de leitura): latch estrito (DDL+linha+identidade), DDL do intent (so leitura), cut estrito,
protocolo inflight (DDL+triggers+referencias), TODAS as linhas de order_intents e de buy_port_inflight. Estado/linha
desconhecido ou invalido = recusa (nunca vira "vazio"). Inconsistencias entre intents terminais, inflight e latch NAO sao
esquecidas: vao em `inconsistencies` e bloqueiam.
NAO prova: autenticidade, ABA, quietude de escritores fora da transacao, responsividade, crash-safety. DTO descreve o
instante da leitura.
"""
from __future__ import annotations

import asyncio
import contextlib
import math
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from engine.execution.buy_latch import LatchUnreadable, read_inflight, read_latch
from engine.execution.executor import (_ALL_STATES, INTENT_SCHEMA_VERSION, MAX_ABS_PROFIT, ORDER_STATUSES,
                                       TERMINAL_STATES, require_intent_schema)
from engine.execution.intent_guard import GuardRefused, _check_path, _stat_key, read_cut_strict

_connect = sqlite3.connect          # ponto unico de abertura (testes injetam falhas)


@dataclass(frozen=True)
class StartupState:
    path: str
    dev: int
    ino: int
    db_identity: str
    cut_epoch: int
    schema_version: str
    latch_state: str
    intents_total: int
    intents_terminal: int
    intents_open: tuple              # ((estado, contagem), ...) ordenado; so estados NAO terminais
    inflight_reserved: int
    inflight_sending: int
    inflight_ended: int
    inconsistencies: tuple           # codigos fixos, ordenados

    @property
    def blocked(self) -> bool:
        """Qualquer coisa diferente de 'tudo limpo' bloqueia. NAO significa pronto/conectado/autorizado quando False."""
        return (self.latch_state != "clear" or bool(self.intents_open) or self.inflight_reserved > 0
                or self.inflight_sending > 0 or bool(self.inconsistencies))


def _mark(exc, what) -> None:
    with contextlib.suppress(Exception):
        exc.cleanup_failure = what       # so um codigo fixo, sem mensagem nem segredo


_HEX64 = re.compile(r"[0-9a-f]{64}")
_FIELDS = ("idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state, contract_id, order_id,"
           " settle_profit, settle_status, settle_epoch, settle_digest")


def _posint(v) -> bool:
    return type(v) is int and v > 0


def _base_ok(k, scope, did, pid, ask, cms, st, cid, oid, sp, ss, se, sd) -> bool:
    """Forma essencial de QUALQUER linha (constraints do codigo existente: decision_id>0 em buy()/orders.id; ask finito
    >=0 e >0 fora do vinculo legado; proposal_id nao vazio; created_ms>0). Fora disso = linha corrompida => recusa."""
    ask_ok = type(ask) in (int, float) and math.isfinite(ask) and (ask > 0 or (ask == 0 and pid == "legacy"))
    return (type(k) is str and bool(k) and type(scope) is str and bool(scope) and _posint(did)
            and type(pid) is str and bool(pid) and ask_ok and _posint(cms) and st in _ALL_STATES
            and (cid is None or _posint(cid)) and (oid is None or _posint(oid))
            and (sp is None or type(sp) is str) and (ss is None or type(ss) is str)
            and (se is None or _posint(se)) and (sd is None or type(sd) is str))


_ORDER_STATES = ORDER_STATUSES + ("error",)                  # schema.sql: open, won, lost, sold, error


def _order_form_ok(o) -> bool:
    """Forma essencial de QUALQUER linha de orders, com ou sem intent: id/decision_id int>0, contract_id None ou int>0,
    buy_price finito>0, epoch_open int>0, duration_s int 1..86400, status conhecido. Fora disso => recusa."""
    oid, did, cid, bp, eo, dur, st = o
    return (_posint(oid) and _posint(did) and (cid is None or _posint(cid)) and type(bp) in (int, float)
            and math.isfinite(bp) and bp > 0 and _posint(eo) and type(dur) is int and 0 < dur <= 86400
            and st in _ORDER_STATES)


def _order_ok(o, did, cid, oid, ss) -> bool:
    """Forma essencial de `orders` (schema.sql + adopt/Executor): id/decision_id/contract_id int>0, buy_price finito>0,
    epoch_open int>0, duration_s int 1..86400, status == settle_status; e o vinculo (id, decision_id, contract_id)
    confere com a intent. Consistencia local, NAO prova de broker."""
    oid2, odid, ocid, bp, eo, dur, st = o
    return (oid2 == oid and _posint(oid2) and odid == did and _posint(odid) and ocid == cid and _posint(ocid)
            and type(bp) in (int, float) and math.isfinite(bp) and bp > 0 and _posint(eo)
            and type(dur) is int and 0 < dur <= 86400 and st == ss)


def _settle_full(row, orders, by_cid_intents) -> bool:
    """Terminal 'settled' com a FORMA que Executor.settle grava (contract, order, profit decimal canonico, status
    coerente com o sinal, epoch nulo ou >0, digest sha256 hex) E vinculo coerente com EXATAMENTE uma linha de `orders`
    e uma intent por contract_id. Digest hex so de forma NAO e prova. NAO e prova de broker nem verificacao: so
    consistencia local; qualquer duvida => nao verificavel => blocked."""
    k, scope, did, pid, ask, cms, st, cid, oid, sp, ss, se, sd = row
    if not (_posint(cid) and _posint(oid) and type(sp) is str and ss in ORDER_STATUSES and ss != "open"
            and type(sd) is str and _HEX64.fullmatch(sd)):
        return False
    try:
        from decimal import Decimal
        if sp != sp.strip() or not sp.isascii():
            return False
        d = Decimal(sp)
        if not d.is_finite() or abs(d) > MAX_ABS_PROFIT or format(d.normalize(), "f") != sp:
            return False
    except Exception:
        return False
    if (ss == "won") != (d > 0):
        return False
    rows = orders.get(cid, [])
    if len(rows) != 1 or by_cid_intents.get(cid, 0) != 1:      # ordem orfa ou duplicada / intent duplicada por contrato
        return False
    return _order_ok(rows[0], did, cid, oid, ss)


def _collect(conn, db_identity):
    state = read_latch(conn, db_identity)
    require_intent_schema(conn)                              # so DDL; nunca o probe mutante
    cut = read_cut_strict(conn)
    read_inflight(conn)                                      # DDL+triggers+referencias; levanta LatchUnreadable
    intents = conn.execute(f"SELECT {_FIELDS} FROM order_intents").fetchall()
    infl = conn.execute("SELECT intent_key, state FROM buy_port_inflight").fetchall()
    lkey = conn.execute("SELECT intent_key FROM buy_port_latch WHERE id=1").fetchone()[0]
    orders, orders_by_id = {}, {}
    for r in conn.execute("SELECT id, decision_id, contract_id, buy_price, epoch_open, duration_s, status"
                          " FROM orders").fetchall():
        if not _order_form_ok(r):                             # validada INDEPENDENTE de existir intent
            raise GuardRefused("order_row_invalid")
        orders.setdefault(r[2], []).append(r)                 # por contract_id: detecta duplicacao
        orders_by_id[r[0]] = r
    by_cid = {}
    for r in intents:
        if r[7] is not None:
            by_cid[r[7]] = by_cid.get(r[7], 0) + 1
    inc = set()
    by_key, opens = {}, {}
    for row in intents:
        if not _base_ok(*row) or row[0] in by_key:
            raise GuardRefused("intent_row_invalid")
        k, st, cid = row[0], row[6], row[7]
        by_key[k] = st
        if st == "resolved_no_buy":
            if any(x is not None for x in row[7:]):
                inc.add("no_buy_with_contract_or_settle_fields")
        elif st == "settled":
            if not _settle_full(row, orders, by_cid):
                # nao verificavel: formas legitimas porem SEM prova (rearm: so contract; adopt: so status) tambem caem aqui
                inc.add("settled_not_verifiable")
        else:
            opens[st] = opens.get(st, 0) + 1
    # vinculo intent->ordem e ordens ORFAS (conservador): toda ordem precisa de UMA intent que a referencie com o mesmo
    # (order_id, decision_id, contract_id); ordem sem intent (inclusive historico terminal/legado) => bloqueia.
    # Tratamento de historico orfao terminal: NAO e reconhecido como "limpo" aqui (nao ha prova de vinculo); e fail-closed
    # e incompativel com o lifecycle final de DB com ordens legadas.
    linked = {}
    for row in intents:
        did, cid, oid = row[2], row[7], row[8]
        if oid is not None:
            o = orders_by_id.get(oid)
            if o is None or o[1] != did or o[2] != cid:
                inc.add("order_link_inconsistent")
            else:
                linked[oid] = linked.get(oid, 0) + 1
    for oid, o in orders_by_id.items():
        if linked.get(oid, 0) != 1:
            inc.add("order_orphan_or_multi_linked")
    cnt = {"reserved": 0, "sending": 0, "ended": 0}
    for k, st in infl:
        cnt[st] += 1                                         # read_inflight ja validou o conjunto de estados
        if st in ("reserved", "sending") and by_key[k] in TERMINAL_STATES:
            inc.add("inflight_open_on_terminal_intent")
    if lkey is not None and lkey not in by_key:
        inc.add("latch_intent_missing")
    return (state, cut, len(intents), sum(1 for v in by_key.values() if v in TERMINAL_STATES),
            tuple(sorted(opens.items())), cnt, tuple(sorted(inc)))


def read_startup_state(path, db_identity) -> StartupState:
    """SINCRONA (thread dedicada do chamador). Cria, usa e fecha o handle aqui. So retorna DEPOIS de rollback e close
    confirmados. Com excecao do corpo, a ORIGINAL segue (falha de cleanup em exc.cleanup_failure, codigo fixo); sem ela,
    Exception de cleanup vira GuardRefused('cleanup_failed') e Cancelled/KeyboardInterrupt propagam DEPOIS de fechar."""
    if type(db_identity) is not str or not db_identity:
        raise GuardRefused("db_identity_invalid")
    p = _check_path(path)
    pre = _stat_key(p)
    try:
        conn = _connect(Path(p).as_uri() + "?mode=ro", uri=True, isolation_level=None)
    except (sqlite3.Error, OSError):
        raise GuardRefused("open_failed") from None
    result = None
    body_exc = None
    try:
        try:
            conn.execute("PRAGMA busy_timeout = 0")
            conn.execute("BEGIN")                            # leitura consistente, sem lock de escrita
            try:
                col = _collect(conn, db_identity)
            except GuardRefused:
                raise                                        # motivo ja fixo (cut, intent_row_invalid)
            except LatchUnreadable as exc:
                raise GuardRefused(f"latch:{exc}") from None
            except (RuntimeError, sqlite3.Error):
                raise GuardRefused("intent_schema_invalid") from None
            post = _stat_key(p)
            if pre != post:
                raise GuardRefused("file_changed_during_read")
            state, cut, total, term, opens, cnt, inc = col
            result = StartupState(p, post[0], post[1], db_identity, cut, INTENT_SCHEMA_VERSION, state, total, term,
                                  opens, cnt["reserved"], cnt["sending"], cnt["ended"], inc)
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
            conn.close()                                     # SEMPRE tenta fechar
        except BaseException as exc:
            close_exc = exc
        if rb_exc is not None or close_exc is not None:
            result = None                                    # nunca devolve DTO com cleanup falho
            if rb_exc is not None:
                _mark(rb_exc, "rollback_failed")             # TODA excecao de cleanup leva o codigo ANTES de repropagar
            if close_exc is not None:
                _mark(close_exc, "close_unconfirmed")
            if body_exc is not None:
                _mark(body_exc, "rollback_failed" if rb_exc is not None else "close_unconfirmed")
            else:
                first = rb_exc if rb_exc is not None else close_exc
                if not isinstance(first, Exception):
                    raise first
                if close_exc is not None and not isinstance(close_exc, Exception):
                    raise close_exc
                _e = GuardRefused("cleanup_failed")
                _mark(_e, "rollback_failed" if rb_exc is not None else "close_unconfirmed")
                raise _e from None
    return result


class _Job:
    __slots__ = ("done", "thread")

    def __init__(self):
        self.done = threading.Event()        # setado DEPOIS de read_startup_state retornar/levantar (cleanup da funcao feito)
        self.thread = None                   # referencia mantida: o job nunca fica sem dono


class StartupReadRunner:
    """Executa UMA leitura por vez em thread propria (uma thread por job, dona do handle de ponta a ponta). Dominio unico:
    o runner se liga ao PRIMEIRO event loop que o usa e recusa outro (foreign_loop); a admissao (checar idle + registrar o
    job) e atomica sob lock. Sem await com transacao aberta (a leitura e toda sincrona na thread). Cancelar a coroutine
    NAO perde o job: a referencia fica em `_job` (com a Thread) e o proximo read e recusado (read_in_flight) ate `done`.
    Cleanup falho ou cancelamento no cleanup envenenam o runner (cleanup_pending, sem monitor). Leitura cancelada so
    invalida aquela evidencia: NUNCA grava latch nem incidente. Nao e fila.
    LIMITES: `done` significa que a funcao de leitura retornou/levantou; close confirmado so vale quando NAO houve
    cleanup_failure. A thread e daemon: o processo pode encerrar abandonando uma leitura presa em FS; nao ha join nem
    monitor, e este runner NAO afirma que o processo e encerravel."""

    def __init__(self, *, _read=None):
        self._read = _read or read_startup_state
        self._job = None
        self._poisoned = False
        self._loop = None
        self._lock = threading.Lock()

    @property
    def idle(self) -> bool:
        with self._lock:
            return self._job is None or self._job.done.is_set()

    async def read(self, path, db_identity) -> StartupState:
        loop = asyncio.get_running_loop()
        job = _Job()
        with self._lock:                                     # admissao atomica
            if self._loop is None:
                self._loop = loop
            elif self._loop is not loop:
                raise GuardRefused("foreign_loop")
            if self._poisoned:
                raise GuardRefused("cleanup_pending")
            if self._job is not None and not self._job.done.is_set():
                raise GuardRefused("read_in_flight")
            self._job = job
        fut = loop.create_future()

        def deliver(res, exc):
            if fut.done():                    # coroutine cancelada: resultado descartado (nunca latch)
                return
            if exc is not None:
                fut.set_exception(exc)
            else:
                fut.set_result(res)

        def run():
            res = exc = None
            try:
                res = self._read(path, db_identity)
            except BaseException as e:        # noqa: BLE001 - tudo volta ao chamador como excecao
                exc = e
                if getattr(e, "cleanup_failure", None) is not None:
                    with self._lock:          # SOB lock e ANTES de done: o proximo admitido ja ve o envenenamento
                        self._poisoned = True # handle com close nao confirmado: cleanup pendente, sem monitor
            finally:
                job.done.set()
            with contextlib.suppress(RuntimeError):      # loop ja fechado
                loop.call_soon_threadsafe(deliver, res, exc)

        t = threading.Thread(target=run, name="startup-read", daemon=True)
        job.thread = t
        try:
            t.start()
        except BaseException as exc:
            with self._lock:
                if self._job is job:
                    self._job = None                         # sem job fantasma: nada rodou
            if not isinstance(exc, Exception):
                raise                                        # Cancelled/KeyboardInterrupt propagam (job ja zerado)
            raise GuardRefused("thread_start_failed") from None
        return await fut
