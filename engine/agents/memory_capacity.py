"""P4: capacidade, backup/restauração testada, arquivo mensal e telemetria
do ledger de memória. Offline, sem rede, sem ordens. Nunca apaga raw: o
arquivo mensal é CÓPIA com manifesto/checksum, backup não substitui original.
Telemetria nunca devolve False para o que não mediu: desconhecido = None.
ATENÇÃO: backup contém memory_local_keys (chave local do pseudônimo de
conta): é dado sensível, fica no PC, nunca em chat/log/commit."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import re
import sqlite3
from datetime import datetime, timezone

from engine.ops.backup_durable import (publish_file_exclusive,
                                       publish_file_with_marker,
                                       recover_dir_locked, writer_lease)

DAY_S = 86400
MIN_PROJECTION_SPAN_S = 2 * DAY_S  # abaixo disso a frequência não é estável
_ARCHIVE_DDL = """
CREATE TABLE IF NOT EXISTS memory_archives(
  archive_id TEXT PRIMARY KEY,
  month TEXT NOT NULL,
  path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  rows INTEGER NOT NULL,
  created_ts INTEGER NOT NULL,
  UNIQUE(month, sha256));
"""
_TABLES = ("decision_snapshots", "agent_votes", "trade_events",
           "verified_outcomes", "memory_outbox", "memory_derivations",
           "retrieval_receipts",
           "memory_local_keys", "memory_schema_migrations",
           "memory_consolidations", "memory_consolidation_inputs",
           "memory_archives", "operation_account_bindings",
           "selection_receipts", "memory_cut_epoch")


_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,40}$")


class ArchiveIntegrityError(RuntimeError):
    """Destino content-addressed existente NÃO bate com o hash esperado."""


def _private_dir(path: str) -> None:
    """Diretório 0700 desde a criação (mode no mkdir, nunca mais largo que
    umask). Windows: os.chmod só controla read-only; ACL equivalente NÃO
    implementada (ressalva declarada)."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _private_create(path: str):
    """Cria arquivo NOVO 0600 desde o open (O_EXCL: nunca sobrescreve, nem
    sob concorrência). Devolve fd."""
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def _publish(tmp: str, final: str) -> bool:
    """Publicação SEM overwrite: sync do conteúdo, link (falha se o destino
    existe), remoção do tmp e sync do diretório (ver backup_durable).
    True = publicado; False = já existia. DurabilityUnknown se publicou mas o
    sync do diretório falhou (nunca tratar como não publicado). Prova só
    término de processo; perda de energia/NTFS não testados."""
    return publish_file_exclusive(tmp, final)


