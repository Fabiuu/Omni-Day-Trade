"""P1: ledger de memória cumulativa append-only, sem teto global de escrita.

Substitui o caminho de crescimento limitado da tabela legada agent_memory
(que preserva seu teto histórico e segue intocada para leitura antiga).

Garantias:
- eventos imutáveis; correção é evento de revisão vinculado, nunca sobrescrita;
- replay idêntico (mesmo conteúdo) é IDEMPOTENTE: devolve o event_id
  existente, sem revisão nova nem voto duplicado;
- replay divergente da mesma identidade LEVANTA LedgerConflict (nunca mistura
  execuções silenciosamente);
- IDs estáveis (decision/agent/round/event) derivados de conteúdo;
- unicidade de outcome verificado por conta pseudonimizada (HMAC com chave
  LOCAL dedicada, gerada uma vez e guardada no próprio banco — NUNCA token
  Deriv) + contract_id + tipo de evento + revisão;
- payload/provenance passam por denylist de campos sensíveis (account, token,
  api_key, segredo, authorization...): NUNCA gravados;
- captura atômica decisão+votos+outbox com lock de escrita IMEDIATO (duas
  conexões não misturam revisões: a segunda falha fechado);
- dreno de outbox: process_outbox com claim/handler/ack transacional;
- falha de escrita (disco cheio, banco travado) levanta LedgerUnavailable com
  código — o chamador bloqueia novas operações em vez de seguir "sem memória";
- dados grandes (candles/ticks) ficam por referência hash, nunca replicados;
- sem teto de contagem: apenas batches/caches são limitados.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import date

SCHEMA_VERSION = 6

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_schema_migrations(
  version INTEGER PRIMARY KEY,
  applied_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS nightly_lessons(
  lesson_id TEXT PRIMARY KEY NOT NULL,
  trade_id TEXT NOT NULL,
  agent TEXT NOT NULL,
  lesson_date TEXT NOT NULL,
  lesson_text TEXT NOT NULL,
  created_ts INTEGER,
  UNIQUE(trade_id, agent, lesson_date));
CREATE TABLE IF NOT EXISTS memory_local_keys(
  name TEXT PRIMARY KEY,
  value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decision_snapshots(
  decision_id TEXT PRIMARY KEY,
  operation_id TEXT NOT NULL,
  scope_key TEXT NOT NULL,
  payload TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  captured_ts INTEGER NOT NULL,
  ingested_ts INTEGER);
CREATE TABLE IF NOT EXISTS agent_votes(
  event_id TEXT PRIMARY KEY,
  decision_id TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  round_id INTEGER NOT NULL,
  vote TEXT NOT NULL,
  captured_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trade_events(
  event_id TEXT PRIMARY KEY,
  operation_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  corrects_event_id TEXT,
  captured_ts INTEGER NOT NULL,
  ingested_ts INTEGER);
CREATE TABLE IF NOT EXISTS verified_outcomes(
  event_id TEXT PRIMARY KEY,
  account_pseudonym TEXT NOT NULL,
  contract_id INTEGER NOT NULL,
  event_kind TEXT NOT NULL,
  revision INTEGER NOT NULL,
  payload TEXT NOT NULL,
  captured_ts INTEGER NOT NULL,
  ingested_ts INTEGER,
  UNIQUE(account_pseudonym, contract_id, event_kind, revision));
-- Epoch de corte (TimesFM/MiroFish cortados em 08/11/2026): linhas com
-- ingested_ts <= cut_ts sao LEGADO em quarentena (nao entram em prompt,
-- score, pesos nem consolidacoes). Banco novo/vazio nasce com cut_ts=0.
CREATE TABLE IF NOT EXISTS memory_cut_epoch(
  id INTEGER PRIMARY KEY CHECK(id=1),
  cut_ts INTEGER NOT NULL,
  created_ts INTEGER NOT NULL,
  reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS memory_outbox(
  event_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  queued_ts INTEGER NOT NULL,
  processed_ts INTEGER);
CREATE TABLE IF NOT EXISTS memory_derivations(
  derivation_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  version INTEGER NOT NULL,
  input_hash TEXT NOT NULL,
  cutoff_ts INTEGER NOT NULL,
  payload TEXT NOT NULL,
  created_ts INTEGER NOT NULL,
  available_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS retrieval_receipts(
  receipt_id TEXT PRIMARY KEY,
  decision_id TEXT NOT NULL,
  role TEXT NOT NULL,
  receipt TEXT NOT NULL,
  created_ts INTEGER NOT NULL);
-- Binding imutável operação -> conta (pseudônimo local), gravado ANTES da
-- submissão. Insert-only; mesmo operation_id com outra conta = conflito.
-- Sem binding = legacy_unbound (fora de qualquer partição de conta).
CREATE TABLE IF NOT EXISTS operation_account_bindings(
  operation_id TEXT PRIMARY KEY,
  account_pseudonym TEXT NOT NULL,
  binding_version INTEGER NOT NULL,
  environment TEXT NOT NULL,
  session_ref TEXT,
  source TEXT NOT NULL,
  ingested_ts INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_bindings_account
  ON operation_account_bindings(account_pseudonym, ingested_ts);
CREATE INDEX IF NOT EXISTS ix_snapshots_op ON decision_snapshots(operation_id);
CREATE INDEX IF NOT EXISTS ix_snapshots_scope ON decision_snapshots(scope_key, captured_ts);
CREATE INDEX IF NOT EXISTS ix_votes_decision ON agent_votes(decision_id);
CREATE INDEX IF NOT EXISTS ix_votes_agent ON agent_votes(agent_id, captured_ts);
CREATE INDEX IF NOT EXISTS ix_events_op ON trade_events(operation_id, captured_ts);
CREATE INDEX IF NOT EXISTS ix_outcomes_contract ON verified_outcomes(contract_id);
CREATE INDEX IF NOT EXISTS ix_outbox_pending ON memory_outbox(processed_ts) WHERE processed_ts IS NULL;
"""

