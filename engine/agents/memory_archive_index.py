"""Leitura PAGINADA e bounded do archive mensal (contrato 4f05b8fa).

Offline, sem rede. O JSONL mensal (memory_capacity.archive_month) continua
imutável; um índice SQLite sidecar versionado (construído em lote, publicado
sem overwrite) guarda offset/tamanho/hash de cada linha. Cada página consulta o
índice por keyset (captured_ts DESC, decision_id DESC) e lê SÓ as linhas
entregues (verificando o sha de cada uma). Partição de conta obrigatória e
validada pelo binding REAL do ledger (mesma regra do MemoryContextBuilder).

Limites honestos (v2): não alega contrato bounded entregue nem integra
ao package. Ligado no ciclo noturno (lote C) só para construir/verificar
o índice do arquivo mensal; a leitura paginada segue sem consumidor. O sidecar NÃO é fonte de verdade:
cada linha entregue tem o sha conferido e os metadados de seleção re-derivados
da decisão bruta e comparados ao índice antes de binding/projeção; o MAC
(chave local) autentica digest+hash do archive; verify_archive_index compara
raw vs índice por linha (offline, O(mês)). Votos do archive não têm
ingested_ts: nunca entram na página. IO por chamada limitado (bytes lidos),
linha > MAX_VERIFY_LINE é omitida e contada, SQL tem teto de instruções (em
tabela grande não há medida de CPU/RAM). Falha de IO/corrupção = unavailable
com zero itens. eligible_count não medido. Um archive por chamada. Receipt é
devolvido, não persistido. """
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from urllib.parse import quote

from engine.agents.memory_capacity import (_ARCHIVE_DDL,
                                           _file_sha, _private_create, _publish)
from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import normalize_scope_key

CODE_VERSION = "archive-page-2"
INDEX_SCHEMA = 1
MAX_LIMIT = 20
MAX_ITEM_BYTES = 16 * 1024
MAX_PAGE_BYTES = 64 * 1024
MAX_SCAN = 400          # linhas do índice examinadas por chamada
MAX_IO_BYTES = 256 * 1024     # bytes lidos do archive por chamada (IO real)
MAX_VERIFY_LINE = 128 * 1024  # linha maior não é verificável: omitida, contada
MAX_VM_STEPS = 2_000_000      # teto de instruções SQLite por consulta
_BATCH = 100
# "decision" = decisão elegível SEM votos (votos do archive não têm ingested_ts
# próprio: não são point-in-time e nunca entram na página)
PROJECTIONS = ("ref", "decision")

_IDX_DDL = """
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE items(
  seq INTEGER PRIMARY KEY, decision_id TEXT NOT NULL UNIQUE,
  operation_id TEXT NOT NULL, scope_key TEXT NOT NULL,
  captured_ts INTEGER NOT NULL, ingested_ts INTEGER,
  off INTEGER NOT NULL, len INTEGER NOT NULL, line_sha TEXT NOT NULL);
CREATE INDEX items_keyset ON items(scope_key, captured_ts DESC, decision_id DESC);
"""


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _row_line(did, op, scope_key, cap, ing, off, ln, lsha) -> str:
    return f"{did}|{op}|{scope_key}|{cap}|{'' if ing is None else ing}|" \
           f"{off}|{ln}|{lsha}\n"


def _derive(raw: bytes):
    """Metadados de seleção derivados da DECISÃO BRUTA da linha."""
    d = json.loads(raw.decode("utf-8"))["decision"]
    did, op, scope_key, payload, psha, cap, ing = d
    if isinstance(cap, bool) or not isinstance(cap, int) or (
            ing is not None and (isinstance(ing, bool)
                                 or not isinstance(ing, int))):
        raise ValueError("ts inválido")
    return (str(did), str(op), str(scope_key), cap, ing, payload, psha)