def _file_sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _counts(conn) -> dict:
    out = {}
    for t in _TABLES:
        try:
            out[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except sqlite3.OperationalError:
            out[t] = None  # tabela ausente: desconhecido, não zero
    return out


def _schema_sig(conn) -> str:
    """Assinatura do schema ESPERADO: hash do SQL das tabelas de memória
    presentes (ausente fica fora, e a contagem dela já é None)."""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table'"
        f" AND name IN ({','.join('?' * len(_TABLES))}) ORDER BY name",
        _TABLES).fetchall()
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def measure_capacity(ledger, *, horizon_days: int = 180) -> dict:
    """ESTIMATIVA de alocação por operação e extrapolação linear pela frequência
    OBSERVADA; NÃO é tamanho real por operação nem prova de capacidade. Usa
    o banco inteiro (page_count*page_size menos páginas livres): pode incluir
    dados fora do ledger e índices; WAL fora da conta (wal_bytes só se o
    arquivo -wal existir). Sem operações ou janela curta = None com motivo."""
    conn = ledger.conn
    ops, first, last = conn.execute(
        "SELECT COUNT(DISTINCT operation_id), MIN(captured_ts),"
        " MAX(captured_ts) FROM decision_snapshots").fetchone()
    page = conn.execute("PRAGMA page_size").fetchone()[0]
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    free = conn.execute("PRAGMA freelist_count").fetchone()[0]
    allocated = int(page) * int(pages)
    in_use = int(page) * (int(pages) - int(free))
    rep = {"operations": int(ops or 0), "allocated_db_bytes": allocated,
           "in_use_db_bytes": in_use,
           "label": "estimate_whole_db_not_per_operation_truth_"
                    "not_capacity_proof",
           "allocated_bytes_per_operation_estimate": None, "ops_per_day_observed": None,
           "observed_span_s": None, "projection_bytes_estimate": None,
           "horizon_days": int(horizon_days),
           "projection_reason": None}
    if not ops:
        rep["projection_reason"] = "no_operations"
        return rep
    rep["allocated_bytes_per_operation_estimate"] = round(in_use / ops, 1)
    span = int(last) - int(first)
    rep["observed_span_s"] = span
    if span < MIN_PROJECTION_SPAN_S:
        rep["projection_reason"] = "observed_span_too_short"
        return rep
    per_day = ops / (span / DAY_S)
    rep["ops_per_day_observed"] = round(per_day, 2)
    rep["projection_bytes_estimate"] = int(
        per_day * horizon_days
        * rep["allocated_bytes_per_operation_estimate"])
    return rep


def backup_online(ledger, dest_dir: str, *, name: str = "memory_backup") -> dict:
    """Export consistente ONLINE (sqlite backup API) + manifesto com sha256
    e contagens. Não toca o original. Falha = exceção. O manifesto é o
    marcador de commit, publicado por último e de forma durável; escritor
    segura o lease da pasta (WriterBusy se outro estiver ativo). Se o
    manifesto não puder ser provado ausente, o .sqlite NÃO é apagado
    (PairStateUnknown)."""
    if not _NAME_RE.match(name):
        raise ValueError("name inválido")
    _private_dir(dest_dir)
    with writer_lease(dest_dir):
        stamp = int(ledger.clock())
        # nome ÚNICO (clock + aleatório): dois backups no mesmo segundo coexistem
        uniq = f"{stamp}-{secrets.token_hex(6)}"
        path = os.path.join(dest_dir, f"{name}-{uniq}.sqlite")
        tmp = os.path.join(dest_dir, f".{name}-{uniq}.part")
        os.close(_private_create(tmp))  # 0600 antes de qualquer byte
        try:
            dst = sqlite3.connect(tmp)
            try:
                ledger.conn.backup(dst)
                dst.commit()
                # contagens/schema do SNAPSHOT copiado (consistente)
                counts = _counts(dst)
                schema = _schema_sig(dst)
            finally:
                dst.close()
            sha = _file_sha(tmp)
            size = os.path.getsize(tmp)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        manifest = {"path": path, "sha256": sha, "bytes": size,
                    "created_ts": stamp, "counts": counts,
                    "schema_sha256": schema}
        if not publish_file_with_marker(
                tmp, path, path + ".manifest.json",
                json.dumps(manifest, sort_keys=True).encode()):
            raise FileExistsError("destino de backup já existe")
        return manifest


def verify_backup(manifest_path: str) -> dict:
    """Restauração TESTADA: hash do arquivo, integrity_check e contagens
    iguais ao manifesto, abrindo como ledger. ok só se TUDO bate."""
    with open(manifest_path) as f:
        m = json.load(f)
    res = {"ok": False, "hash_ok": False, "integrity": None,
           "counts_ok": False, "schema_ok": False}
    if not os.path.exists(m["path"]):
        res["reason"] = "backup_missing"
        return res
    res["hash_ok"] = _file_sha(m["path"]) == m["sha256"]
    conn = sqlite3.connect(f"file:{m['path']}?mode=ro", uri=True)
    try:
        res["integrity"] = conn.execute("PRAGMA integrity_check").fetchone()[0]
        res["counts_ok"] = _counts(conn) == m["counts"]
        res["schema_ok"] = _schema_sig(conn) == m.get("schema_sha256")
    finally:
        conn.close()
    res["ok"] = bool(res["hash_ok"] and res["integrity"] == "ok"
                     and res["counts_ok"] and res["schema_ok"])
    return res


