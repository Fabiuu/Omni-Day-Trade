"""Partida do composer de producao em modo DEMO. SEM Deriv, SEM rede, SEM ordens.

Faz so o que precede qualquer compra, em ordem unica:
  1. banco em arquivo real (sem :memory:, sem symlink) aberto por storage.db.connect
     (migra o epoch do corte antes do seed);
  2. instala/migra order_intents em conexao ociosa e EXIGE o schema exato (F16);
  3. prova o comportamento do schema por insercao revertida, em conexao dedicada;
  4. lista intents antigos nao terminais: qualquer um bloqueia compras ate reconciliacao.
Incompatibilidade = falha fechada (StartupBlocked); nunca repara, apaga indice ou intent.
purchase_gate() e funcao pura: o resultado padrao e SEMPRE bloqueado. Liberar compras
depende de ordem do main + autoridade do dono + revisao do dev A, fora deste modulo.
"""
from __future__ import annotations
import os
import sqlite3
from pathlib import Path
from urllib.parse import quote
from engine.execution.executor import (
    INTENT_SCHEMA_VERSION, TERMINAL_STATES, install_intent_schema, open_intent_conn, pending_intents,
    probe_intent_schema, require_intent_schema)
from engine.ops.demo_guard import RealModeBlocked, assert_demo_environment
from engine.storage.db import connect


class StartupBlocked(RuntimeError):
    """Partida recusada (fail-closed). Mensagem so com codigo seguro, sem valores."""


def _classify(p: Path) -> str:
    """Leitura somente (mode=ro, sem criar nada). fresh | no_f16 | f16 | blocked."""
    if not p.exists():
        return "fresh"
    try:
        ro = sqlite3.connect(f"file:{quote(str(p.absolute()))}?mode=ro", uri=True)
    except sqlite3.Error:
        raise StartupBlocked("db_unreadable") from None
    try:
        names = [r[0] for r in ro.execute("SELECT name FROM sqlite_master WHERE type IN ('table','index','trigger','view')")]
        f16 = ro.execute("SELECT count(*) FROM sqlite_master WHERE tbl_name='order_intents'").fetchone()[0]
        if f16:
            try:
                require_intent_schema(ro)   # EXATO, antes de qualquer escrita ou CREATE IF NOT EXISTS
            except RuntimeError:
                raise StartupBlocked("intent_schema_incompatible") from None
            return "f16"
        return "fresh" if not names else "no_f16"
    except sqlite3.Error:
        raise StartupBlocked("db_unreadable") from None
    finally:
        ro.close()


def prepare_database(db_path, *, environment: str, migrate_to_f16: bool = False) -> dict:
    """fresh (arquivo ausente/vazio): instala F16. no_f16 (banco existente sem objetos
    F16): so migra com migrate_to_f16=True explicito. f16: valida EXATO antes de
    qualquer escrita e nao instala nada; objeto ausente/diferente = StartupBlocked."""
    assert_demo_environment(environment)
    if environment != "demo":
        raise RealModeBlocked()
    raw = str(db_path)
    if raw == ":memory:" or raw.startswith("file:") or "?" in raw or "\x00" in raw:
        raise StartupBlocked("db_file_path_required")
    p = Path(db_path)
    try:
        if any(n.is_symlink() for n in (p.absolute(), *p.absolute().parents)):
            raise StartupBlocked("db_file_without_symlink_required")
        if not p.parent.is_dir():
            raise StartupBlocked("db_parent_directory_required")
        kind = _classify(p)
        if kind == "no_f16" and migrate_to_f16 is not True:
            raise StartupBlocked("f16_migration_requires_explicit_flag")
        conn = connect(str(p))   # migra epoch/schema geral so DEPOIS da validacao F16
    except StartupBlocked:
        raise
    except (sqlite3.Error, OSError) as exc:
        raise StartupBlocked(f"db_error:{type(exc).__name__}") from None
    try:
        if conn.in_transaction:   # contrato: partida em conexao ociosa; nao commitar por ele
            raise StartupBlocked("connection_not_idle")
        row = conn.execute("PRAGMA database_list").fetchone()
        if not row or not row[2] or not os.path.samefile(row[2], str(p)):
            raise StartupBlocked("db_path_identity_mismatch")
        if kind in ("fresh", "no_f16"):
            install_intent_schema(conn)
        require_intent_schema(conn)
        ic = open_intent_conn(str(p))
        try:
            probe_intent_schema(ic)
        finally:
            ic.close()
        pend = pending_intents(conn)
    except StartupBlocked:
        raise
    except RuntimeError:
        raise StartupBlocked("intent_schema_incompatible") from None
    except (sqlite3.Error, OSError) as exc:
        raise StartupBlocked(f"db_error:{type(exc).__name__}") from None
    finally:
        conn.close()
    states: dict[str, int] = {}
    for r in pend:
        states[r["state"]] = states.get(r["state"], 0) + 1
    return {"schema": INTENT_SCHEMA_VERSION, "environment": "demo", "install_kind": kind,
            "pending_intents": len(pend), "pending_states": states,
            "snapshot_at_startup": True,  # foto da partida, nao estado atual: o Executor F16 segue obrigatorio
            "purchases_enabled": False, "network_calls": 0, "orders_sent": 0}