def _registered(ledger, archive_id):
    ledger.conn.executescript(_ARCHIVE_DDL)
    row = ledger.conn.execute(
        "SELECT path, sha256, rows FROM memory_archives WHERE archive_id=?",
        (str(archive_id),)).fetchone()
    if row is None:
        return None, "archive_not_registered"
    path = row[0]
    if os.path.islink(path):
        return None, "archive_symlink"
    if not os.path.isfile(path):
        return None, "archive_missing"
    return row, None


def index_path(archive_path: str) -> str:
    return f"{archive_path}.idx{INDEX_SCHEMA}.sqlite"


def build_archive_index(ledger, archive_id: str) -> dict:
    """LOTE/offline: verifica o hash do archive registrado e publica o índice
    (sem overwrite). Falha fechado: hash divergente, JSON malformado, mesmo
    decision_id com conteúdo diferente."""
    row, err = _registered(ledger, archive_id)
    if err:
        return {"built": False, "reason": err}
    path, sha, nrows = row
    if _file_sha(path) != sha:
        return {"built": False, "reason": "archive_hash_mismatch"}
    final = index_path(path)
    if os.path.lexists(final):
        v = verify_archive_index(ledger, archive_id)
        return {"built": False, "reason": "index_exists", "verify": v}
    tmp = os.path.join(os.path.dirname(path),
                       f".idx-{secrets.token_hex(6)}.part")
    os.close(_private_create(tmp))
    digest = hashlib.sha256()
    n = 0
    try:
        c = sqlite3.connect(tmp)
        try:
            c.executescript(_IDX_DDL)
            off = 0
            with open(path, "rb") as f:
                for raw in f:
                    try:
                        did, op, scope_key, cap, ing, _p, _ps = _derive(raw)
                    except (ValueError, KeyError, TypeError):
                        return {"built": False, "reason": "archive_malformed"}
                    lsha = _sha(raw)
                    try:
                        c.execute("INSERT INTO items VALUES(NULL,?,?,?,?,?,?,?,?)",
                                  (did, str(op), scope_key, cap, ing, off,
                                   len(raw), lsha))
                    except sqlite3.IntegrityError:
                        return {"built": False, "reason": "duplicate_decision_id"}
                    digest.update(_row_line(did, op, scope_key, cap, ing, off,
                                            len(raw), lsha).encode())
                    off += len(raw)
                    n += 1
            if n != nrows or off != os.path.getsize(path):
                return {"built": False, "reason": "archive_rows_mismatch"}
            for k, v in (("schema", str(INDEX_SCHEMA)), ("archive_sha", sha),
                         ("archive_size", str(off)), ("rows", str(n)),
                         ("digest", digest.hexdigest()),
                         ("mac", _mac(ledger, sha, digest.hexdigest()))):
                c.execute("INSERT INTO meta VALUES(?,?)", (k, v))
            c.commit()
        finally:
            c.close()
        _publish(tmp, final)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"built": True, "index_path": final, "rows": n,
            "digest": digest.hexdigest()}


def _mac(ledger, sha: str, digest: str) -> str:
    return hmac.new(ledger._account_key,
                    f"archive-index|{INDEX_SCHEMA}|{sha}|{digest}".encode(),
                    hashlib.sha256).hexdigest()


def _open_idx(path):
    return sqlite3.connect("file:" + quote(index_path(path)) + "?mode=ro",
                           uri=True)


def _meta(ledger, idx, path, sha, nrows):
    """Controles baratos por página; None = ok, senão razão."""
    meta = dict(idx.execute("SELECT k, v FROM meta").fetchall())
    if not hmac.compare_digest(str(meta.get("mac", "")),
                               _mac(ledger, sha, str(meta.get("digest", "")))):
        return None, "index_mac_mismatch"
    if meta.get("schema") != str(INDEX_SCHEMA):
        return None, "index_schema_mismatch"
    if meta.get("archive_sha") != sha:
        return None, "index_archive_mismatch"
    if (meta.get("archive_size") != str(os.path.getsize(path))
            or meta.get("rows") != str(nrows)):
        return None, "index_incomplete"
    mx = idx.execute("SELECT MAX(seq) FROM items").fetchone()[0]
    if (mx or 0) != nrows:
        return None, "index_incomplete"
    return meta, None


