"""Latch DURAVEL do BuyPort (delta 47, OFFLINE, nao ligado a nada). Tabela versionada no MESMO DB das intents.

- install_latch: migracao EXPLICITA (nunca implicita na partida).
- read_latch: validacao estrita (DDL exato, linha unica, schema, db_identity). Tabela ausente, DDL alterado, linha
  faltando/duplicada, identidade diferente ou DB ilegivel => LatchUnreadable => partida bloqueada. NUNCA cria limpo e segue.
- A porta consulta o latch DENTRO do BEGIN IMMEDIATE da reserva (uma segunda porta/processo ve o mesmo estado).
- Rearme (delta 49): so se a intent JA guarda contract_id e ele e IGUAL ao da evidencia (match exato); contract_id
  desconhecido (NULL) = SEM caminho (nao se preenche pelo contrato escolhido pelo chamador; falta correlacao verificada
  proposta/transacao/statement). Exige latch.intent_key == intent da evidencia, moeda da sessao, e leitura POSTERIOR ao
  incidente (read_at_ms > latch.set_ms, nao no futuro; sem TTL). NAO prova que o contrato pertence a intent alem do
  contract_id ja gravado na propria intent. Resolve apenas intent+latch; ambiguidade normal (unknown sem latch) NAO tem
  recovery aqui.  Nao ha rearme por string. Caso no-buy: indisponivel ate existir leitura
  de statement (ausencia no portfolio NAO prova ausencia de compra).
Limites: corrupcao/apagamento externo do DB so e detectado por manifesto/identidade (sem garantia magica); a evidencia
tipada e validada em estrutura e vinculos, mas a FONTE do ReadResult nao e autenticada aqui."""
from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from dataclasses import dataclass

LATCH_SCHEMA = "BL1"
LATCH_DDL = """CREATE TABLE buy_port_latch (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema TEXT NOT NULL,
    db_identity TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('clear', 'latched')),
    reason TEXT,
    intent_key TEXT,
    set_ms INTEGER,
    rearm_ms INTEGER,
    rearm_digest TEXT
)"""


INFLIGHT_SCHEMA = "BS1"
INFLIGHT_DDL = """CREATE TABLE buy_port_inflight (
    intent_key TEXT PRIMARY KEY,
    schema TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('reserved', 'sending', 'ended')),
    session_uid TEXT NOT NULL,
    set_ms INTEGER NOT NULL
)"""


_SENDING = "EXISTS (SELECT 1 FROM buy_port_inflight WHERE intent_key = OLD.idempotency_key AND state = 'sending')"
INFLIGHT_TRIGGERS = {
    # Guardas do protocolo no PROPRIO ledger: enquanto houver 'sending', o ledger nao muda por fora da porta.
    # Limite: quem tem acesso ao DB pode dropar triggers (detectado na proxima leitura estrita, nao durante o await).
    "buy_port_guard_intent_upd": "CREATE TRIGGER buy_port_guard_intent_upd BEFORE UPDATE ON order_intents WHEN " + _SENDING
    + " BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_sending'); END",
    "buy_port_guard_intent_del": "CREATE TRIGGER buy_port_guard_intent_del BEFORE DELETE ON order_intents WHEN " + _SENDING
    + " BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_sending'); END",
    "buy_port_guard_intent_ins": "CREATE TRIGGER buy_port_guard_intent_ins BEFORE INSERT ON order_intents WHEN EXISTS "
    "(SELECT 1 FROM buy_port_inflight WHERE state = 'sending') BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_sending'); END",
    "buy_port_guard_inflight_del": "CREATE TRIGGER buy_port_guard_inflight_del BEFORE DELETE ON buy_port_inflight"
    " BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_immutable'); END",
    # INSERT/UPDATE exigem a funcao de conexao buy_port_writer_ok (registrada so pelo InflightWriter da porta, com GRANT
    # por statement). Conexao sem a funcao => erro "no such function" (fail-closed). NAO e autenticacao: codigo com
    # acesso ao DB pode registrar a propria funcao (caracterizado em teste).
    "buy_port_guard_inflight_ins": "CREATE TRIGGER buy_port_guard_inflight_ins BEFORE INSERT ON buy_port_inflight WHEN "
    "NEW.state IS NOT 'reserved' OR buy_port_writer_ok(NEW.intent_key, '', NEW.state) IS NOT 1"
    " BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_writer'); END",
    "buy_port_guard_inflight_upd": "CREATE TRIGGER buy_port_guard_inflight_upd BEFORE UPDATE ON buy_port_inflight WHEN "
    "buy_port_writer_ok(OLD.intent_key, OLD.state, NEW.state) IS NOT 1 OR NOT ("
    "(OLD.state = 'reserved' AND NEW.state IN ('sending', 'ended')) OR (OLD.state = 'sending' AND NEW.state = 'ended')) "
    "OR NEW.intent_key IS NOT OLD.intent_key OR NEW.session_uid IS NOT OLD.session_uid OR NEW.schema IS NOT OLD.schema"
    " BEGIN SELECT RAISE(ABORT, 'buy_port_inflight_transition'); END",
}