def restore_to(manifest_path: str, target_path: str) -> dict:
    """Restaura para um caminho NOVO: copia para temp privado (0600, O_EXCL),
    valida hash/integridade/contagens/schema do RESTAURADO e só então publica
    por link atômico sem overwrite (destino que surgiu no meio = erro)."""
    pre = verify_backup(manifest_path)
    if not pre["ok"]:
        return {"restored": False, "verify": pre}
    with open(manifest_path) as f:
        m = json.load(f)
    tmp = os.path.join(os.path.dirname(os.path.abspath(target_path)),
                       f".restore-{secrets.token_hex(6)}.part")
    try:
        fd = _private_create(tmp)
        with os.fdopen(fd, "wb") as out, open(m["path"], "rb") as src:
            shutil.copyfileobj(src, out)
        conn = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
        try:
            ok = (_file_sha(tmp) == m["sha256"]
                  and conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                  and _counts(conn) == m["counts"]
                  and _schema_sig(conn) == m.get("schema_sha256"))
        finally:
            conn.close()
        if not ok:
            os.unlink(tmp)
            return {"restored": False, "verify": pre,
                    "reason": "restored_copy_failed_validation"}
        if not _publish(tmp, target_path):
            raise FileExistsError("restore nunca sobrescreve")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return {"restored": True, "verify": pre, "target": target_path}


def _month_bounds(month: str) -> tuple[int, int]:
    y, mo = (int(x) for x in month.split("-"))
    a = datetime(y, mo, 1, tzinfo=timezone.utc)
    b = datetime(y + (mo == 12), 1 if mo == 12 else mo + 1, 1,
                 tzinfo=timezone.utc)
    return int(a.timestamp()), int(b.timestamp())


def archive_month(ledger, month: str, dest_dir: str) -> dict:
    """Copia as decisões+votos do mês UTC (YYYY-MM) para JSONL com checksum e
    registra em memory_archives. NÃO exclui nada do ledger. Reexecução com
    conteúdo idêntico é idempotente (mesmo sha256)."""
    if not _MONTH_RE.match(month):
        raise ValueError("month inválido (YYYY-MM)")
    conn = ledger.conn
    conn.executescript(_ARCHIVE_DDL)
    start, end = _month_bounds(month)
    _private_dir(dest_dir)
    with writer_lease(dest_dir):
        return _archive_locked(ledger, conn, month, dest_dir, start, end)


