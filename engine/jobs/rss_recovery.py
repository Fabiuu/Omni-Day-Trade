"""Recuperação local da ingestão RSS: classificação de crash, quarentena e retenção.

Nunca apaga evidência: banco corrompido é renomeado para o lado, linhas já
gravadas continuam válidas. Estados desconhecidos ficam desconhecidos; nada
de contagens inventadas. Sem rede, sem modelos, sem ordens.

Contrato consumido pelo runner contínuo (rss_continuous) entre rodadas e
antes do primeiro arranque. Compatível com o status JSON do NewsRuntime
(engine/jobs/news_runtime.py): lê e reescreve esse arquivo de forma atômica.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from engine.ops.durable_json import (OwnerLease, StatusOwnerBusy, lock_for,
                                     read_text_com_retry, write_text_durable)

SCHEMA = "omnidayt.rss_recovery.v1"

# Latches do NewsRuntime que significam falha transitória de rede/prazo, não
# decisão terminal. Só estes podem ser destravados, com teto por fonte.
TRANSIENT_LATCHES = frozenset({
    "latched_TimeoutError",
    "latched_deadline",
    "latched_ConnectError",
    "latched_ConnectTimeout",
    "latched_ReadTimeout",
    "latched_ReadError",
    "latched_WriteError",
    "latched_PoolTimeout",
    "latched_NetworkError",
    "latched_RemoteProtocolError",
})
MAX_UNLATCH_PER_SOURCE = 3
# Issue #269 (decisão registrada 09/12): latches http_404/403/429 e
# ParseError deixam de ser terminais e ganham retentativa com COOLDOWN
# longo e o MESMO teto persistido por fonte. No 200 o NewsRuntime
# destrava e volta; persistindo o erro, o latch fica de vez apos o teto
# (sem retry infinito). Latch-by-design (v22q) mantido: a mudanca e o
# retry limitado, nao a remocao do latch. http_5xx e demais classes
# seguem terminais (fora do escopo autorizado).
HTTP_RETRY_LATCHES = frozenset({
    "latched_http_404",
    "latched_http_403",
    "latched_http_429",
    "latched_ParseError",
})
DEFAULT_HTTP_LATCH_COOLDOWN_S = 6 * 3600
# Abaixo do teto duro de 10000 linhas do NewsRuntime (guard row_limit).
DEFAULT_MAX_ROWS = 9000
DEFAULT_MAX_AGE_S = 30 * 86400
# NewsRuntime.report() escreve a cada fonte/rodada; checked_at mais velho que
# isto com active=true significa processo morto, não coleta em andamento.
DEFAULT_STALE_AFTER_S = 1800


def _atomic_write(path: Path, payload: dict) -> None:
    """Escrita durável (tmp único, fsync, replace, fsync do dir) sob o mesmo
    lock do NewsRuntime.report(). Reentrante: pode ser chamada já sob
    lock_for(path) numa seção ler-modificar-gravar."""
    write_text_durable(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _checked_at_epoch(raw, *, now: int) -> int | None:
    """Epoch do checked_at ISO do NewsRuntime; None quando inválido/ausente."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    epoch = int(parsed.timestamp())
    if epoch < 0 or epoch > now:
        return None
    return epoch


def classify_status(status_path, *, now: int, stale_after_s: int = DEFAULT_STALE_AFTER_S) -> str:
    """Classifica o status anterior sem confiar no rótulo active.

    'possibly_running' NÃO prova processo vivo; só impede mutação por cautela.
    """
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    if type(stale_after_s) is not int or stale_after_s < 60:
        raise ValueError("stale_after_s inteiro >= 60")
    path = Path(status_path)
    if not path.exists():
        return "no_previous_status"
    if path.is_symlink():
        return "invalid_status"
    try:
        data = json.loads(read_text_com_retry(path))
    except (OSError, ValueError, UnicodeError):
        return "invalid_status"
    if not isinstance(data, dict) or not isinstance(data.get("sources"), dict):
        return "invalid_status"
    checked = _checked_at_epoch(data.get("checked_at"), now=now)
    if data.get("active") is True:
        if checked is not None and now - checked <= stale_after_s:
            return "possibly_running"
        return "interrupted"
    if data.get("active") is False:
        return "clean_stop"
    return "invalid_status"


def check_db(db_path) -> str:
    """missing | corrupt | ok | ok_sem_tabela. Não cria nem altera o arquivo."""
    path = Path(db_path)
    if not path.exists():
        return "missing"
    if path.is_symlink():
        return "corrupt"
    try:
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    except sqlite3.Error:
        return "corrupt"
    try:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        if rows != [("ok",)]:
            return "corrupt"
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='source_items'"
        ).fetchone()
        return "ok" if table else "ok_sem_tabela"
    except sqlite3.Error:
        return "corrupt"
    finally:
        conn.close()