def purchase_gate(report, *, session_ctx=None, released=False) -> tuple[bool, list[str]]:
    """Funcao pura. ENQUANTO HOUVER PENDENCIAS DE PRODUCAO retorna SEMPRE bloqueado.
    session_ctx e asserção do chamador, nao prova de sessao: nunca libera por ela.
    Futuro: so contexto emitido pelo guard verificado (conta/processo/epoch), relatorio
    estrito, rechecagem durante await e antes do buy."""
    reasons = ["production_gate_not_implemented"]
    if released is not True:
        reasons.append("release_not_granted")
    if (not isinstance(report, dict) or report.get("schema") != INTENT_SCHEMA_VERSION
            or type(report.get("pending_intents")) is not int):
        reasons.append("startup_report_invalid")
    elif report["pending_intents"] != 0:
        reasons.append("pending_intents_unreconciled")
    reasons.append("session_not_proven_by_verified_guard")
    return (False, reasons)


_RECOVERY_ACTIONS = {
    "intent": "operator_evidence_required: resolve_intent_no_buy ou resolve_intent_adopt",
    "unknown": "operator_evidence_required: resolve_intent_no_buy ou resolve_intent_adopt",
    "bought_unrecorded": "operator_adopt_with_matching_contract_id: resolve_intent_adopt",
    "bought": "recover_open_orders com sessao verificada, depois settlement idempotente",
}


def _blocked_plan(error: str) -> dict:
    # falha NUNCA sinaliza vazio: bloqueia
    return {"pending": None, "items": [], "pending_blocks_purchases": True, "error": error,
            "auto_resolution": False, "network_calls": 0}


def plan_recovery(db_path) -> dict:
    """Plano de recuperacao SOMENTE LEITURA, numa unica transacao de leitura (snapshot):
    validacao exata do schema + SELECT + materializacao. Sem fallback de tabela ausente:
    qualquer erro devolve pending=None e pending_blocks_purchases=True. Snapshot
    informativo: nunca libera compra; o gate real revalida no boundary e serializa com o
    escritor. Nao resolve, nao adota, nao apaga, nao fala com broker, e nao expoe chaves
    de idempotencia, escopo nem contract_id. Intents antigos so se resolvem por evidencia
    do operador (F16); broker evidence so monta proposta para revisao, nunca resolve."""
    p = Path(db_path)
    try:
        ro = sqlite3.connect(f"file:{quote(str(p.absolute()))}?mode=ro", uri=True, isolation_level=None, timeout=2)
    except sqlite3.Error:
        return _blocked_plan("db_unreadable")
    try:
        ro.execute("BEGIN")
        try:
            require_intent_schema(ro)
            rows = ro.execute(
                "SELECT state, contract_id FROM order_intents WHERE state NOT IN (?, ?) ORDER BY created_ms",
                TERMINAL_STATES).fetchall()   # sem 'no such table' tolerado
            items = [{"state": r[0], "has_contract_id": r[1] is not None,
                      "required_action": _RECOVERY_ACTIONS.get(r[0], "unknown_state_blocked")} for r in rows]
        finally:
            try:
                ro.execute("ROLLBACK")
            except sqlite3.Error:
                pass
    except RuntimeError:
        return _blocked_plan("intent_schema_incompatible")
    except sqlite3.Error as exc:
        return _blocked_plan(f"db_error:{type(exc).__name__}")
    finally:
        ro.close()
    return {"pending": len(items), "items": items, "pending_blocks_purchases": bool(items),
            "auto_resolution": False, "network_calls": 0}