def _archive_locked(ledger, conn, month, dest_dir, start, end) -> dict:
    tmp = os.path.join(dest_dir, f".memory-{month}-{secrets.token_hex(6)}.part")
    h = hashlib.sha256()
    n = 0
    from engine.agents.memory_ledger import read_cut_ts
    try:
        cut0 = read_cut_ts(conn)
    except (sqlite3.Error, RuntimeError):
        cut0 = 2 ** 62  # fronteira ilegivel: rotula TUDO como legado (conservador)
    fd = _private_create(tmp)
    with os.fdopen(fd, "wb") as f:  # bytes UTF-8: hash == arquivo (sem CRLF)
        for row in conn.execute(
                "SELECT decision_id, operation_id, scope_key, payload,"
                " payload_sha256, captured_ts, ingested_ts"
                " FROM decision_snapshots WHERE captured_ts>=? AND"
                " captured_ts<? ORDER BY captured_ts, decision_id",
                (start, end)).fetchall():
            votes = conn.execute(
                "SELECT event_id, agent_id, round_id, vote FROM agent_votes"
                " WHERE decision_id=? ORDER BY agent_id, round_id",
                (row[0],)).fetchall()
            line = json.dumps({"decision": list(row),
                               "votes": [list(v) for v in votes],
                               "quarantined_legacy": int(row[6] or 0) <= cut0},
                              sort_keys=True) + "\n"
            raw = line.encode("utf-8")
            h.update(raw)
            f.write(raw)
            n += 1
        f.flush()
        os.fsync(f.fileno())
    sha = h.hexdigest()
    # arquivo IMUTÁVEL nomeado pelo hash: dado atrasado gera arquivo NOVO,
    # o anterior (e seu hash) permanece intacto
    path = os.path.join(dest_dir, f"memory-{month}-{sha}.jsonl")
    _publish(tmp, path)
    # idempotência SÓ se o arquivo no destino realmente tem esse hash; senão
    # falha sem substituir e sem registrar (política: não quarentenar aqui)
    if _file_sha(path) != sha:
        raise ArchiveIntegrityError("archive_destination_hash_mismatch")
    aid = hashlib.sha256(f"arch:{month}|{sha}".encode()).hexdigest()[:24]
    with ledger._atomic():
        conn.execute(
            "INSERT OR IGNORE INTO memory_archives(archive_id, month, path,"
            " sha256, rows, created_ts) VALUES(?,?,?,?,?,?)",
            (aid, month, path, sha, n, int(ledger.clock())))
    return {"archive_id": aid, "month": month, "path": path, "sha256": sha,
            "rows": n, "raw_deleted": False}


def list_archives(ledger) -> list[dict]:
    """Registro consultável dos arquivos mensais."""
    ledger.conn.executescript(_ARCHIVE_DDL)
    return [dict(zip(("archive_id", "month", "path", "sha256", "rows"), r))
            for r in ledger.conn.execute(
                "SELECT archive_id, month, path, sha256, rows"
                " FROM memory_archives ORDER BY month, created_ts")]


def recover_backup_dir(dest_dir: str, *, name: str = "memory_backup",
                       remove_uncommitted: bool = False) -> dict:
    """Após reinício/queda. Exige o lease da pasta (nenhum escritor vivo);
    ocupado = não faz nada. Remove só `.part` com nome EXATO deste
    protocolo. .sqlite sem manifesto só é reportado (uncommitted_enc), e
    removido apenas com remove_uncommitted=True. Manifesto ilegível/divergente
    ou arquivo com hash errado vai para `corrupt` e NUNCA é apagado. Restore
    (.restore-*.part no destino arbitrário) não é tratado aqui."""
    if not _NAME_RE.match(name):
        raise ValueError("name inválido")
    n = re.escape(name)
    # .part do sqlite (backup API) e .part do manifesto (durable_write_exclusive)
    part = re.compile(rf"^\.{n}-\d+-[0-9a-f]{{12}}"
                      rf"(?:\.sqlite\.manifest\.json\.[0-9a-f]{{12}})?\.part$")
    payload = re.compile(rf"^{n}-\d+-[0-9a-f]{{12}}\.sqlite$")

    def check(p, man):
        m = json.loads(man.read_text(encoding="utf-8"))
        return (m["path"] == str(p) or os.path.basename(m["path"]) == p.name) \
            and m["bytes"] == p.stat().st_size and _file_sha(str(p)) == m["sha256"]
    return recover_dir_locked(dest_dir, part_re=part, payload_re=payload,
                              marker_suffix=".manifest.json", check=check,
                              remove_uncommitted=remove_uncommitted)