def quarantine_file(path, *, now: int, label: str) -> str | None:
    """Renomeia para <nome>.<label>-<epoch> sem apagar. Retorna o novo nome."""
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    if label not in ("corrupt", "invalid"):
        raise ValueError("rótulo de quarentena inválido")
    source = Path(path)
    if not source.exists():
        return None
    target = source.with_name(f"{source.name}.{label}-{now}")
    counter = 0
    while target.exists():
        counter += 1
        if counter > 100:
            raise RuntimeError("quarentena sem nome livre")
        target = source.with_name(f"{source.name}.{label}-{now}-{counter}")
    source.rename(target)
    return target.name


def _mark_interrupted(status_path: Path, *, now: int) -> None:
    """Marca a run anterior como interrompida; preserva fontes e latches."""
    with lock_for(status_path):
        data = json.loads(read_text_com_retry(status_path))
        data["active"] = False
        data["stop_reason"] = "interrupted_recovered"
        data["recovered_interrupted_at"] = now
        _atomic_write(status_path, data)


def _recovery_counts(conn) -> dict:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS rss_recovery_state("
        "source TEXT PRIMARY KEY, unlatch_count INTEGER NOT NULL, last_unlatch_at INTEGER NOT NULL)"
    )
    rows = conn.execute("SELECT source, unlatch_count FROM rss_recovery_state").fetchall()
    return {source: count for source, count in rows}


def _json_count(entry: dict) -> int:
    """unlatch_count gravado no status JSON; valor inválido vira 0 (cautela)."""
    value = entry.get("unlatch_count", 0)
    if type(value) is not int or value < 0:
        return 0
    return value


def unlatch_transient(db_path, status_path, *, now: int,
                      max_unlatch: int = MAX_UNLATCH_PER_SOURCE) -> dict:
    """Destrava só latches transitórios, com teto persistido por fonte.

    Latches terminais (http_4xx, no_valid_items etc.) NUNCA são tocados.
    Retorna {fonte: ação}; ações: retry_pending | retry_pending_repaid |
    kept_latched_cap.

    Contrato de crash (achado do dev A): o contador vive em DOIS lugares —
    espelho SQLite (rss_recovery_state, sobrevive a quarentena do JSON) e o
    campo unlatch_count da própria entrada no status JSON, gravado na MESMA
    escrita atômica que o novo status. A ordem é espelho primeiro, JSON
    depois (fail-closed: tentativa nunca é pulada para um episódio novo).
    Um crash entre os dois deixa espelho > JSON: a tentativa foi paga mas a
    emissão ficou pendente, então a próxima recuperação REEMITE o destrave
    sem cobrar de novo (retry_pending_repaid). Episódio novo chega sempre
    com contagens iguais, porque o NewsRuntime preserva unlatch_count ao
    reescrever o status — assim o teto nunca é contornado (sem retry
    infinito) nem consumido sem retry (sem tentativa perdida).
    """
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    if type(max_unlatch) is not int or not 1 <= max_unlatch <= 100:
        raise ValueError("max_unlatch inteiro 1..100")
    status = Path(status_path)
    try:
        with lock_for(status):      # ler-modificar-gravar atômico frente ao report()
            actions = _unlatch_locked(db_path, status, now=now, max_unlatch=max_unlatch)
    except Exception as exc:
        _log_ciclo_destrave(status, now, "erro", {}, tipo_erro=type(exc).__name__)
        raise
    ok = any(a in ("retry_pending", "retry_pending_repaid") for a in actions.values())
    _log_ciclo_destrave(status, now, "ok" if ok else "nada", actions)
    return actions


def unlatch_http_cooldown(db_path, status_path, *, now: int,
                          cooldown_s: int = DEFAULT_HTTP_LATCH_COOLDOWN_S,
                          max_unlatch: int = MAX_UNLATCH_PER_SOURCE) -> dict:
    """Issue #269 (decisão registrada 09/12): destrava latches
    http_404/403/429 e ParseError com cooldown entre retentativas e o
    MESMO teto persistido por fonte do unlatch_transient (contador
    compartilhado: orcamento unico de destraves por fonte). Acoes:
    retry_pending | retry_pending_repaid | kept_latched_cap |
    kept_latched_cooldown. Mesmo contrato de crash (espelho SQLite +
    unlatch_count na mesma escrita atomica; reemissao sem cobrar). No
    200 o NewsRuntime destrava e volta; persistindo o erro, o latch fica
    de vez apos o teto."""
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    if type(max_unlatch) is not int or not 1 <= max_unlatch <= 100:
        raise ValueError("max_unlatch inteiro 1..100")
    if type(cooldown_s) is not int or not 0 <= cooldown_s <= 7 * 86400:
        raise ValueError("cooldown_s inteiro 0..604800")
    status = Path(status_path)
    try:
        with lock_for(status):      # ler-modificar-gravar atômico frente ao report()
            actions = _unlatch_locked(db_path, status, now=now,
                                      max_unlatch=max_unlatch,
                                      classes=HTTP_RETRY_LATCHES,
                                      cooldown_s=cooldown_s)
    except Exception as exc:
        _log_ciclo_destrave(status, now, "erro", {}, tipo_erro=type(exc).__name__)
        raise
    ok = any(a in ("retry_pending", "retry_pending_repaid") for a in actions.values())
    _log_ciclo_destrave(status, now, "ok" if ok else "nada", actions)
    return actions