def verify_archive_index(ledger, archive_id: str) -> dict:
    """OFFLINE O(mês): recomputa o hash do archive, compara CADA linha crua
    (id, operação, escopo, captured, ingested, offset, tamanho, sha) com o
    índice e recomputa digest+MAC. Qualquer divergência = ok False."""
    row, err = _registered(ledger, archive_id)
    if err:
        return {"ok": False, "reason": err}
    path, sha, nrows = row
    try:
        if _file_sha(path) != sha:
            return {"ok": False, "reason": "archive_hash_mismatch"}
        ip = index_path(path)
        if os.path.islink(ip) or not os.path.isfile(ip):
            return {"ok": False, "reason": "index_missing"}
        idx = _open_idx(path)
        try:
            meta, why = _meta(ledger, idx, path, sha, nrows)
            if why:
                return {"ok": False, "reason": why}
            d = hashlib.sha256()
            off = 0
            rows = idx.execute(
                "SELECT decision_id, operation_id, scope_key, captured_ts,"
                " ingested_ts, off, len, line_sha FROM items ORDER BY seq")
            with open(path, "rb") as f:
                for raw in f:
                    r = rows.fetchone()
                    if r is None:
                        return {"ok": False, "reason": "index_incomplete"}
                    did, op, sk, cap, ing, _p, _ps = _derive(raw)
                    want = (did, op, sk, cap, ing, off, len(raw), _sha(raw))
                    if tuple(r) != want:
                        return {"ok": False, "reason": "index_row_mismatch"}
                    d.update(_row_line(*want).encode())
                    off += len(raw)
            if rows.fetchone() is not None:
                return {"ok": False, "reason": "index_incomplete"}
            if d.hexdigest() != meta["digest"]:
                return {"ok": False, "reason": "index_digest_mismatch"}
            return {"ok": True, "digest": meta["digest"]}
        finally:
            idx.close()
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        return {"ok": False, "reason": "index_corrupt_or_io"}


def _sign(ledger, payload: bytes) -> str:
    return hmac.new(ledger._account_key, b"archive-cursor|" + payload,
                    hashlib.sha256).hexdigest()