def recover_archive_dir(dest_dir: str) -> dict:
    """Mesma política para o arquivo mensal: `.memory-YYYY-MM-<12hex>.part`
    exato é removido sob lease; `memory-YYYY-MM-<sha256>.jsonl` cujo conteúdo
    não bate com o hash do nome vai para `corrupt` (nunca apagado). Não há
    manifesto: o registro está em memory_archives (idempotente ao reexecutar
    archive_month)."""
    part = re.compile(r"^\.memory-\d{4}-\d{2}-[0-9a-f]{12}\.part$")
    payload = re.compile(r"^memory-\d{4}-\d{2}-[0-9a-f]{64}\.jsonl$")

    def check(p, _man):
        return p.name.rsplit("-", 1)[1][:-len(".jsonl")] == _file_sha(str(p))
    return recover_dir_locked(dest_dir, part_re=part, payload_re=payload,
                              marker_suffix=None, check=check,
                              remove_uncommitted=False)


def telemetry(ledger, *, db_dir: str | None = None,
              min_free_bytes: int = 256 * 1024 * 1024,
              failed_writes: int | None = None) -> dict:
    """Age/lag/coverage/disco/falhas. Campo não medido = None, NUNCA False.
    disk_low só é bool quando db_dir foi informado e o disco foi lido."""
    conn = ledger.conn
    now = int(ledger.clock())
    last_cap, max_lag, n = conn.execute(
        "SELECT MAX(captured_ts), MAX(ingested_ts - captured_ts), COUNT(*)"
        " FROM decision_snapshots").fetchone()
    disk_free = disk_low = None
    if db_dir is not None:
        try:
            disk_free = shutil.disk_usage(db_dir).free
            disk_low = disk_free < min_free_bytes
        except OSError:
            pass
    st = ledger.stats()
    return {
        "now": now, "decisions": int(n or 0),
        "age_since_last_capture_s": (now - int(last_cap)
                                     if last_cap is not None else None),
        "max_ingest_lag_s": int(max_lag) if max_lag is not None else None,
        "outbox_pending": st["outbox_pending"],
        "disk_free_bytes": disk_free, "disk_low": disk_low,
        "failed_writes": (failed_writes if failed_writes is not None
                          else getattr(ledger, "failed_writes", None)),
        "last_failure_code": getattr(ledger, "last_failure_code", None),
        "coverage": {"decisions": st["decision_snapshots"],
                     "votes": st["agent_votes"],
                     "verified_outcomes": st["verified_outcomes"]},
    }


def read_archive(ledger, archive_id: str, *, as_of: int) -> dict:
    """LEITOR DIAGNÓSTICO ISOLADO, NÃO bounded: carrega o mês inteiro do
    archive em memória, sem scope/limite/página/receipt, e NÃO está ligado ao
    pacote. Para integrar ao retrieval precisa de contrato bounded com o mesmo
    filtro e proveniência do ledger. Verifica o hash antes de ler
    (divergente/ausente = indisponível). Anti-futuro igual ao ledger:
    captured_ts<=as_of E ingested_ts<=as_of; ingested ausente (None) NÃO é
    autorizado pela ausência: fica oculto, contado em hidden_unknown_ingest."""
    ledger.conn.executescript(_ARCHIVE_DDL)
    row = ledger.conn.execute(
        "SELECT path, sha256, rows FROM memory_archives WHERE archive_id=?",
        (str(archive_id),)).fetchone()
    if row is None:
        return {"available": False, "reason": "archive_not_registered"}
    path, sha, nrows = row
    if not os.path.exists(path):
        return {"available": False, "reason": "archive_missing"}
    if _file_sha(path) != sha:
        return {"available": False, "reason": "archive_hash_mismatch"}
    out, hidden, unknown = [], 0, 0
    with open(path, "rb") as f:
        for raw in f:
            rec = json.loads(raw.decode("utf-8"))
            d = rec["decision"]
            captured, ingested = d[5], d[6]
            if ingested is None:
                unknown += 1
            elif captured <= as_of and ingested <= as_of:
                out.append(rec)
            else:
                hidden += 1
    return {"available": True, "archive_id": archive_id, "rows": nrows,
            "decisions": out, "hidden_after_as_of": hidden,
            "hidden_unknown_ingest": unknown,
            "bounded": False, "use": "diagnostic_only"}