_SCOPE_KEYS = ("broker", "product", "contract_family", "asset_class", "symbol",
               "environment", "duration_s", "granularity_s", "provenance_class")

# campos que NUNCA podem ser persistidos (em nenhum nível do payload)
_SENSITIVE_KEY_PARTS = ("token", "api_key", "apikey", "secret", "password",
                        "authorization", "account_id", "account", "loginid",
                        "cookie", "header", "credential")


class LedgerUnavailable(RuntimeError):
    """Persistência de auditoria impossível: o chamador fecha novas operações."""

    def __init__(self, code: str = "memory_write_failed") -> None:
        if not code or not code.replace("_", "").isalnum() or code.lower() != code:
            code = "memory_write_failed"
        super().__init__(code)
        self.code = code


class LedgerConflict(RuntimeError):
    """Replay divergente da mesma identidade: NUNCA misturar execuções."""

    def __init__(self) -> None:
        super().__init__("memory_conflict")
        self.code = "memory_conflict"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _reject_sensitive(value, path: str = "") -> None:
    """Denylist recursiva de campos sensíveis em payload/provenance."""
    if isinstance(value, dict):
        for k, v in value.items():
            kl = str(k).lower()
            if any(part in kl for part in _SENSITIVE_KEY_PARTS):
                raise ValueError(f"campo sensível proibido no ledger: {path}{k}")
            _reject_sensitive(v, path + str(k) + ".")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _reject_sensitive(item, f"{path}{i}.")


def normalize_scope_key(scope: dict) -> str:
    """Chave estável de escopo: só campos de origem/produto, ordenados,
    sem timestamps. Escopos iguais em momentos diferentes colidem na chave."""
    if not isinstance(scope, dict):
        raise ValueError("scope deve ser dict")
    return json.dumps({k: scope.get(k) for k in _SCOPE_KEYS if k in scope},
                      sort_keys=True, separators=(",", ":"))