def _enc_cursor(ledger, cap, did, qh):
    p = json.dumps({"v": 1, "c": cap, "d": did, "q": qh}, sort_keys=True,
                   separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(p).decode() + "." + _sign(ledger, p)


def _dec_cursor(ledger, cursor, qh):
    try:
        b, sig = cursor.split(".")
        p = base64.urlsafe_b64decode(b.encode())
        if not hmac.compare_digest(sig, _sign(ledger, p)):
            return None
        d = json.loads(p)
        if d.get("v") != 1 or d.get("q") != qh:
            return None
        if isinstance(d["c"], bool) or not isinstance(d["c"], int):
            return None
        return d["c"], str(d["d"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class _Fail(Exception):
    def __init__(self, reason):
        self.reason = reason


def read_archive_page(ledger, archive_id: str, *, scope: dict, as_of: int,
                      limit: int, account_ref=None, cross_account: bool = False,
                      cursor: str | None = None, projection: str = "ref",
                      max_scan: int = MAX_SCAN, max_io_bytes: int = MAX_IO_BYTES,
                      max_vm_steps: int = MAX_VM_STEPS) -> dict:
    """status: ok | partial_budget | unavailable | cursor_invalid. Fail-closed:
    qualquer falha de integridade/IO/corrupção devolve ZERO itens. Cada linha
    entregue tem o sha conferido E os metadados de seleção re-derivados da
    decisão bruta e comparados ao índice ANTES de binding/projeção.
    Contrato bounded NÃO alegado: ver docstring do módulo."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit deve ser inteiro 1..{MAX_LIMIT}")
    if isinstance(as_of, bool) or not isinstance(as_of, int):
        raise ValueError("as_of inteiro obrigatório")
    if projection not in PROJECTIONS:
        raise ValueError("projection inválida")
    for v, hi in ((max_scan, MAX_SCAN), (max_io_bytes, MAX_IO_BYTES),
                  (max_vm_steps, MAX_VM_STEPS)):
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= hi:
            raise ValueError("orçamento inválido")
    b = MemoryContextBuilder(ledger, account_ref=account_ref,
                             cross_account=cross_account)
    label = b.partition_label()
    if label is None:
        raise ValueError("account_partition_required")
    scope_key = normalize_scope_key(scope)

    def fail(reason, status="unavailable"):
        return {"status": status, "reason": reason, "items": [],
                "next_cursor": None, "receipt": None}

    row, err = _registered(ledger, archive_id)
    if err:
        return fail(err)
    path, sha, nrows = row
    ip = index_path(path)
    if os.path.islink(ip) or not os.path.isfile(ip):
        return fail("index_missing")
    idx = None
    try:
        idx = _open_idx(path)
        return _page(ledger, b, idx, path, sha, nrows, archive_id, scope_key,
                     label, as_of, limit, cursor, projection, max_scan,
                     max_io_bytes, max_vm_steps, fail)
    except _Fail as e:
        return fail(e.reason)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError,
            IndexError):
        return fail("index_corrupt_or_io")
    finally:
        if idx is not None:
            idx.close()


def _page(ledger, b, idx, path, sha, nrows, archive_id, scope_key, label,
          as_of, limit, cursor, projection, max_scan, max_io_bytes,
          max_vm_steps, fail):
    meta, why = _meta(ledger, idx, path, sha, nrows)
    if why:
        raise _Fail(why)
    qh = _sha(json.dumps(
        {"a": sha, "x": meta["digest"], "s": scope_key, "p": label,
         "t": as_of, "j": projection}, sort_keys=True).encode())
    pos = None
    if cursor is not None:
        pos = _dec_cursor(ledger, cursor, qh)
        if pos is None:
            return fail("cursor_invalid", "cursor_invalid")
    base = ("SELECT decision_id, operation_id, scope_key, captured_ts,"
            " ingested_ts, off, len, line_sha FROM items WHERE scope_key=?"
            " AND captured_ts<=? AND ingested_ts<=?")
    order = " ORDER BY captured_ts DESC, decision_id DESC LIMIT ?"
    items, delivered, omitted = [], [], {}
    scanned = bytes_read = page_bytes = 0
    last = pos
    exhausted = False
    stop = None
    steps = [0]

    def _progress():
        steps[0] += 1
        return 1 if steps[0] * 100 > max_vm_steps else 0
    idx.set_progress_handler(_progress, 100)

    def omit(k):
        omitted[k] = omitted.get(k, 0) + 1

    with open(path, "rb") as f:
        while stop is None:
            if scanned >= max_scan:
                stop = "partial_budget"
                break
            q, cur = base, [scope_key, as_of, as_of]
            if last is not None:
                q += (" AND (captured_ts<? OR (captured_ts=?"
                      " AND decision_id<?))")
                cur += [last[0], last[0], last[1]]
            cur.append(min(_BATCH, max_scan - scanned))
            try:
                rows = idx.execute(q + order, cur).fetchall()
            except sqlite3.OperationalError as e:
                if "interrupted" in str(e):
                    stop = "partial_budget"   # orçamento SQL: sem vazio falso
                    omit("sql_budget")
                    break
                raise
            if not rows:
                exhausted = True
                break
            for did, op, sk, cap, ing, off, ln, lsha in rows:
                if len(items) >= limit:
                    stop = "limit"
                    break
                scanned += 1
                st, _acct = b.binding_status(op, as_of)
                if st != "ok":
                    omit(st)
                    last = (cap, did)
                    continue
                if ln > MAX_VERIFY_LINE:
                    omit("oversize_unverifiable")   # nunca confia no índice
                    last = (cap, did)
                    continue
                if bytes_read + ln > max_io_bytes:
                    if items:
                        stop = "io_budget"
                        scanned -= 1
                        break
                    omit("io_budget_item")
                    last = (cap, did)
                    continue
                f.seek(off)
                raw = f.read(ln)
                bytes_read += ln
                if len(raw) != ln or _sha(raw) != lsha:
                    raise _Fail("line_hash_mismatch")
                d_did, d_op, d_sk, d_cap, d_ing, payload, psha = _derive(raw)
                if (d_did, d_op, d_sk, d_cap, d_ing) != (did, op, sk, cap, ing):
                    raise _Fail("index_row_mismatch")   # sidecar adulterado
                if not (d_cap <= as_of and d_ing is not None
                        and d_ing <= as_of):
                    raise _Fail("index_row_mismatch")
                item = {"decision_id": did, "operation_id": op,
                        "captured_ts": cap, "ingested_ts": ing,
                        "payload_sha256": psha, "line_sha": lsha, "bytes": ln}
                if ln > MAX_ITEM_BYTES:
                    item["oversize"] = True       # referência autenticada
                elif projection == "decision":
                    item["payload"] = json.loads(payload)
                size = len(json.dumps(item, sort_keys=True))
                if page_bytes + size > MAX_PAGE_BYTES and items:
                    stop = "page_bytes"
                    scanned -= 1   # bytes_read é MONOTÔNICO: a linha foi lida
                    break
                if size > MAX_PAGE_BYTES:
                    item.pop("payload", None)
                    item["oversize"] = True
                    size = len(json.dumps(item, sort_keys=True))
                page_bytes += size
                items.append(item)
                delivered.append({"decision_id": did, "line_sha": lsha})
                last = (cap, did)
                if scanned >= max_scan:
                    stop = "partial_budget"
                    break
            if len(items) >= limit and stop is None:
                stop = "limit"
    more = stop is not None
    nxt = (_enc_cursor(ledger, last[0], last[1], qh)
           if more and last is not None else None)
    resumable = nxt is not None and nxt != cursor
    if stop == "partial_budget" and not resumable:
        nxt = None   # sem progresso: não oferece cursor que repete a mesma consulta
    status = "partial_budget" if stop == "partial_budget" else "ok"
    content_hash = _sha(json.dumps(items, sort_keys=True).encode())
    receipt = {
        "query_id": _sha((qh + (cursor or "")).encode())[:24],
        "code_version": CODE_VERSION, "archive_id": archive_id,
        "archive_sha256": sha, "index_digest": meta["digest"],
        "binding_version": ledger.BINDING_VERSION, "partition": label,
        "scope_key": scope_key, "as_of": as_of, "projection": projection,
        "ranking": "captured_ts DESC, decision_id DESC",
        "cursor_in": bool(cursor), "limit": limit,
        "delivered": delivered, "eligible_count": None,
        "count_status": "unknown", "omitted_by_reason": omitted,
        "hidden_by_time": "not_measured", "scanned": scanned,
        "bytes_read": bytes_read, "page_bytes": page_bytes,
        "io_budget": max_io_bytes, "sql_steps_limit": max_vm_steps,
        "stop": stop or ("exhausted" if exhausted else None),
        "votes": "excluded_no_ingested_ts",
        "content_hash": content_hash}
    out = {"status": status, "items": items, "next_cursor": nxt,
           "exhausted": bool(exhausted and not more), "receipt": receipt}
    if status == "partial_budget":
        out["resumable"] = resumable
        if not resumable:
            out["reason"] = "budget_no_progress"   # aumentar orçamento; não repetir igual
    return out
