"""Execução e reconciliação de contratos exclusivamente na conta demo."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import os
import sqlite3
import time
from pathlib import Path
from decimal import Decimal, InvalidOperation

from engine.agents.memory_ledger import local_account_key
from engine.agents.scoreboard import Scoreboard
from engine.data.deriv_client import DerivError
from engine.models import Decision, Order, Regime, Result, SignalSet
from engine.ops.demo_guard import (RealModeBlocked, assert_demo_environment,
                                   assert_demo_loginid, demo_account_ref)

# ---- Intenção de compra gravada ANTES do buy (reserva atômica) ------------
# Tabela e índice: DDL em engine/storage/schema_intents.sql (CREATE IF NOT
# EXISTS; connect() reaplica o schema, então bancos v1 ganham a tabela).
# O executor NÃO faz DDL: se a tabela faltar, recusa (fail-closed).
#
# CONEXÃO DEDICADA: toda escrita de intenção/ordem/resultado usa uma conexão
# própria em modo autocommit (isolation_level=None) com BEGIN IMMEDIATE
# explícito, aberta por open_intent_conn(). Nada depende de a conexão do
# chamador estar ociosa depois de um await. Se alguém mantiver lock de
# escrita, o BEGIN falha por busy_timeout e NADA é comprado (fail-closed).
# Exige DB em arquivo (não :memory:). pending_intents() só faz SELECT.
#
# A reserva é o próprio INSERT da intenção, com índice único PARCIAL: no
# máximo UMA intenção ativa por escopo (conta DEMO verificada + ambiente, ou
# fixture explícita). Estados terminais: settled, resolved_no_buy. 'bought'
# continua ATIVO até a ordem liquidar. Sem sessão DEMO verificada nem fixture
# explícita, execute() recusa antes de qualquer chamada ao broker.
# Idempotência é LOCAL (por decisão); nada afirmo sobre idempotência da Deriv.
TERMINAL_STATES = ("settled", "resolved_no_buy")
ORDER_STATUSES = ("open", "won", "lost", "sold")
MAX_ABS_PROFIT = Decimal("1000000000")


class UnresolvedIntent(RuntimeError):
    """Há intenção ativa (sem desfecho) no escopo: nenhuma nova compra."""


class SettlementConflict(RuntimeError):
    """Liquidação sem vínculo conta+intenção+ordem, ou com evidência que
    conflita com a já gravada: nada é escrito."""


def _dec(v):
    """Decimal finito de int/float/str numérico; bool/NaN/inf/lixo = None."""
    try:
        if type(v) is float:
            d = Decimal(repr(v))
        elif type(v) is int:
            d = Decimal(v)
        elif type(v) is str and v.strip() == v and v and v.isascii():
            d = Decimal(v)
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


class UnverifiedSession(RuntimeError):
    """Sem sessão DEMO verificada nem fixture explícita: buy recusado."""


def open_intent_conn(db_path: str, busy_timeout_ms: int = 5000) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    return conn


def _db_path(conn) -> str:
    row = conn.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        raise RuntimeError("banco em arquivo obrigatório (nada de :memory:)")
    return row[2]


@contextlib.contextmanager
def _tx(ic):
    """BEGIN IMMEDIATE ... COMMIT em conexão autocommit. Se já houver transação
    nela, recusa SEM rollback (não é nossa)."""
    if ic.isolation_level is not None:
        raise RuntimeError("conexão de intenção deve ser autocommit (open_intent_conn)")
    if ic.in_transaction:
        raise RuntimeError("conexão de intenção já em transação; recusado")
    ic.execute("BEGIN IMMEDIATE")
    try:
        yield ic
        ic.execute("COMMIT")
    except BaseException:
        if ic.in_transaction:
            ic.execute("ROLLBACK")
        raise


def slot_intent_key(scope, signal_epoch, duration_s, decision_id=None):
    """Candle fix 1.1.0 (ordem do dono 13:35:04 + 13:49:28): chave
    idempotente POR SLOT = f'{scope}:slot:{slot_open}'. O scope JA
    identifica o par (pair_scopes: symbol -> scope, ex.
    'ref:forex:frxEURUSD'), entao par + slot = scope + slot_open, onde
    slot_open e a fronteira de abertura do slot do contrato (o epoch do
    sinal pertence ao slot que ABRE na proxima fronteira de duration_s;
    sinal exatamente na fronteira pertence ao slot que abre nela).
    Deterministica por (par, slot): um restart no meio do slot recria a
    MESMA chave e o INSERT puro da reserva deixa passar so 1 — nem
    perde nem duplica. signal_epoch/duration_s vem da propria decision
    (signals.epoch, decisions.duration_s), nunca do relogio."""
    if type(scope) is not str or not scope:
        raise ValueError('invalid_slot_key_part')
    if (type(signal_epoch) is not int or isinstance(signal_epoch, bool)
            or type(duration_s) is not int or isinstance(duration_s, bool)
            or signal_epoch <= 0 or duration_s <= 0):
        raise ValueError('invalid_slot_key_part')
    slot_open = -((-signal_epoch) // duration_s) * duration_s
    # Sem cadencia 1/par/slot: cada decisao tem chave propria;
    # a mesma decisao repetida segue idempotente/bloqueada.
    if decision_id is not None:
        if type(decision_id) is not int or isinstance(decision_id, bool) or decision_id <= 0:
            raise ValueError('invalid_slot_key_part')
        return f'{scope}:slot:{slot_open}:dec:{decision_id}'
    return f'{scope}:slot:{slot_open}'


INTENT_SCHEMA_VERSION = "F16v6"
# DDL ESPERADO (texto exato, normalizado na comparação). schema.sql contém o
# mesmo texto (com IF NOT EXISTS) e um teste confere que não divergiram.
INTENT_TABLE_SQL = """CREATE TABLE order_intents (
    idempotency_key TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    decision_id     INTEGER NOT NULL,
    proposal_id     TEXT NOT NULL,
    ask_price       REAL NOT NULL,
    created_ms      INTEGER NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('intent', 'unknown',
        'bought_unrecorded', 'bought', 'settled', 'resolved_no_buy')),
    contract_id     INTEGER,
    order_id        INTEGER,
    settle_profit   TEXT,
    settle_status   TEXT,
    settle_epoch    INTEGER,
    settle_digest   TEXT
)"""
# Empilhar no mesmo par (mesma direcao) e permitido: o indice antigo
# UNIQUE one_active_intent_per_scope vira indice comum de consulta.
INTENT_INDEX_SQL = ("CREATE INDEX active_intents_per_scope ON order_intents (scope)"
                    " WHERE state NOT IN ('settled', 'resolved_no_buy')")
_ALL_STATES = ("intent", "unknown", "bought_unrecorded", "bought", "settled",
               "resolved_no_buy")


_SCHEMA_FILE = Path(__file__).resolve().parents[1] / "storage" / "schema_intents.sql"


def install_intent_schema(conn) -> None:
    """PARTIDA (uma vez, conexão ociosa): aplica schema_intents.sql (CREATE IF NOT
    EXISTS). Não é chamado por execute(): o executor só verifica. executescript
    commita, por isso recusa conexão com transação aberta."""
    if conn.in_transaction:
        raise RuntimeError("conexão com transação aberta; recusado")
    # Migracao F16v6: remove o UNIQUE antigo (1 ativa por par).
    conn.execute("DROP INDEX IF EXISTS one_active_intent_per_scope")
    conn.executescript(_SCHEMA_FILE.read_text(encoding="utf-8"))


def _norm_sql(sql) -> str:
    return "".join(str(sql or "").lower().split()).replace("ifnotexists", "")


def require_intent_schema(conn) -> None:
    """Compara o DDL gravado no banco com o esperado (normalizado, EXATO) e
    recusa objetos extras (gatilhos, outros índices). Só leitura. O
    comportamento é provado à parte por probe_intent_schema.
    Delta 52/53: tolera, INDIVIDUALMENTE, os 3 gatilhos guard de order_intents (nome + SQL exatos, definidos em
    buy_latch). É whitelist de COMPATIBILIDADE: aceita 0, 1, 2 ou 3 deles e NÃO valida o protocolo BL/BS (isso é
    buy_latch.read_inflight, usado pela BuyPort). Gatilho alterado ou desconhecido continua sendo recusado."""
    bad = RuntimeError("schema de order_intents ausente ou incompatível "
                       f"(esperado {INTENT_SCHEMA_VERSION}); aplique install_intent_schema")
    rows = conn.execute("SELECT type, name, sql FROM sqlite_master"
                        " WHERE tbl_name = 'order_intents'").fetchall()
    tables = [r for r in rows if r[0] == "table"]
    idx = {r[1]: r[2] for r in rows if r[0] == "index"}
    from engine.execution.buy_latch import INTENT_GUARD_TRIGGERS      # delta 52: unicos gatilhos tolerados (nome + SQL EXATOS)
    others = [r for r in rows if r[0] not in ("table", "index")
              and not (r[0] == "trigger" and r[1] in INTENT_GUARD_TRIGGERS
                       and _norm_sql(r[2]) == _norm_sql(INTENT_GUARD_TRIGGERS[r[1]]))]
    if len(tables) != 1 or others:
        raise bad
    if _norm_sql(tables[0][2]) != _norm_sql(INTENT_TABLE_SQL):
        raise bad
    named = {k: v for k, v in idx.items() if not k.startswith("sqlite_autoindex_")}
    if set(named) != {"active_intents_per_scope"} or \
            _norm_sql(named["active_intents_per_scope"]) != _norm_sql(INTENT_INDEX_SQL):
        raise bad


def probe_intent_schema(ic) -> None:
    """PROVA POR INSERÇÃO (tudo revertido): os seis estados valem, estado
    estranho é recusado, duas intenções ATIVAS no mesmo escopo empilham
    (mesma direcao) e terminais repetidos são aceitos. Exige conexão
    dedicada autocommit."""
    bad = RuntimeError("probe de order_intents falhou: restrições não se comportam "
                       "como o esperado")
    if ic.isolation_level is not None or ic.in_transaction:
        raise RuntimeError("probe exige conexão autocommit ociosa")
    ins = ("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id,"
           " ask_price, created_ms, state) VALUES (?, ?, 0, 'p', 1, 0, ?)")
    ic.execute("BEGIN IMMEDIATE")
    try:
        n = 0
        for st in _ALL_STATES:  # cada estado válido entra (escopo próprio)
            n += 1
            ic.execute(ins, (f"__probe__{n}", f"__probe_scope__{n}", st))
        for st in ("settled", "resolved_no_buy", "settled"):  # terminais repetem
            n += 1
            ic.execute(ins, (f"__probe__{n}", "__probe_term__", st))
        ic.execute(ins, ("__probe__a", "__probe_act__", "intent"))
        try:
            ic.execute(ins, ("__probe__b", "__probe_act__", "bought"))
            ic.execute(ins, ("__probe__c", "__probe_act__", "unknown"))
        except sqlite3.IntegrityError:
            raise bad from None
        for key, st in (("__probe__d", "weird"), ("__probe__e", "")):
            try:
                ic.execute(ins, (key, "__probe_act__", st))
            except sqlite3.IntegrityError:
                continue
            raise bad
        try:  # estado inválido em escopo livre também precisa falhar
            ic.execute(ins, ("__probe__f", "__probe_free__", "weird"))
        except sqlite3.IntegrityError:
            pass
        else:
            raise bad
        try:  # PK duplicada
            ic.execute(ins, ("__probe__a", "__probe_other__", "settled"))
        except sqlite3.IntegrityError:
            pass
        else:
            raise bad
    finally:
        ic.execute("ROLLBACK")


def scope_for(session_ctx: dict | None) -> str:
    """Escopo conta+ambiente: hash do loginid VRTC validado (nunca cru) ou
    'fixture'. Sem contexto verificado não há escopo: UnverifiedSession."""
    if not session_ctx:
        raise UnverifiedSession("sessão DEMO não verificada")
    if session_ctx.get("origin") == "synthetic_fixture":
        return "fixture"
    if session_ctx.get("origin") != "deriv_demo_broker":
        raise UnverifiedSession("origem de sessão desconhecida")
    raw = f"{session_ctx['environment']}:{session_ctx['loginid']}".encode()
    return "demo:" + hashlib.sha256(raw).hexdigest()[:16]


def pending_intents(conn, scope: str | None = None) -> list[dict]:
    """Intenções ativas (só SELECT; sem commit/rollback/DDL). Tabela ausente
    = nenhuma intenção gravada."""
    q = ("SELECT idempotency_key, scope, decision_id, proposal_id, state, contract_id"
         " FROM order_intents WHERE state NOT IN (?, ?)")
    args = list(TERMINAL_STATES)
    if scope is not None:
        q += " AND scope = ?"
        args.append(scope)
    try:
        cur = conn.execute(q + " ORDER BY created_ms", args)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _journal(conn, kind: str, payload: dict) -> None:
    """Journal SEM commit (entra na transação corrente)."""
    conn.execute("INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                 (time.time_ns() // 1_000_000, kind,
                  json.dumps(payload, ensure_ascii=False)))


def _pos_int(v, hi=None) -> bool:
    return type(v) is int and v > 0 and (hi is None or v <= hi)


def _evidence(v) -> str:
    if type(v) is not str or not v.strip() or len(v) > 200:
        raise ValueError("evidence obrigatória (texto curto: de onde veio a conferência)")
    return v.strip()


# FERRAMENTAS ADMINISTRATIVAS: o executor NÃO verifica broker, sessão nem conta
# nos argumentos abaixo. Quem chama (humano) afirma; a afirmação fica no
# journal como 'operator_evidence' não verificada. Não autorizam nada.
def bind_legacy_order(ic, order_id: int, *, scope: str, evidence: str) -> None:
    """ADMIN/humano: vincula uma ordem 'open' pré-existente (sem intenção) a uma
    intenção 'bought' no escopo informado, para poder liquidar. O executor NÃO
    verifica a conta nem o broker: a afirmação fica no journal (verified:false)."""
    ev = _evidence(evidence)
    if not _pos_int(order_id) or type(scope) is not str or not scope:
        raise ValueError("order_id/scope inválidos")
    with _tx(ic):
        row = ic.execute("SELECT decision_id, contract_id, status FROM orders WHERE id = ?",
                         (order_id,)).fetchone()
        if row is None or row[2] != "open" or not _pos_int(row[1]):
            raise ValueError("ordem inexistente, não aberta ou sem contract_id")
        if ic.execute("SELECT 1 FROM order_intents WHERE contract_id = ? OR order_id = ?",
                      (row[1], order_id)).fetchone():
            raise ValueError("ordem já vinculada a uma intenção")
        ic.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id,"
            " ask_price, created_ms, state, contract_id, order_id)"
            " VALUES (?, ?, ?, 'legacy', 0, ?, 'bought', ?, ?)",
            (f"{scope}:legacy:{order_id}", scope, row[0], time.time_ns() // 1_000_000,
             row[1], order_id))
        _journal(ic, "legacy_order_bound", {"order_id": order_id, "scope": scope,
                                            "operator_evidence": ev, "verified": False})


def resolve_intent_no_buy(ic, key: str, *, evidence: str) -> None:
    """ADMIN/humano: afirma que nenhum contrato foi aberto no broker."""
    ev = _evidence(evidence)
    with _tx(ic):
        cur = ic.execute(
            "UPDATE order_intents SET state = 'resolved_no_buy'"
            " WHERE idempotency_key = ? AND state IN ('intent', 'unknown')", (key,))
        if cur.rowcount != 1:
            raise ValueError("intenção não encontrada, já resolvida ou com contrato")
        _journal(ic, "intent_resolved_no_buy",
                 {"key": key, "operator_evidence": ev, "verified": False})


def _adopt_evaluation_scope(ic, decision_id, duration_s):
    """Escopo de avaliação da adoção admin, montado SÓ de dados do banco
    (decisions->signals). Sem a linha da decisão: None (o payload sai sem o
    escopo e os placares com escopo pulam o contrato - fail-closed, nada
    fabricado)."""
    row = ic.execute(
        "SELECT s.symbol FROM decisions d JOIN signals s ON s.id = d.signal_id"
        " WHERE d.id = ?", (decision_id,)).fetchone()
    if row is None or not row[0]:
        return None
    symbol = row[0]
    return {"broker": "deriv",
            "asset_class": "forex" if symbol.startswith("frx") else "synthetic_index",
            "product": "options", "contract_family": "rise_fall",
            "environment": "demo", "symbol": symbol,
            "duration_s": int(duration_s)}


def resolve_intent_adopt(ic, key: str, *, contract_id: int, buy_price: float,
                         epoch_open: int, duration_s: int, status: str = "open",
                         evidence: str, settle_profit=None,
                         settle_epoch=None) -> None:
    """ADMIN/humano: adota um contrato que o chamador afirma ter reconciliado.
    Insere orders + atualiza intenção + journal numa transação. Se a intenção
    já guarda um contract_id (bought_unrecorded), o informado TEM de ser o
    mesmo. status terminal fecha a intenção; 'open' mantém ativa.
    Status terminal EXIGE settle_profit (lucro real informado pelo operador,
    nunca fabricado nem 0 por omissão) e grava
    settle_profit/settle_epoch/settle_digest na intenção + o journal 'result'
    (mesma forma do caminho normal) que alimenta o placar - sem eles a adoção
    fechava a intenção sem resultado e o voto do trade ficava fora da janela
    do scoreboard (ressalva registrada na ocorrência de 01/12). 'open' não
    aceita settle_profit/settle_epoch."""
    ev = _evidence(evidence)
    if not (_pos_int(contract_id) and _pos_int(epoch_open)
            and _pos_int(duration_s, 86400) and status in ORDER_STATUSES
            and type(buy_price) in (int, float) and math.isfinite(buy_price)
            and buy_price > 0):
        raise ValueError("dados do contrato inválidos")
    terminal = status in ("won", "lost", "sold")
    profit_d = None
    if terminal:
        if settle_profit is None or type(settle_profit) is bool:
            raise ValueError("settle_profit obrigatório para status terminal")
        try:
            profit_d = Decimal(str(settle_profit))
        except (InvalidOperation, ValueError):
            raise ValueError("settle_profit inválido") from None
        if not profit_d.is_finite() or abs(profit_d) > MAX_ABS_PROFIT:
            raise ValueError("settle_profit fora da faixa")
        if settle_epoch is None:
            settle_epoch = epoch_open + duration_s
        if not _pos_int(settle_epoch):
            raise ValueError("settle_epoch inválido")
    elif settle_profit is not None or settle_epoch is not None:
        raise ValueError("status 'open' não aceita settle_profit/settle_epoch")
    with _tx(ic):
        row = ic.execute(
            "SELECT decision_id, contract_id FROM order_intents"
            " WHERE idempotency_key = ?"
            " AND state IN ('intent', 'unknown', 'bought_unrecorded')", (key,)).fetchone()
        if row is None:
            raise ValueError("intenção não encontrada ou não adotável")
        if row[1] is not None and row[1] != contract_id:
            raise ValueError("contract_id difere do salvo na intenção")
        if ic.execute("SELECT 1 FROM orders WHERE contract_id = ?",
                      (contract_id,)).fetchone() or ic.execute(
                "SELECT 1 FROM order_intents WHERE contract_id = ?"
                " AND idempotency_key != ?", (contract_id, key)).fetchone():
            raise ValueError("contract_id já registrado")
        cur = ic.execute(
            "INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open,"
            " duration_s, status) VALUES (?, ?, ?, ?, ?, ?)",
            (row[0], contract_id, float(buy_price), epoch_open, duration_s, status))
        ic.execute("UPDATE order_intents SET state = ?, contract_id = ?, order_id = ?,"
                   " settle_status = ? WHERE idempotency_key = ?",
                   ("bought" if status == "open" else "settled",
                    contract_id, cur.lastrowid,
                    None if status == "open" else status, key))
        if terminal:
            profit_str = format(profit_d.normalize(), "f")
            digest = hashlib.sha256(
                ("operator_adopt|%s|%s|%s|%s|%s"
                 % (key, contract_id, status, profit_str, settle_epoch)).encode()
            ).hexdigest()
            ic.execute("UPDATE order_intents SET settle_profit = ?,"
                       " settle_epoch = ?, settle_digest = ?"
                       " WHERE idempotency_key = ?",
                       (profit_str, settle_epoch, digest, key))
        _journal(ic, "intent_adopted", {"key": key, "contract_id": contract_id,
                                        "status": status, "operator_evidence": ev,
                                        "verified": False})
        if terminal:
            payload = {"key": key, "contract_id": contract_id,
                       "won": status == "won", "status": status,
                       "profit": profit_str, "settle_epoch": settle_epoch,
                       "settle_digest": digest, "source": "operator_adopt",
                       "operator_evidence": ev, "verified": False}
            escopo = _adopt_evaluation_scope(ic, row[0], duration_s)
            if escopo is not None:
                payload["evaluation_scope"] = escopo
            _journal(ic, "result", payload)


class Executor:
    supports_pre_buy_guard = True  # GuardedExecutor/orquestrador rechecando STOP antes do buy

    def __init__(self, client, conn=None, scoreboard: Scoreboard | None = None,
                 intent_conn=None, *, forex_settlement_context=None) -> None:
        self.client = client
        self.conn = conn
        self.scoreboard = scoreboard or (Scoreboard(conn) if conn is not None else None)
        self._intent_conn = intent_conn
        self._owns_ic = False
        self._ic_checked = False
        self._schema_probed = False
        self.forex_settlement_context = forex_settlement_context
        self._execute_lock = asyncio.Lock()

    def _ic(self):
        """Conexão dedicada (autocommit) às escritas de intenção/ordem/resultado.
        Se injetada, confirma que aponta para o MESMO arquivo de banco do conn."""
        if self._intent_conn is None:
            self._intent_conn = open_intent_conn(_db_path(self.conn))
            self._owns_ic = True
        elif not self._ic_checked:
            a, b = _db_path(self.conn), _db_path(self._intent_conn)
            if os.path.realpath(a) != os.path.realpath(b) or not os.path.samefile(a, b):
                raise RuntimeError("intent_conn aponta para outro banco")
            self._ic_checked = True
        return self._intent_conn

    def _check_schema(self, ic) -> None:
        require_intent_schema(ic)  # a cada uso (barato)
        if not self._schema_probed:
            probe_intent_schema(ic)  # prova por inserção uma vez por executor
            self._schema_probed = True

    def close(self) -> None:
        """Fecha a conexão dedicada que o executor abriu (a injetada é do
        chamador e não é fechada aqui)."""
        ic, self._intent_conn = self._intent_conn, None
        if ic is not None and self._owns_ic:
            ic.close()
        self._owns_ic = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _session_context(self) -> dict | None:
        """Proveniência da sessão lida do ADAPTER, nunca de parâmetro
        injetável: o guarda demo (fronteira fail-closed) emite
        session_provenance só após validar ambiente+loginid; client fixture
        declara origem sintética explícita; qualquer outro client não tem
        contexto e o resultado NÃO alimenta a memória verificada."""
        prov = getattr(self.client, "session_provenance", None)
        if isinstance(prov, dict) and prov.get("origin") == "deriv_demo_broker":
            try:
                env = assert_demo_environment(prov.get("environment"))
                lid = assert_demo_loginid(prov.get("loginid"))
            except RealModeBlocked:
                return None  # proveniência adulterada não vale
            return {"origin": "deriv_demo_broker", "environment": env,
                    "loginid": lid}
        if getattr(self.client, "fixture_only", False) is True:
            return {"origin": "synthetic_fixture"}
        return None

    def _evaluation_scope(self, order: Order, environment: str) -> dict:
        """Escopo de avaliação montado da decisão + ambiente da sessão
        VERIFICADA pelo guarda (só chamado para origem broker autenticada)."""
        symbol = order.decision.candidate.signal.symbol
        asset_class = "forex" if symbol.startswith("frx") else "synthetic_index"
        return {"broker": "deriv", "asset_class": asset_class,
                "product": "options", "contract_family": "rise_fall",
                "environment": environment,
                "symbol": order.decision.candidate.signal.symbol,
                "duration_s": int(order.duration_s or 0)}

    def _decision_id(self, decision: Decision) -> int:
        if self.conn is None:
            raise RuntimeError("conexão SQLite obrigatória para registrar ordens")
        row = self.conn.execute(
            """SELECT d.id FROM decisions d JOIN signals s ON s.id = d.signal_id
               WHERE s.symbol = ? AND s.epoch = ? AND d.direction = ?
                 AND d.duration_s = ? ORDER BY d.id DESC LIMIT 1""",
            (decision.candidate.signal.symbol, decision.candidate.signal.epoch,
             decision.candidate.direction.value, decision.candidate.duration_s),
        ).fetchone()
        if row is None:
            raise RuntimeError("decisão não encontrada no banco; ordem não enviada")
        return int(row[0])

    def _log(self, kind: str, payload: dict) -> None:
        """Journal pela conexão DEDICADA (não commita trabalho do chamador).
        Diagnósticos de erro são melhor esforço (nunca mascaram a exceção
        original); os demais falham alto."""
        if self.conn is None:
            return
        try:
            ic = self._ic()
            with _tx(ic):
                _journal(ic, kind, payload)
        except Exception:
            if kind not in ("error", "forget_failed"):
                raise

    def _scope_for_symbol(self, symbol):
        base=scope_for(self._session_context())
        if not symbol.startswith('frx'):return base
        ctx=self.forex_settlement_context
        pairs=('frxEURUSD','frxGBPUSD','frxUSDJPY')
        if (symbol not in pairs or type(ctx) is not dict
                or set(ctx)!={'risk','control_session_id','pair_scopes','session_start_ms'}
                or type(ctx['pair_scopes']) is not dict
                or ctx['pair_scopes']!={p:base+':forex:'+p for p in pairs}):
            raise ValueError('forex_settlement_context_pair_scope_required')
        from engine.risk.forex_streak import _key,_time
        _key(ctx['control_session_id'],'control_session_id');_time(ctx['session_start_ms'],'session_start_ms')
        return ctx['pair_scopes'][symbol]

    async def execute(self, decision: Decision, pre_buy_guard=None) -> Order:
        # Empilhar serializa por executor: a segunda compra espera a
        # primeira sair de intent ambigua para bought, sem bloquear.
        async with self._execute_lock:
            return await self._execute_locked(decision, pre_buy_guard)

    async def _execute_locked(self, decision: Decision, pre_buy_guard=None) -> Order:
        """Obtém proposta, compra uma vez e persiste os dados retornados pela Deriv."""
        if not decision.approved:
            raise ValueError("somente decisões aprovadas podem ser executadas")
        if self.conn is None:
            raise RuntimeError("conexão SQLite obrigatória para registrar ordens")
        # fail-closed: só sessão DEMO verificada ou fixture explícita compra
        symbol=decision.candidate.signal.symbol
        forex=symbol.startswith('frx')
        scope = self._scope_for_symbol(symbol)
        if forex and (type(decision.stake) not in (int,float) or decision.stake!=1
                or type(decision.candidate.duration_s) is not int or decision.candidate.duration_s!=900):
            raise ValueError('forex_fixed_stake_duration_required')
        ic = self._ic()
        self._check_schema(ic)
        decision_id = self._decision_id(decision)
        candidate = decision.candidate
        proposal_response = await self.client.call({
            "proposal": 1,
            "amount": decision.stake,
            "basis": "stake",
            "contract_type": candidate.direction.value,
            "currency": "USD",
            "duration": candidate.duration_s // 60,
            "duration_unit": "m",
            "symbol": candidate.signal.symbol,
            "subscribe": 0,
        })
        proposal = proposal_response["proposal"]
        proposal_id = proposal["id"]
        ask_price = float(proposal["ask_price"])
        self._log("proposal", {"decision_id": decision_id, "proposal_id": proposal_id,
                               "ask_price": ask_price})
        # RESERVA ATÔMICA: o INSERT é a trava (índice único parcial por escopo +
        # PK por decisão). Sem await entre reserva e commit. Falhou (inclusive
        # por lock/busy) = nenhum buy é enviado.
        key = f"{scope}:decision:{decision_id}"
        try:
            if forex:
                if Decimal(str(ask_price))!=self.forex_settlement_context['risk'].forex_cfg.stake_usd:raise ValueError('forex_fixed_ask_required')
                ctx=self.forex_settlement_context;created_ms=time.time_ns()//1_000_000
                key=ctx['risk'].reserve_forex_intent(ic,pair_scopes=ctx['pair_scopes'],
                    session_start_ms=ctx['session_start_ms'],day_start_ms=created_ms//86_400_000*86_400_000,
                    symbol=symbol,decision_id=decision_id,proposal_id=proposal_id,
                    created_ms=created_ms,control_session_id=ctx['control_session_id'])
            else:
                # Buy ambiguo (intent/unknown) no escopo bloqueia
                # recompra; bought empilha na mesma direcao.
                if ic.execute(
                        "SELECT 1 FROM order_intents WHERE scope=?"
                        " AND state IN ('intent','unknown','bought_unrecorded')",
                        (scope,)).fetchone():
                    raise UnresolvedIntent(
                        "intencao ambigua ativa no escopo; buy nao enviado")
                with _tx(ic):
                    ic.execute(
                        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
                        " proposal_id, ask_price, created_ms, state)"
                        " VALUES (?, ?, ?, ?, ?, ?, 'intent')",
                        (key, scope, decision_id, str(proposal_id), ask_price,
                         time.time_ns() // 1_000_000))
        except sqlite3.IntegrityError:
            raise UnresolvedIntent("escopo com intenção ativa ou decisão já "
                                   "tentada; buy não enviado")
        if pre_buy_guard is not None:
            # STOP pode ter vencido durante o await da proposta: recheca de
            # forma sincrona imediatamente antes do buy. Recusou = nenhum
            # byte de buy saiu; a reserva vira resolved_no_buy (nunca
            # unknown, que travaria o escopo sem contrato).
            try:
                pre_buy_guard()
            except BaseException:
                try:
                    with _tx(ic):
                        ic.execute(
                            "UPDATE order_intents SET state = 'resolved_no_buy'"
                            " WHERE idempotency_key = ? AND state = 'intent'", (key,))
                except Exception as resolve_exc:
                    # intencao segue ativa (bloqueia): fail-closed, com rastro
                    self._log("error", {"step": "pre_buy_guard_resolve",
                                        "message": str(resolve_exc)})
                raise
        try:
            buy_response = await self.client.call({"buy": proposal_id, "price": ask_price})
        except BaseException as exc:
            self._mark_intent(key, "unknown")
            if not isinstance(exc, Exception) or isinstance(exc, asyncio.CancelledError):
                # Cancelamento/morte apos o envio e ambiguo igual a resposta
                # perdida: intent 'unknown' ativa bloqueia o escopo no restart.
                # Sem await novo aqui: nao ha portfolio a consultar cancelado.
                raise
            # Uma resposta perdida pode significar que a compra foi aceita. Nunca reenviar.
            try:
                portfolio = await self.client.call({"portfolio": 1})
                contracts = portfolio.get("portfolio", {}).get("contracts", [])
                self._log("error", {"step": "buy", "decision_id": decision_id,
                                     "message": str(exc), "portfolio_contract_ids": [
                                         item.get("contract_id") for item in contracts]})
            except Exception as portfolio_exc:
                self._log("error", {"step": "buy", "decision_id": decision_id,
                                     "message": str(exc), "portfolio_error": str(portfolio_exc)})
            raise
        # Resposta do buy e fronteira de orfa: o contrato pode existir no
        # broker mesmo com a resposta malformada. Parse estrito (bool nao e
        # contract_id, preco finito > 0, epoch inteiro > 0) e, em qualquer
        # falha, a intent fica ATIVA com o contract_id valido preservado
        # (bought_unrecorded) ou 'unknown' sem ele. Nunca reenviar o buy.
        buy = buy_response.get("buy") if isinstance(buy_response, dict) else None
        raw_cid = buy.get("contract_id") if isinstance(buy, dict) else None
        cid_ok = type(raw_cid) is int and raw_cid > 0
        price_d = _dec(buy.get("buy_price")) if isinstance(buy, dict) else None
        epoch_open = next((buy.get(f) for f in ("start_time", "purchase_time")
                           if isinstance(buy, dict)
                           and type(buy.get(f)) is int and buy.get(f) > 0), None)
        if not (cid_ok and price_d is not None and 0 < price_d <= MAX_ABS_PROFIT
                and epoch_open is not None):
            if cid_ok:
                self._mark_intent(key, "bought_unrecorded", raw_cid)
            else:
                self._mark_intent(key, "unknown")
            raise DerivError("BuyResponseInvalid",
                             "resposta do buy incompleta; intencao mantida ativa")
        contract_id, buy_price = raw_cid, float(price_d)
        order = Order(decision, contract_id, buy_price, epoch_open, candidate.duration_s)
        try:
            # UMA transação: orders + intenção 'bought' + journal, tudo ou nada.
            with _tx(ic):
                if ic.execute("SELECT 1 FROM orders WHERE contract_id = ?"
                              " AND status = 'open'", (contract_id,)).fetchone() \
                        or ic.execute(
                            "SELECT 1 FROM order_intents WHERE contract_id = ?"
                            " AND idempotency_key != ?"
                            " AND state NOT IN (?, ?)",
                            (contract_id, key, *TERMINAL_STATES)).fetchone():
                    # Replay de contrato ainda vivo: nao cria segunda linha
                    # para o mesmo contrato; intent vira 'unknown' abaixo.
                    raise SettlementConflict("contract_id vivo ja registrado; ordem nao duplicada")
                cur = ic.execute(
                    "INSERT INTO orders (decision_id, contract_id, buy_price,"
                    " epoch_open, duration_s, status) VALUES (?, ?, ?, ?, ?, 'open')",
                    (decision_id, contract_id, buy_price, epoch_open,
                     candidate.duration_s))
                ic.execute(
                    "UPDATE order_intents SET state = 'bought', contract_id = ?,"
                    " order_id = ? WHERE idempotency_key = ?",
                    (contract_id, cur.lastrowid, key))
                _journal(ic, "order", {
                    "decision_id": decision_id, "contract_id": contract_id,
                    "buy_price": buy_price, "epoch_open": epoch_open,
                    "duration_s": candidate.duration_s})
        except SettlementConflict:
            self._mark_intent(key, "unknown")
            raise
        except BaseException:
            # Buy aceito, gravação falhou: guarda contract_id se der e bloqueia.
            self._mark_intent(key, "bought_unrecorded", contract_id)
            raise
        return order

    def _mark_intent(self, key: str, state: str, contract_id: int | None = None) -> None:
        """Melhor esforço. Se falhar, a intenção continua 'intent' (ativa, bloqueia)."""
        try:
            ic = self._ic()
            with _tx(ic):
                ic.execute(
                    "UPDATE order_intents SET state = ?,"
                    " contract_id = COALESCE(?, contract_id) WHERE idempotency_key = ?",
                    (state, contract_id, key))
        except Exception:
            pass

    async def wait_result(self, order: Order, *, deadline_s: float | None = None) -> Result:
        """UMA assinatura por contract_id, consumida até o terminal, forget UMA
        vez. Contrato terminal sem profit é indisponível: NUNCA profit 0
        inventado. Disconnect/erro não reassina nem repete buy. Deadline
        absoluto bounded (padrão: duração do contrato + 120s de graça) —
        nenhum wait_result fica pendurado para sempre."""
        # Forex settlement controls are explicit; no fallback to account scope.
        symbol = order.decision.candidate.signal.symbol
        forex = symbol.startswith('frx')
        forex_ctx = self.forex_settlement_context
        expected_scope=self._scope_for_symbol(symbol)
        if order.contract_id is None:
            raise ValueError("ordem sem contract_id")
        if deadline_s is None:
            deadline_s = float(order.duration_s or 0) + 120.0
        if (type(deadline_s) not in (int, float) or isinstance(deadline_s, bool)
                or not math.isfinite(deadline_s) or deadline_s <= 0
                or deadline_s > 7 * 86400):
            raise ValueError("deadline_s deve ser finito, positivo e limitado")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + deadline_s
        req_id, queue = await self.client.subscribe_channel({
            "proposal_open_contract": 1,
            "contract_id": order.contract_id,
            "subscribe": 1,
        })
        contract: dict = {}
        subscription_id = None
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise DerivError("ResultTimeout", "")
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    raise DerivError("ResultTimeout", "")
                if "error" in msg:
                    error = msg["error"]
                    raise DerivError(str(error.get("code", "")),
                                     str(error.get("message", "")))
                contract = msg.get("proposal_open_contract") or {}
                # Envelope real da Deriv: subscription.id no topo da mensagem,
                # NÃO dentro de proposal_open_contract.
                sub = msg.get("subscription")
                if isinstance(sub, dict) and sub.get("id") is not None:
                    subscription_id = sub["id"]
                if contract.get("is_sold") == 1 or contract.get("is_expired") == 1:
                    break
                # Suporta respostas terminais que sinalizam apenas status.
                if contract.get("status") in {"won", "lost", "sold"}:
                    break
        finally:
            self.client.drop_channel(req_id)
            if subscription_id is not None:
                try:
                    await self.client.forget_once(subscription_id)
                except Exception:
                    self._log("forget_failed", {"contract_id": order.contract_id})
        if "profit" not in contract:
            raise DerivError("MissingProfit",
                             "contrato terminal sem profit: indisponível, nunca 0")
        msg_cid = _dec(contract.get("contract_id"))
        if msg_cid is None:
            raise DerivError("MissingContractId", "mensagem sem contract_id válido")
        if msg_cid != Decimal(order.contract_id):
            raise DerivError("ContractMismatch", "contract_id da mensagem difere da ordem")
        profit_d = _dec(contract["profit"])
        # faixa de moeda e precisão: nada de 1e999 (vira inf em float) nem 1e-999
        if (profit_d is None or abs(profit_d) > MAX_ABS_PROFIT
                or (profit_d != 0 and profit_d.normalize().as_tuple().exponent < -8)):
            raise DerivError("InvalidProfit", "profit fora da faixa/precisão: indisponível")
        profit = float(profit_d)
        if not math.isfinite(profit):
            raise DerivError("InvalidProfit", "profit não finito: indisponível")
        # Evidencia terminal precisa contar a MESMA historia: status
        # won/lost/sold com is_sold/is_expired explicitamente nao-terminais,
        # ou sinal do profit contra o status, e conflito: nada e gravado e
        # a intencao segue 'bought' (escopo bloqueado, fail-closed).
        status_raw = contract.get("status")
        if status_raw in ("won", "lost", "sold") and (
                "is_sold" in contract or "is_expired" in contract) and \
                contract.get("is_sold") != 1 and contract.get("is_expired") != 1:
            raise DerivError("SettlementEvidenceConflict",
                             "status terminal sem is_sold/is_expired")
        if (status_raw == "won" and profit_d <= 0) or \
                (status_raw == "lost" and profit_d > 0):
            raise DerivError("SettlementEvidenceConflict",
                             "profit contradiz o status terminal")
        won = profit_d > 0
        epoch_final = contract.get("sell_time") or contract.get("date_expiry")
        epoch_close = int(epoch_final or contract.get("current_time") or 0)
        epoch_ev = int(epoch_final) if epoch_final else None
        result = Result(order, epoch_close, profit, won)
        status = "won" if won else ("sold" if contract.get("status") == "sold" else "lost")
        payload = {"contract_id": order.contract_id, "epoch_close": epoch_close,
                   "profit": profit, "won": won, "status": status}
        # evidência canônica do settlement (current_time NÃO entra: muda no replay)
        digest = hashlib.sha256(json.dumps(
            {"c": order.contract_id, "p": format(profit_d.normalize(), "f"),
             "s": status, "e": epoch_ev, "sold": contract.get("is_sold"),
             "exp": contract.get("is_expired")}, sort_keys=True).encode()).hexdigest()
        ctx = self._session_context()
        if ctx is not None:
            # origem SEMPRE explícita: fixture é separada na fonte e nunca se
            # passa por broker no journal
            payload["source_adapter_origin"] = ctx["origin"]
        if ctx is not None and ctx["origin"] == "deriv_demo_broker":
            payload["evaluation_scope"] = self._evaluation_scope(
                order, ctx["environment"])
            if self.conn is not None:
                # pseudônimo sob chave LOCAL PRIVADA (memory_local_keys) —
                # nunca loginid cru, nunca HMAC de constante pública
                payload["account_ref"] = demo_account_ref(
                    ctx["loginid"], local_account_key(self.conn))
        in_tx_scoreboard = (self.scoreboard is not None
                            and type(self.scoreboard) is Scoreboard
                            and self.scoreboard.conn is self.conn)
        first = True
        if self.conn is not None:
            # LIQUIDAÇÃO IDEMPOTENTE e atômica, amarrada a conta + intenção +
            # ordem. Primeira vez: status da ordem + intenção 'settled' +
            # journal 'result' + placar numa transação. Replay igual: no-op sem
            # novo journal/placar. Evidência diferente: SettlementConflict.
            ic = self._ic()
            self._check_schema(ic)
            with _tx(ic):
                orows = ic.execute("SELECT id, status FROM orders WHERE contract_id = ?",
                                   (order.contract_id,)).fetchall()
                irows = ic.execute(
                    "SELECT scope, state, order_id, settle_digest, idempotency_key"
                    " FROM order_intents WHERE contract_id = ?",
                    (order.contract_id,)).fetchall()
                if len(orows) != 1 or len(irows) != 1:
                    # ordem sem intenção (legada) NÃO liquida: precisa de vínculo
                    # explícito (bind_legacy_order / resolve_intent_adopt)
                    raise SettlementConflict("ordem/intenção ausente ou duplicada")
                oid, ostatus = orows[0]
                iscope, istate, iorder, idigest, intent_key = irows[0]
                if iscope != expected_scope or iorder != oid:
                    raise SettlementConflict("conta/ordem não conferem com a intenção")
                if istate == "settled":
                    # replay: só no-op se a MESMA evidência (digest) já foi gravada
                    if idigest is None or idigest != digest or ostatus != status:
                        raise SettlementConflict("liquidação já gravada com evidência diferente "
                                                 "ou sem evidência do broker")
                    first = False
                elif istate != "bought" or ostatus != "open":
                    raise SettlementConflict("intenção não está 'bought'/ordem não está aberta")
                if first:
                    ic.execute("UPDATE orders SET status = ? WHERE id = ?", (status, oid))
                    ic.execute(
                        "UPDATE order_intents SET state = 'settled', settle_profit = ?,"
                        " settle_status = ?, settle_epoch = ?, settle_digest = ?"
                        " WHERE contract_id = ? AND state = 'bought'",
                        (format(profit_d.normalize(), "f"), status, epoch_ev, digest,
                         order.contract_id))
                    if forex:
                        from engine.risk.forex_settlement import observe_forex_settlement_in_tx
                        observed_ms = time.time_ns() // 1_000_000
                        observe_forex_settlement_in_tx(ic, forex_ctx['risk'],
                            control_session_id=forex_ctx['control_session_id'],
                            pair_scopes=forex_ctx['pair_scopes'],
                            session_start_ms=forex_ctx['session_start_ms'],
                            day_start_ms=observed_ms//86_400_000*86_400_000,
                            symbol=symbol, idempotency_key=intent_key,
                            contract_id=order.contract_id, digest=digest, observed_ms=observed_ms)
                    _journal(ic, "result", payload)
                    if in_tx_scoreboard:
                        regime = order.decision.candidate.signal.regime
                        rv = regime.value if isinstance(regime, Regime) else str(regime)
                        for vote in order.decision.votes:
                            right = vote.approve == won
                            ic.execute(
                                """INSERT INTO agent_scores (agent_name, regime, wins, losses)
                                   VALUES (?, ?, ?, ?)
                                   ON CONFLICT(agent_name, regime) DO UPDATE SET
                                     wins = wins + excluded.wins,
                                     losses = losses + excluded.losses""",
                                (vote.agent_name, rv, 1 if right else 0, 0 if right else 1))
        else:
            self._log("result", payload)
        if first and self.scoreboard is not None and not in_tx_scoreboard:
            # placar customizado/outra conexão: fora da transação (lacuna conhecida)
            for vote in order.decision.votes:
                self.scoreboard.record_outcome(
                    vote.agent_name, order.decision.candidate.signal.regime,
                    vote.approve == won,
                )
        return result

    async def recover_open_orders(self) -> list[Order]:
        """Reconcilia contratos abertos da conta com ordens ainda abertas no SQLite.

        Orfa de restart (contrato aberto no broker SEM linha em orders nem
        intent com o mesmo contract_id) nao e ignorada: levanta
        UnresolvedIntent e nenhuma ordem nova deve sair ate reconciliacao
        manual (resolve_intent_adopt/bind_legacy_order). Contrato ja
        conhecido terminal ainda listado (lag do portfolio pos-liquidacao)
        segue ignorado, para repetir recover ser idempotente. Portfolio
        malformado ou contract_id duplicado recusa (fail-closed)."""
        if self.conn is None:
            raise RuntimeError("conexão SQLite obrigatória para recuperar ordens")
        response = await self.client.call({"portfolio": 1})
        portfolio = (response.get("portfolio", {}).get("contracts")
                     if isinstance(response, dict)
                     and isinstance(response.get("portfolio"), dict) else None)
        if type(portfolio) is not list:
            raise SettlementConflict("portfolio malformado; recuperacao recusada")
        by_id = {}
        for item in portfolio:
            raw = item.get("contract_id") if isinstance(item, dict) else None
            cid = raw if type(raw) is int and raw > 0 else (
                int(raw) if type(raw) is str and raw.isascii() and raw.isdigit()
                and int(raw) > 0 else None)
            if cid is None or cid in by_id:
                raise SettlementConflict("portfolio com contract_id invalido ou duplicado")
            by_id[cid] = item
        known = {r[0] for r in self.conn.execute(
            "SELECT contract_id FROM orders WHERE contract_id IS NOT NULL")}
        if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                             " AND name = 'order_intents'").fetchone():
            known |= {r[0] for r in self.conn.execute(
                "SELECT contract_id FROM order_intents WHERE contract_id IS NOT NULL")}
        if set(by_id) - known:
            raise UnresolvedIntent("contrato aberto no broker sem registro local; "
                                   "reconciliacao manual antes de qualquer ordem nova")
        rows = self.conn.execute(
            """SELECT o.*, d.direction, d.payout, d.duration_s AS decision_duration,
                      d.stake, d.approved, s.symbol, s.epoch, s.regime, s.indicators
               FROM orders o JOIN decisions d ON d.id = o.decision_id
               JOIN signals s ON s.id = d.signal_id
               WHERE o.status = 'open' AND o.contract_id IS NOT NULL"""
        ).fetchall()
        recovered: list[Order] = []
        seen_open: set = set()
        for row in rows:
            contract_id = int(row["contract_id"])
            if contract_id in seen_open:
                raise SettlementConflict("ordem aberta duplicada para o mesmo contrato")
            seen_open.add(contract_id)
            if contract_id not in by_id:
                continue
            # Rebuild enough decision context for wait_result and scoreboard updates.
            from engine.models import Candidate, Direction, Regime, Vote
            votes_rows = self.conn.execute(
                """SELECT v.agent_name, v.approve, v.confidence, v.rationale
                   FROM votes v JOIN decisions d ON d.signal_id = v.signal_id WHERE d.id = ?""",
                (row["decision_id"],),
            ).fetchall()
            signal = SignalSet(row["symbol"], row["epoch"],
                               json.loads(row["indicators"]), Regime(row["regime"]))
            decision = Decision(Candidate(signal, Direction(row["direction"]),
                                          row["payout"], row["decision_duration"]),
                                [Vote(v["agent_name"], bool(v["approve"]), v["confidence"],
                                      v["rationale"]) for v in votes_rows],
                                bool(row["approved"]), row["stake"])
            recovered.append(Order(decision, contract_id, row["buy_price"],
                                   row["epoch_open"], row["duration_s"]))
        self._log("recovery", {"open_contract_ids": sorted(by_id),
                                "recovered_contract_ids": [o.contract_id for o in recovered]})
        return recovered