def local_account_key(conn: sqlite3.Connection) -> bytes:
    """Chave LOCAL PRIVADA estável para pseudônimo de conta: gerada no
    primeiro uso (secrets), persistida no banco local do motor, compartilhada
    pelo ledger e pelo journal (Executor). NUNCA token Deriv nem constante
    pública enumerável — vazamento do journal não expõe loginid e quem tem só
    o repo não enumera contas."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS memory_local_keys"
        "(name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    row = conn.execute(
        "SELECT value FROM memory_local_keys WHERE name='account_hmac'"
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO memory_local_keys(name, value) VALUES('account_hmac',?)",
            (secrets.token_hex(32),))
        conn.commit()
        row = conn.execute(
            "SELECT value FROM memory_local_keys WHERE name='account_hmac'"
        ).fetchone()
    return bytes.fromhex(row[0])


_LEGACY_QUERIES = (
    "SELECT MAX(COALESCE(ingested_ts,captured_ts)) FROM decision_snapshots",
    "SELECT MAX(COALESCE(ingested_ts,captured_ts)) FROM trade_events",
    "SELECT MAX(COALESCE(ingested_ts,captured_ts)) FROM verified_outcomes",
    "SELECT MAX(captured_ts) FROM agent_votes",
    "SELECT MAX(MAX(created_ts), MAX(available_ts)) FROM memory_derivations",
    "SELECT MAX(available_at) FROM memory_consolidations",
    "SELECT MAX(created_ts) FROM memory_archives",
    "SELECT MAX(created_ts) FROM retrieval_receipts",
)


def _legacy_max(conn) -> int:
    """Maior timestamp de QUALQUER tabela de memoria existente (inclui
    derivacoes, consolidacoes e arquivos): fronteira do legado."""
    out = 0
    for q in _LEGACY_QUERIES:
        try:
            out = max(out, int(conn.execute(q).fetchone()[0] or 0))
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc).lower():
                continue  # tabela ainda nao existe: nada legado nela
            raise RuntimeError(q) from exc  # coluna errada/erro real: NUNCA engolir (falha fechado)
    return out


def read_cut_ts(conn) -> int:
    """Epoch de corte. Ausente/malformado FALHA FECHADO: se existe qualquer
    linha de memoria, tudo que existe e legado (nao devolve 0)."""
    try:
        row = conn.execute("SELECT cut_ts FROM memory_cut_epoch WHERE id=1").fetchone()
        if row is not None and int(row[0]) >= 0:
            return int(row[0])
    except (sqlite3.Error, TypeError, ValueError):
        pass
    return _legacy_max(conn)


class MemoryLedger:
    def __init__(self, conn: sqlite3.Connection, *, clock=time.time) -> None:
        self.conn = conn
        self.clock = clock
        self.failed_writes = 0
        self.last_failure_code = None
        try:
            self.conn.executescript(_SCHEMA)
            # migração aditiva v3: INGESTÃO real (clock) separada do decided_ts
            # declarado pelo host — anti-futuro filtra por AMBOS
            cols_snap = {r[1] for r in self.conn.execute(
                "PRAGMA table_info(decision_snapshots)")}
            if "ingested_ts" not in cols_snap:
                self.conn.execute(
                    "ALTER TABLE decision_snapshots ADD COLUMN ingested_ts INTEGER")
                self.conn.execute(
                    "UPDATE decision_snapshots SET ingested_ts=captured_ts"
                    " WHERE ingested_ts IS NULL")
            # migração aditiva v4: ingested (known_at REAL do host local) em
            # outcomes verificados e trade_events — epoch_close é dado, NUNCA
            # backdata a chegada
            for table in ("verified_outcomes", "trade_events"):
                cols_t = {r[1] for r in self.conn.execute(
                    f"PRAGMA table_info({table})")}
                if "ingested_ts" not in cols_t:
                    self.conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN ingested_ts INTEGER")
                    self.conn.execute(
                        f"UPDATE {table} SET ingested_ts=captured_ts"
                        " WHERE ingested_ts IS NULL")
            # v6: hora de criação real, independente da data da operação.
            # Legado sem hora comprovada permanece NULL; sem backfill fictício.
            lesson_cols = {r[1] for r in self.conn.execute(
                "PRAGMA table_info(nightly_lessons)")}
            if "created_ts" not in lesson_cols:
                try:
                    self.conn.execute(
                        "ALTER TABLE nightly_lessons ADD COLUMN created_ts INTEGER")
                except sqlite3.OperationalError:
                    if "created_ts" not in {r[1] for r in self.conn.execute(
                            "PRAGMA table_info(nightly_lessons)")}:
                        raise
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS nightly_lessons_export_idx ON "
                "nightly_lessons(trade_id, created_ts DESC, lesson_id)")
            if self.conn.execute(
                    "SELECT 1 FROM memory_cut_epoch WHERE id=1").fetchone() is None:
                legacy = _legacy_max(self.conn)
                self.conn.execute(
                    "INSERT INTO memory_cut_epoch(id, cut_ts, created_ts, reason)"
                    " VALUES(1,?,?,?)",
                    (legacy, int(self.clock()), "cut_timesfm_mirofish_20261108"))
            self.conn.execute(
                "INSERT OR IGNORE INTO memory_schema_migrations(version, applied_ts)"
                " VALUES(?,?)", (SCHEMA_VERSION, int(self.clock())))
            # chave LOCAL dedicada ao pseudônimo de conta; nunca token Deriv
            self._account_key = local_account_key(self.conn)
            self.conn.commit()  # fecha SEMPRE a transação do init (lock livre)
        except sqlite3.OperationalError:
            raise LedgerUnavailable("memory_migration_failed")

    def _unavailable(self, code: str) -> "LedgerUnavailable":
        """Conta a falha (nunca quieta) e distingue disco cheio; o chamador
        continua fechando novas operações (latch no orchestrator)."""
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, sqlite3.OperationalError) and \
                "full" in str(exc).lower():
            code = "memory_disk_full"
        self.failed_writes = getattr(self, "failed_writes", 0) + 1
        self.last_failure_code = code
        return LedgerUnavailable(code)

    BINDING_VERSION = 1

    def account_pseudonym(self, account_ref) -> str:
        """Pseudônimo local (opaco) da conta para PARTICIONAR leituras. Nunca
        devolve/grava o identificador cru."""
        return self._pseudonym(account_ref)

    def bind_operation_account(self, *, operation_id: str, account_ref,
                               environment: str, session_ref: str | None = None,
                               source: str = "caller_asserted") -> bool:
        """Vincula a operação à conta ANTES da submissão. Imutável: replay
        idêntico devolve False (nada novo); outra conta para a mesma operação
        levanta LedgerConflict. account_ref é a referência pseudônima do
        guard (nunca loginid/token). `source` é string AFIRMADA pelo caller
        (não prova de authorize). environment tem de ser 'demo'. Replay só é
        idêntico se conta, environment, session_ref e source coincidem."""
        if not str(operation_id) or account_ref in (None, ""):
            raise ValueError("operation_id e account_ref são obrigatórios")
        _reject_sensitive({"environment": environment, "source": source})
        if environment != "demo":
            raise ValueError("binding só aceita environment=demo")
        pseudonym = self._pseudonym(account_ref)
        try:
            with self._atomic():
                row = self.conn.execute(
                    "SELECT account_pseudonym, environment, session_ref, source"
                    " FROM operation_account_bindings"
                    " WHERE operation_id=?", (str(operation_id),)).fetchone()
                if row is not None:
                    want = (pseudonym, str(environment)[:40],
                            None if session_ref is None else str(session_ref)[:64],
                            str(source)[:40])
                    if tuple(row) != want:
                        raise LedgerConflict()
                    return False
                self.conn.execute(
                    "INSERT INTO operation_account_bindings(operation_id,"
                    " account_pseudonym, binding_version, environment,"
                    " session_ref, source, ingested_ts) VALUES(?,?,?,?,?,?,?)",
                    (str(operation_id), pseudonym, self.BINDING_VERSION,
                     str(environment)[:40],
                     None if session_ref is None else str(session_ref)[:64],
                     str(source)[:40], int(self.clock())))
                return True
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")

    def _pseudonym(self, account_id) -> str:
        return hmac.new(self._account_key, f"acct:{account_id}".encode(),
                        hashlib.sha256).hexdigest()[:16]

    @contextmanager
    def _atomic(self):
        """Transação com lock de escrita IMEDIATO: o BEGIN DEFERRED padrão do
        sqlite3 só trava na primeira escrita; a atualização no-op abaixo força
        o lock no início, então duas conexões não misturam MAX(revision)+1 —
        a concorrente falha fechado (OperationalError -> LedgerUnavailable)."""
        with self.conn:
            self.conn.execute(
                "UPDATE memory_schema_migrations SET applied_ts=applied_ts"
                " WHERE version=?", (SCHEMA_VERSION,))
            yield

    def record_nightly_lesson(self, *, trade_id, agent, lesson_date, text, environment):
        """Persiste uma reflexão DEMO; replay divergente não sobrescreve.

        O chamador deve fornecer apenas IDs locais e texto de reflexão
        sanitizado; este método não consulta conta, broker ou fontes externas.
        """
        if environment != "demo" or type(environment) is not str:
            raise ValueError("Invalid environment")

        fields = (("trade_id", trade_id, 128), ("agent", agent, 64),
                  ("lesson_date", lesson_date, 10), ("text", text, 4096))
        for name, val, limit in fields:
            if type(val) is not str or not val.strip() or len(val) > limit:
                raise ValueError(f"Invalid {name}")

        try:
            d = date.fromisoformat(lesson_date)
            if d.isoformat() != lesson_date:
                raise ValueError("Invalid ISO date format")
        except (ValueError, TypeError) as e:
            raise ValueError("Invalid lesson_date") from e

        lesson_id = self.nightly_lesson_id(trade_id, agent, lesson_date)

        try:
            with self._atomic():
                cursor = self.conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO nightly_lessons
                      (lesson_id, trade_id, agent, lesson_date, lesson_text, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(trade_id, agent, lesson_date) DO NOTHING
                    """,
                    (lesson_id, trade_id, agent, lesson_date, text, int(self.clock())),
                )
                cursor.execute(
                    """
                    SELECT lesson_id, lesson_text FROM nightly_lessons
                    WHERE trade_id = ? AND agent = ? AND lesson_date = ?
                    """,
                    (trade_id, agent, lesson_date),
                )
                row = cursor.fetchone()
                if row is None:
                    raise self._unavailable("memory_write_failed")
                existing_id, existing_text = row
                if existing_id != lesson_id or existing_text != text:
                    raise LedgerConflict()
                return lesson_id
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")

    @staticmethod
    def nightly_lesson_id(trade_id, agent, lesson_date):
        identity = json.dumps([trade_id, agent, lesson_date],
                              ensure_ascii=False, separators=(",", ":"))
        return _sha("nightly_lesson:" + identity)

    def read_nightly_lesson(self, *, trade_id, agent, lesson_date):
        """Lê somente pela chave determinística, sem fallback ou scan."""
        return self.conn.execute(
            "SELECT agent, lesson_date, lesson_text FROM nightly_lessons"
            " WHERE lesson_id = ?",
            (self.nightly_lesson_id(trade_id, agent, lesson_date),),
        ).fetchone()

    # --- captura atômica: snapshot + votos + outbox numa transação ---

    def capture_decision(self, *, operation_id: str, scope: dict, snapshot: dict,
                         votes: list[dict], decided_ts: int | None = None) -> str:
        """Grava a foto da decisão e o voto de CADA agente (aprovação, rejeição
        e abstenção — nunca só vencedores). Replay IDÊNTICO é idempotente
        (mesmo decision_id, nada novo entra). Replay DIVERGENTE da mesma
        identidade levanta LedgerConflict. decided_ts NÃO entra na chave de
        escopo, só na identidade da decisão."""
        if not isinstance(snapshot, dict):
            raise ValueError("snapshot deve ser dict")
        _reject_sensitive(snapshot)
        for v in votes:
            _reject_sensitive(v)
        decided_ts = int(decided_ts if decided_ts is not None else self.clock())
        scope_key = normalize_scope_key(scope)
        decision_id = _sha(f"dec:{operation_id}|{scope_key}|{decided_ts}")[:24]
        canon_votes = [
            (str(v.get("agent_id", ""))[:60], int(v.get("round_id", 0)),
             json.dumps({k: v[k] for k in sorted(v) if k not in ("agent_id", "round_id")},
                        ensure_ascii=False))
            for v in votes
        ]
        payload = dict(snapshot)
        payload["decided_ts"] = decided_ts
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                  separators=(",", ":"))
        payload_hash = _sha(payload_json)
        now = int(self.clock())
        try:
            with self._atomic():
                existing = self.conn.execute(
                    "SELECT payload_sha256 FROM decision_snapshots WHERE decision_id=?",
                    (decision_id,)).fetchone()
                if existing is not None:
                    # identidade = snapshot + conjunto canônico de votos:
                    # mesmo snapshot com votos alterados é CONFLITO, não replay
                    if existing[0] != payload_hash:
                        raise LedgerConflict()
                    stored = self.conn.execute(
                        "SELECT agent_id, round_id, vote FROM agent_votes"
                        " WHERE decision_id=?", (decision_id,)).fetchall()
                    if sorted((a, r, v) for a, r, v in stored) != sorted(canon_votes):
                        raise LedgerConflict()
                    return decision_id  # replay idêntico: nem voto novo entra
                self.conn.execute(
                    "INSERT INTO decision_snapshots"
                    " (decision_id, operation_id, scope_key, payload, payload_sha256,"
                    "  captured_ts, ingested_ts) VALUES(?,?,?,?,?,?,?)",
                    (decision_id, str(operation_id), scope_key, payload_json,
                     payload_hash, decided_ts, now))  # ingested = chegada real
                for v in votes:
                    agent_id = str(v.get("agent_id", ""))[:60]
                    round_id = int(v.get("round_id", 0))
                    event_id = _sha(f"vote:{decision_id}|{agent_id}|{round_id}")[:24]
                    self.conn.execute(
                        "INSERT INTO agent_votes"
                        " (event_id, decision_id, operation_id, agent_id, round_id,"
                        "  vote, captured_ts) VALUES(?,?,?,?,?,?,?)",
                        (event_id, decision_id, str(operation_id), agent_id, round_id,
                         json.dumps({k: v[k] for k in sorted(v) if k not in ("agent_id", "round_id")},
                                    ensure_ascii=False), now))
                self.conn.execute(
                    "INSERT OR IGNORE INTO memory_outbox(event_id, kind, payload, queued_ts)"
                    " VALUES(?,?,?,?)",
                    (_sha(f"outbox:dec:{decision_id}")[:24], "decision_captured",
                     json.dumps({"decision_id": decision_id,
                                 "operation_id": str(operation_id)}), now))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return decision_id

    # --- outcome verificado: só evidência de contrato DEMO confirmado ---

    def record_verified_outcome(self, *, account_id, contract_id: int, event_kind: str,
                                payload: dict, captured_ts: int | None = None) -> str:
        """Append de outcome confirmado pela corretora. Replay IDÊNTICO de
        QUALQUER revisão devolve o event_id original (retry atrasado de uma
        versão antiga NÃO cria revisão revertendo a última verdade); correção
        real = revisão nova com payload divergente. Nunca sobrescreve."""
        if type(contract_id) is not int:
            raise ValueError("contract_id deve ser int")
        _reject_sensitive(payload)
        pseudonym = self._pseudonym(account_id)
        captured_ts = int(captured_ts if captured_ts is not None else self.clock())
        ingested_ts = int(self.clock())  # known_at REAL: nunca backdatado
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                  separators=(",", ":"))
        try:
            with self._atomic():
                rows = self.conn.execute(
                    "SELECT event_id, revision, payload FROM verified_outcomes"
                    " WHERE account_pseudonym=? AND contract_id=? AND event_kind=?",
                    (pseudonym, contract_id, str(event_kind))).fetchall()
                for r in rows:
                    if r[2] == payload_json:
                        return r[0]  # replay idêntico de QUALQUER revisão
                revision = max((int(r[1]) for r in rows), default=0) + 1
                event_id = _sha(f"out:{pseudonym}|{contract_id}|{event_kind}|{revision}")[:24]
                self.conn.execute(
                    "INSERT INTO verified_outcomes(event_id, account_pseudonym,"
                    " contract_id, event_kind, revision, payload, captured_ts,"
                    " ingested_ts) VALUES(?,?,?,?,?,?,?,?)",
                    (event_id, pseudonym, contract_id, str(event_kind), revision,
                     payload_json, captured_ts, ingested_ts))
                self.conn.execute(
                    "INSERT OR IGNORE INTO memory_outbox(event_id, kind, payload, queued_ts)"
                    " VALUES(?,?,?,?)",
                    (_sha(f"outbox:out:{event_id}")[:24], "outcome_verified",
                     json.dumps({"event_id": event_id, "contract_id": contract_id}),
                     captured_ts))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return event_id

    # --- correção por revisão vinculada, nunca sobrescrita ---

    def record_correction(self, *, corrects_event_id: str, operation_id: str,
                          kind: str, payload: dict) -> str:
        _reject_sensitive(payload)
        event_id = _sha(f"corr:{corrects_event_id}|{_sha(json.dumps(payload, sort_keys=True, default=str))}")[:24]
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                  separators=(",", ":"))
        try:
            with self._atomic():
                self.conn.execute(
                    "INSERT OR IGNORE INTO trade_events(event_id, operation_id, kind,"
                    " payload, payload_sha256, corrects_event_id, captured_ts)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (event_id, str(operation_id), str(kind), payload_json,
                     _sha(payload_json), str(corrects_event_id), int(self.clock())))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return event_id

    # --- outbox: dreno idempotente, replay após crash ---

    def process_outbox(self, handler, *, limit: int = 20) -> list[str]:
        """Claim/handler/ack TRANSACIONAL: para cada evento pendente (batch
        limitado) roda handler(kind, payload) e marca processed_ts na mesma
        transação. Exceção do handler desfaz o lote inteiro (nada marcado,
        replay seguro). Handlers devem ser idempotentes (INSERT OR IGNORE)."""
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("bounded outbox batch required")
        try:
            now = int(self.clock())
            with self._atomic():
                # SELECT DENTRO do lock de escrita: outra conexão não pode
                # ter processado entre a leitura e o ack (handler DB-only na
                # mesma transação; revalidação pelo processed_ts IS NULL)
                rows = self.conn.execute(
                    "SELECT event_id, kind, payload FROM memory_outbox"
                    " WHERE processed_ts IS NULL ORDER BY queued_ts LIMIT ?",
                    (limit,)).fetchall()
                for event_id, kind, payload in rows:
                    handler(kind, json.loads(payload))
                    self.conn.execute(
                        "UPDATE memory_outbox SET processed_ts=?"
                        " WHERE event_id=? AND processed_ts IS NULL", (now, event_id))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return [r[0] for r in rows]

    def drain_outbox(self, *, limit: int = 20) -> list[str]:
        """Somente marca processados os eventos que NÃO têm consumidor fora do
        ledger (ex.: trilhas internas). Para eventos com trabalho real, use
        process_outbox(handler). Idempotente; batch limitado."""
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("bounded outbox batch required")
        try:
            now = int(self.clock())
            with self._atomic():
                rows = self.conn.execute(
                    "SELECT event_id FROM memory_outbox WHERE processed_ts IS NULL"
                    " ORDER BY queued_ts LIMIT ?", (limit,)).fetchall()
                for (event_id,) in rows:
                    self.conn.execute(
                        "UPDATE memory_outbox SET processed_ts=?"
                        " WHERE event_id=? AND processed_ts IS NULL", (now, event_id))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return [r[0] for r in rows]

    def link_operation_outcome(self, *, operation_id: str, payload: dict,
                               captured_ts: int | None = None) -> str:
        """Outcome factual ligado à operação (trade_events operation_outcome).
        Idempotente por conteúdo; NUNCA sobrescreve — correção é evento novo.
        epoch_close é DADO no payload; a chegada (ingested_ts) é o clock real
        do host — NUNCA backdated com o fechamento do contrato."""
        if not isinstance(payload, dict):
            raise ValueError("payload deve ser dict")
        _reject_sensitive(payload)
        captured = int(captured_ts if captured_ts is not None else self.clock())
        ingested = int(self.clock())
        body = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
        event_id = _sha(f"opout:{operation_id}|{_sha(body)}")[:24]
        try:
            with self._atomic():
                self.conn.execute(
                    "INSERT OR IGNORE INTO trade_events(event_id, operation_id,"
                    " kind, payload, payload_sha256, captured_ts, ingested_ts)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (event_id, str(operation_id), "operation_outcome", body,
                     _sha(body), captured, ingested))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return event_id

    def record_retrieval_receipt(self, *, decision_id: str, role: str,
                                 receipt: dict) -> str:
        """Recibo de retrieval P2: IDs, filtros, ranking, omissões, cobertura,
        hash e orçamento de cada pacote entregue a um papel. Idempotente."""
        _reject_sensitive(receipt)
        body = json.dumps(receipt, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
        receipt_id = _sha(f"receipt:{decision_id}|{role}|{_sha(body)}")[:24]
        try:
            with self._atomic():
                self.conn.execute(
                    "INSERT OR IGNORE INTO retrieval_receipts"
                    " (receipt_id, decision_id, role, receipt, created_ts)"
                    " VALUES(?,?,?,?,?)",
                    (receipt_id, str(decision_id), str(role)[:60], body,
                     int(self.clock())))
        except sqlite3.OperationalError:
            raise self._unavailable("memory_write_failed")
        return receipt_id

    # --- leitura ---

    def get_snapshot(self, decision_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT payload FROM decision_snapshots WHERE decision_id=?",
            (decision_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def votes_of(self, decision_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT agent_id, round_id, vote FROM agent_votes WHERE decision_id=?"
            " ORDER BY agent_id, round_id", (decision_id,)).fetchall()
        return [dict(agent_id=a, round_id=r, **json.loads(v)) for a, r, v in rows]

    def stats(self) -> dict:
        out = {}
        for table in ("decision_snapshots", "agent_votes", "trade_events",
                      "verified_outcomes", "memory_outbox", "memory_derivations",
                      "retrieval_receipts"):
            out[table] = self.conn.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        out["outbox_pending"] = self.conn.execute(
            "SELECT COUNT(*) FROM memory_outbox WHERE processed_ts IS NULL").fetchone()[0]
        return out