LOG_CICLO_NOME = "unlatch-ciclos.jsonl"
LOG_CICLO_MAX_BYTES = 256 * 1024


def _log_ciclo_destrave(status: Path, now: int, resultado: str, actions: dict,
                        tipo_erro: str | None = None) -> None:
    """Uma linha JSON por ciclo de destrave (ok | nada | erro), ao lado do
    status. So fonte->acao e o NOME da excecao (nunca mensagem, URL ou segredo).
    Rotacao simples: passou de 256 KB vira .1 (substitui o anterior). Melhor
    esforco: falha de log nunca derruba nem muda o destrave."""
    try:
        path = status.parent / LOG_CICLO_NOME
        if path.exists() and path.stat().st_size > LOG_CICLO_MAX_BYTES:
            import os as _os
            _os.replace(str(path), str(path) + ".1")
        linha = {"ts": now, "resultado": resultado,
                 "acoes": {str(k): str(v) for k, v in actions.items()}}
        if tipo_erro:
            linha["erro"] = tipo_erro
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(linha, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception:
        pass


def _cooldown_vencido(entry: dict, *, now: int, cooldown_s: int) -> bool:
    """True quando a ultima tentativa da fonte e mais velha que o cooldown.
    Sem last_attempt valido: elegivel (o teto por fonte limita o custo).
    """
    raw = entry.get("last_attempt")
    if type(raw) is not int or raw < 0:
        return True
    return now - raw >= cooldown_s


def _unlatch_locked(db_path, status: Path, *, now: int, max_unlatch: int,
                    classes=TRANSIENT_LATCHES, cooldown_s: int = 0) -> dict:
    if not status.exists():
        return {}
    try:
        data = json.loads(read_text_com_retry(status))
    except (OSError, ValueError, UnicodeError):
        return {}
    sources = data.get("sources")
    if not isinstance(sources, dict):
        return {}
    conn = sqlite3.connect(str(db_path))
    try:
        counts = _recovery_counts(conn)
        actions = {}
        changed = False
        for name, entry in sources.items():
            if not isinstance(entry, dict):
                continue
            state = entry.get("status", "")
            if state not in classes:
                continue
            json_count = _json_count(entry)
            mirror_count = counts.get(name, 0)
            if mirror_count <= json_count and cooldown_s and not _cooldown_vencido(
                    entry, now=now, cooldown_s=cooldown_s):
                # Dentro do cooldown: so vale para tentativa NOVA (a janela
                # de crash ja paga reemite sem cooldown, como sem cobrar).
                actions[name] = "kept_latched_cooldown"
                continue
            if mirror_count > json_count:
                # Janela de crash já paga: reemite o destrave sem cobrar.
                entry["status"] = "recovered_retry_pending"
                entry["unlatch_count"] = mirror_count
                actions[name] = "retry_pending_repaid"
                changed = True
                continue
            used = json_count
            if used >= max_unlatch:
                actions[name] = "kept_latched_cap"
                continue
            entry["status"] = "recovered_retry_pending"
            entry["unlatch_count"] = used + 1
            counts[name] = used + 1
            conn.execute(
                "INSERT INTO rss_recovery_state VALUES(?,?,?) "
                "ON CONFLICT(source) DO UPDATE SET unlatch_count=excluded.unlatch_count,"
                "last_unlatch_at=excluded.last_unlatch_at",
                (name, used + 1, now),
            )
            actions[name] = "retry_pending"
            changed = True
        conn.commit()
        if changed:
            data["recovery_unlatch_at"] = now
            _atomic_write(status, data)
        return actions
    finally:
        conn.close()


def enforce_retention(db_path, *, now: int, max_age_s: int = DEFAULT_MAX_AGE_S,
                      max_rows: int = DEFAULT_MAX_ROWS) -> dict:
    """Apaga itens velhos/excedentes da base local (retenção, não evidência de crash).

    Mantém a base abaixo do teto duro do NewsRuntime para a coleta não latchar.
    Retorna contagens reais; tabela ausente vira 'sem_tabela', nunca zero falso.
    """
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    if type(max_age_s) is not int or max_age_s < 86400:
        raise ValueError("max_age_s inteiro >= 86400")
    if type(max_rows) is not int or not 100 <= max_rows < 10000:
        raise ValueError("max_rows inteiro 100..9999 (abaixo do teto duro)")
    conn = sqlite3.connect(str(db_path))
    try:
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='source_items'"
        ).fetchone()
        if not table:
            return {"status": "sem_tabela", "deleted_old": 0, "deleted_overflow": 0,
                    "remaining": 0}
        cutoff = now - max_age_s
        deleted_old = conn.execute(
            "DELETE FROM source_items WHERE published_epoch < ?", (cutoff,)
        ).rowcount
        remaining = conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0]
        deleted_overflow = 0
        if remaining > max_rows:
            deleted_overflow = conn.execute(
                "DELETE FROM source_items WHERE (source, link) IN ("
                "SELECT source, link FROM source_items ORDER BY published_epoch ASC "
                "LIMIT ?)", (remaining - max_rows,),
            ).rowcount
            remaining -= deleted_overflow
        conn.commit()
        return {"status": "ok", "deleted_old": deleted_old,
                "deleted_overflow": deleted_overflow, "remaining": remaining,
                "cutoff_epoch": cutoff}
    finally:
        conn.close()