INTENT_GUARD_TRIGGERS = {k: v for k, v in INFLIGHT_TRIGGERS.items() if k.startswith("buy_port_guard_intent_")}


class LatchUnreadable(RuntimeError):
    pass


class RearmRefused(RuntimeError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _norm(sql: str) -> str:
    return re.sub(r"\s+", " ", sql or "").strip().lower()


def install_latch(ic, db_identity: str) -> None:
    """Migracao explicita. Idempotente SO se o estado existente ja for valido; senao recusa."""
    if type(db_identity) is not str or not db_identity:
        raise LatchUnreadable("db_identity_invalid")
    row = ic.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='buy_port_latch'").fetchone()
    if row is not None:
        read_latch(ic, db_identity)
        if ic.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='buy_port_inflight'").fetchone() is None:
            ic.execute(INFLIGHT_DDL)                                    # migracao explicita do estado "envio em curso"
        _install_triggers(ic)
        read_inflight(ic)
        return
    ic.execute(INFLIGHT_DDL)
    _install_triggers(ic)
    ic.execute(LATCH_DDL)
    ic.execute("INSERT INTO buy_port_latch (id, schema, db_identity, state, set_ms) VALUES (1, ?, ?, 'clear', ?)",
               (LATCH_SCHEMA, db_identity, time.time_ns() // 1_000_000))


def _install_triggers(ic) -> None:
    have = {r[0] for r in ic.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()}
    for name, ddl in INFLIGHT_TRIGGERS.items():
        if name not in have:
            ic.execute(ddl)


def read_inflight(ic) -> int:
    """Valida DDL exato e as linhas de buy_port_inflight. Devolve quantas estao 'sending'. Anomalia => LatchUnreadable."""
    try:
        row = ic.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='buy_port_inflight'").fetchone()
        if row is None or _norm(row[0]) != _norm(INFLIGHT_DDL):
            raise LatchUnreadable("inflight_table_missing_or_altered")
        rows = ic.execute("SELECT intent_key, schema, state, session_uid, set_ms FROM buy_port_inflight").fetchall()
        trig = dict(ic.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'buy_port_guard_%'").fetchall())
        if set(trig) != set(INFLIGHT_TRIGGERS) or any(_norm(trig[k]) != _norm(v) for k, v in INFLIGHT_TRIGGERS.items()):
            raise LatchUnreadable("inflight_triggers_missing_or_altered")
        known = {r[0] for r in ic.execute("SELECT idempotency_key FROM order_intents").fetchall()}
        if any(r[0] not in known for r in rows):
            raise LatchUnreadable("inflight_orphan")                 # linha sem intent: referencia quebrada
    except LatchUnreadable:
        raise
    except sqlite3.Error as exc:
        raise LatchUnreadable(f"db_error:{type(exc).__name__}") from exc
    n = 0
    for k, sch, st, uid, ms in rows:
        if (type(k) is not str or not k or sch != INFLIGHT_SCHEMA or st not in ("reserved", "sending", "ended")
                or type(uid) is not str or not uid or type(ms) is not int or ms <= 0):
            raise LatchUnreadable("inflight_row_invalid")
        n += st == "sending"
    return n


class InflightWriter:
    """API UNICA de transicao de buy_port_inflight (delta 53). Registra na conexao da porta a funcao
    buy_port_writer_ok e concede, por statement, so a transicao exata (chave, estado_antigo, estado_novo). Outras conexoes
    (admin/legado/outro processo) nao tem a funcao e os triggers abortam. Modelo de ameaca: protege contra erro/legado/outro
    processo, NAO contra codigo com acesso ao DB que registre a propria funcao. Chamar dentro da transacao do chamador."""

    def __init__(self, ic):
        self._ic, self._grant = ic, None
        ic.create_function("buy_port_writer_ok", 3, self._ok, deterministic=False)

    def _ok(self, key, old, new):
        return 1 if self._grant == (key, old, new) else 0

    def _run(self, sql, params, grant) -> int:
        self._grant = grant
        try:
            return self._ic.execute(sql, params).rowcount
        finally:
            self._grant = None

    def insert_reserved(self, key: str, session_uid: str) -> None:
        self._run("INSERT INTO buy_port_inflight (intent_key, schema, state, session_uid, set_ms) VALUES (?,?, 'reserved', ?, ?)",
                  (key, INFLIGHT_SCHEMA, session_uid, time.time_ns() // 1_000_000), (key, "", "reserved"))

    def begin(self, key: str, session_uid: str) -> bool:
        return self._run("UPDATE buy_port_inflight SET state='sending', set_ms=? WHERE intent_key=? AND state='reserved'"
                         " AND session_uid=?", (time.time_ns() // 1_000_000, key, session_uid),
                         (key, "reserved", "sending")) == 1

    def end(self, key: str) -> bool:
        return self._run("UPDATE buy_port_inflight SET state='ended' WHERE intent_key=? AND state='sending'",
                         (key,), (key, "sending", "ended")) == 1

    def close_reserved(self, key: str) -> bool:
        return self._run("UPDATE buy_port_inflight SET state='ended' WHERE intent_key=? AND state='reserved'",
                         (key,), (key, "reserved", "ended")) == 1


def read_latch(ic, db_identity: str) -> str:
    """'clear' | 'latched'. Qualquer anomalia => LatchUnreadable (bloqueia)."""
    try:
        row = ic.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='buy_port_latch'").fetchone()
        if row is None or _norm(row[0]) != _norm(LATCH_DDL):
            raise LatchUnreadable("latch_table_missing_or_altered")
        rows = ic.execute("SELECT id, schema, db_identity, state, reason, intent_key, set_ms, rearm_ms, rearm_digest"
                          " FROM buy_port_latch").fetchall()
    except sqlite3.Error as exc:
        raise LatchUnreadable(f"db_error:{type(exc).__name__}") from exc
    if len(rows) != 1 or rows[0][0] != 1:
        raise LatchUnreadable("latch_row_missing_or_duplicated")
    _id, schema, ident, state, reason, ikey, set_ms, rearm_ms, rdigest = rows[0]
    if schema != LATCH_SCHEMA:
        raise LatchUnreadable("latch_schema_mismatch")
    if ident != db_identity:
        raise LatchUnreadable("latch_db_identity_mismatch")
    if state not in ("clear", "latched"):
        raise LatchUnreadable("latch_state_invalid")
    _int = lambda v: type(v) is int and v > 0                                  # noqa: E731
    _str = lambda v: type(v) is str and v != ""                                # noqa: E731
    if not _int(set_ms) or (rearm_ms is not None and not _int(rearm_ms)) or (ikey is not None and not _str(ikey)) \
            or (reason is not None and not _str(reason)) or (rdigest is not None and not _str(rdigest)):
        raise LatchUnreadable("latch_metadata_invalid")
    if state == "latched" and not _str(reason):
        raise LatchUnreadable("latch_metadata_invalid")
    return state


def read_latch_meta(ic, db_identity: str) -> dict:
    """Estado + metadados ja validados (reason/intent_key/set_ms)."""
    st = read_latch(ic, db_identity)
    r, k, s = ic.execute("SELECT reason, intent_key, set_ms FROM buy_port_latch WHERE id=1").fetchone()
    return {"state": st, "reason": r, "intent_key": k, "set_ms": s}


def set_latch(ic, reason: str, intent_key: str | None) -> bool:
    """Chamar dentro de uma transacao (ou autocommit). True se UMA linha mudou."""
    cur = ic.execute("UPDATE buy_port_latch SET state='latched', reason=?, intent_key=?, set_ms=? WHERE id=1",
                     (reason, intent_key, time.time_ns() // 1_000_000))
    return cur.rowcount == 1


@dataclass(frozen=True)
class RearmEvidence:
    """Evidencia TIPADA. `read_result` e um ReadResult do adapter read-only (op 'contract'). Nao e string."""
    intent_key: str
    contract_id: int
    read_result: object
    outcome: str = "bought_settled"       # unico caminho disponivel; 'no_buy_proven' indisponivel (sem statement)


def rearm(ic, evidence, *, snap) -> None:
    """Rearme durável. Uma transacao BEGIN IMMEDIATE: valida vinculos, liquida a PROPRIA intent e limpa o latch.
    Divergencia, duplicidade ou outras pendencias mantem o latch."""
    from engine.execution.readonly_adapter import ReadResult
    from engine.application.forex_settle_trio import derive_settle_trio, settle_digest
    if not isinstance(evidence, RearmEvidence):
        raise RearmRefused("evidence_not_typed")
    if evidence.outcome != "bought_settled":
        raise RearmRefused("no_buy_proof_unavailable")
    r = evidence.read_result
    if (not isinstance(r, ReadResult) or r.op != "contract" or r.found is not True or len(r.payload) != 1
            or type(evidence.contract_id) is not int or evidence.contract_id <= 0):
        raise RearmRefused("read_result_invalid_or_not_found")
    contract_row = r.payload[0]
    if type(contract_row) not in (tuple, list) or len(contract_row) not in (4, 5):
        raise RearmRefused("contract_payload_invalid")
    cid, status, _profit, is_sold = contract_row[:4]
    sell_time = contract_row[4] if len(contract_row) == 5 else None
    if cid != evidence.contract_id:
        raise RearmRefused("contract_not_terminal_or_mismatch")
    trio = derive_settle_trio(intent_key=evidence.intent_key, contract_id=cid, status=status,
                              is_sold=is_sold, profit=_profit, sell_time=sell_time,
                              read_at_ms=r.read_at_ms)
    if trio is None:
        raise RearmRefused("contract_not_terminal_or_mismatch")
    if snap is None or (r.account_hash, r.scope, r.generation, r.session_uid, r.db_identity, r.cut_epoch,
                        r.schema_version) != (snap.account_hash, snap.scope, snap.generation, snap.session_uid,
                                              snap.db_identity, snap.cut_epoch, snap.schema_version):
        raise RearmRefused("evidence_not_bound_to_current_session")
    scope, generation, db_identity = snap.scope, snap.generation, snap.db_identity
    now_ms = time.time_ns() // 1_000_000
    if r.currency != snap.currency or type(r.read_at_ms) is not int or r.read_at_ms <= 0 or r.read_at_ms > now_ms:
        raise RearmRefused("currency_or_read_time_invalid")
    if ic.isolation_level is not None or ic.in_transaction:
        raise RearmRefused("connection_state_invalid")
    ic.execute("BEGIN IMMEDIATE")
    try:
        try:
            read_inflight(ic)
        except LatchUnreadable as exc:
            raise RearmRefused(f"inflight_unreadable:{exc}") from exc
        if ic.execute("SELECT 1 FROM buy_port_inflight WHERE intent_key=? AND state='sending'",
                      (evidence.intent_key,)).fetchone():
            raise RearmRefused("send_in_progress_or_writer_unknown")   # escritor possivelmente ativo (ou morto no envio)
        meta = read_latch_meta(ic, db_identity)
        if meta["state"] != "latched":
            raise RearmRefused("latch_not_set")
        if meta["intent_key"] != evidence.intent_key:
            raise RearmRefused("latch_intent_mismatch")
        if r.read_at_ms <= meta["set_ms"]:
            raise RearmRefused("read_not_after_incident")
        rows = ic.execute("SELECT idempotency_key, scope, contract_id, state FROM order_intents"
                          " WHERE state NOT IN ('settled', 'resolved_no_buy')").fetchall()
        mine = [x for x in rows if x[0] == evidence.intent_key]
        if len(mine) != 1 or len(rows) != 1:                      # intent ausente/duplicada ou OUTRAS pendencias
            raise RearmRefused("intent_missing_or_other_pending")
        _k, sc, ccid, st = mine[0]
        if sc != scope:
            raise RearmRefused("intent_scope_divergent")
        if ccid is None:
            raise RearmRefused("contract_unknown_no_verified_correlation")
        if ccid != evidence.contract_id:
            raise RearmRefused("intent_contract_divergent")
        settle_status, settle_profit, settle_epoch = trio['status'], trio['profit'], trio['epoch']
        settlement_digest = settle_digest('rearm', intent_key=evidence.intent_key, contract_id=cid,
                                          status=settle_status, profit=settle_profit,
                                          epoch=settle_epoch, origin=trio['origin'])
        n = ic.execute("UPDATE order_intents SET state='settled', contract_id=?,settle_profit=?,settle_status=?,settle_epoch=?,settle_digest=? WHERE idempotency_key=? AND scope=? AND state=?",
                       (evidence.contract_id, settle_profit, settle_status, settle_epoch, settlement_digest, evidence.intent_key, scope, st)).rowcount
        digest = hashlib.sha256(f"{evidence.intent_key}|{evidence.contract_id}|{generation}".encode()).hexdigest()
        n2 = ic.execute("UPDATE buy_port_latch SET state='clear', rearm_ms=?, rearm_digest=? WHERE id=1",
                        (time.time_ns() // 1_000_000, digest)).rowcount
        if n != 1 or n2 != 1:
            raise RearmRefused("update_rowcount_unexpected")
        ic.execute("COMMIT")
    except BaseException:
        if ic.in_transaction:
            ic.execute("ROLLBACK")
        raise