def recover(*, db_path, status_path, now: int,
            stale_after_s: int = DEFAULT_STALE_AFTER_S,
            max_age_s: int = DEFAULT_MAX_AGE_S, max_rows: int = DEFAULT_MAX_ROWS,
            allow_unlatch: bool = True) -> dict:
    """Recuperação completa pré-rodada. ready=False bloqueia o arranque.

    Nada aqui prova frescor de dados nem operação de mercado: só o estado
    local da ingestão. Sem chamadas externas.
    """
    if type(now) is not int or now < 0:
        raise ValueError("relógio UTC inteiro obrigatório")
    db_path = Path(db_path)
    status_path = Path(status_path)
    report = dict(schema=SCHEMA, checked_at=now, orders=False, model_calls=False,
                  external_calls=False, previous_status="unknown",
                  previous_db="unknown", actions=[], unlatched={},
                  retention=None, quarantine=None, ready=False)
    # Dono único: se um NewsRuntime vivo detém o status, não muta nada.
    lease = OwnerLease(status_path)
    try:
        lease.acquire()
    except StatusOwnerBusy:
        report["previous_status"] = "owner_active"
        report["actions"].append("nenhuma:runtime_dono_ativo")
        return report
    try:
        return _recover_owned(report, db_path, status_path, now=now,
                              stale_after_s=stale_after_s, max_age_s=max_age_s,
                              max_rows=max_rows, allow_unlatch=allow_unlatch)
    finally:
        lease.release()


def _recover_owned(report, db_path, status_path, *, now, stale_after_s,
                   max_age_s, max_rows, allow_unlatch) -> dict:

    state = classify_status(status_path, now=now, stale_after_s=stale_after_s)
    report["previous_status"] = state
    if state == "possibly_running":
        # Cautela: checked_at fresco e active=true. Não muta nada; o operador
        # (ou o dono do processo) decide. Nunca assumir crash com status fresco.
        report["actions"].append("nenhuma:status_fresco_ativo")
        return report
    if state == "invalid_status":
        report["quarantine"] = quarantine_file(status_path, now=now, label="invalid")
        report["actions"].append("status_invalido_movido_sem_apagar")
    elif state == "interrupted":
        _mark_interrupted(status_path, now=now)
        report["actions"].append("run_anterior_marcada_interrompida")

    db_state = check_db(db_path)
    report["previous_db"] = db_state
    if db_state in ("corrupt", "missing"):
        if db_state == "corrupt":
            report["quarantine_db"] = quarantine_file(db_path, now=now, label="corrupt")
            report["actions"].append("db_corrompido_movido_sem_apagar")
        # NewsRuntime recria o schema na abertura; aqui só garantimos arquivo novo.
        report["actions"].append("db_ausente_ou_novo:schema_recriado_pelo_runtime")

    report["retention"] = enforce_retention(db_path, now=now, max_age_s=max_age_s,
                                            max_rows=max_rows)
    if allow_unlatch and state != "invalid_status":
        report["unlatched"] = unlatch_transient(db_path, status_path, now=now)
        # Issue #269: classes http_404/403/429 e ParseError com cooldown.
        report["unlatched_http"] = unlatch_http_cooldown(
            db_path, status_path, now=now)
    report["ready"] = True
    return report
