"""Ensaio finito offline do caçador em sombra (fase 0) — v2.

Contrato: plano v3 + precisões Dev A (12/11 13:18) + bloqueio Dev A
(12/11 14:33). Números fixos:
- 3 ciclos, cutoffs/seed fixos; fixtures base60 rotuladas sintéticas.
- Watchdog do FILHO: wall 600s cobrindo SETUP+FIXTURE+EXECUÇÃO; deadline
  5s/ciclo (interrompe, não só mede); lock de ciclo > 2s = falha.
- Watchdog do PAI: safety 900s por sessão (monotonic a partir do GO, NUNCA
  wall); timeout escreve STOP ANTES do reap; STOP sticky (primeiro vale);
  DRAIN 30s -> terminate 10s -> kill 5s; kill forçado NUNCA é sucesso;
  CLEANUP_UNCONFIRMED retém o handle e bloqueia a sessão seguinte.
- Handshake READY/GO/ACK/SENTINEL por IPC estrito: arquivo regular, sem
  symlink, JSON ÚNICO (extra data = inválido), cap de bytes, O_EXCL/0600,
  shape e tipos fechados; ACK correlato à sessão; resultado exige rc==0,
  reap confirmado "exited", ACK válido e SENTINEL ok.
- Root NOVO, absoluto, sem symlink no caminho, 0700; arquivos 0600;
  sem mkdir parents nem umask default. Uma sessão por tentativa.
- Filho isolado: python -I, env CURADO (PATH/HOME/TMPDIR/LANG/TZ explícitos,
  nada herdado), CLI estrita (só --root/--session/--scan; testflags NUNCA
  na CLI — hooks de teste chegam SÓ via GO.json escrito pelo pai).
- Sentinela ANTES de importar o módulo pai inteiro (bootstrap -c importa
  buy_sentinel, bloqueia rede e só então importa este módulo); superfície
  AST completa (inclui sweep_retest e filelock); mods_post DEPOIS do
  import real do caçador.
- Caps: DB(+WAL/SHM) 50MB checado por ciclo; root 60MB; IPC 1MB; dump
  canônico com cap de linhas e SOB o authorizer da fase auditada; relatório
  com cap de serialização; hashes com cap por arquivo.
- INSERT journal restrito a kinds enumerados em nível de RECORD
  (JournalKindGuard), além do authorizer em nível de operação.
- Métricas de ciclo entram no critério final (wall/cpu/lock/cutoffs).
- "Nenhum caminho de compra observado no ensaio fechado" (não é garantia).
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import math
import os
try:
    import resource
except ImportError:
    # Windows: sem 'resource'. Filho isolado (python -I) nao importa engine,
    # entao o fallback e local: CPU via process_time, RSS nao medido (0).
    from types import SimpleNamespace as _NS
    resource = _NS(RUSAGE_SELF=0, getrusage=lambda _w=0: _NS(
        ru_maxrss=0, ru_utime=time.process_time(), ru_stime=0.0))
import signal
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

# --- números do contrato ----------------------------------------------------
REHEARSAL_CYCLES = 3
REHEARSAL_SEED = 20261112
REHEARSAL_T0 = 1_700_000_100  # alinhado a buckets UTC de 900
REHEARSAL_BUCKETS900 = 250    # 250 barra900 = 3750 barra60 por par
WALL_LIMIT_S = 600            # filho: wall total (SETUP+FIXTURE+EXECUÇÃO)
CYCLE_DEADLINE_S = 5          # filho: deadline por ciclo (interrompe)
CYCLE_WALL_TOL_S = 1.0        # pai: folga máxima acima do deadline por ciclo
LOCK_WARN_S = 2.0             # filho/pai: lock de ciclo acima disso = falha
SAFETY_S = 900                # pai/filho: safety absoluto a partir do GO
DRAIN_S = 30                  # pai: wait indicando o estágio
TERMINATE_S = 10
KILL_S = 5
READY_DEADLINE_S = 120
POLL_S = 0.25                 # >= 0.2 (cap de polling)
DB_CAP_BYTES = 50 * 1024 * 1024
ROOT_CAP_BYTES = 60 * 1024 * 1024
IPC_CAP_BYTES = 1 * 1024 * 1024
REPORT_CAP_BYTES = 4 * 1024 * 1024
HASH_FILE_CAP_BYTES = 100 * 1024 * 1024
DUMP_ROW_CAP = 1_000_000
RC_ENOSPC = 77
RC_SENTINEL = 78

REPO_ROOT = Path(__file__).resolve().parents[2]

_CUTOFFS = tuple(REHEARSAL_T0 + (i + 1) * 900 for i in (249, 247, 245))
_HUNTER_KINDS = ("hunter_scan_receipt", "hunter_observation")
_ACK_KEYS = frozenset({
    "session", "status", "scan", "cycles_done", "receipts_written",
    "candles_digest_before", "candles_digest_after", "candles_inalteradas",
    "denied_ops", "metrics", "wall_total_s", "cpu_total_s", "db_bytes",
})
_ACK_STATUS = frozenset({"ok", "stopped", "failed"})
_METRIC_KEYS = frozenset({"cycle", "cutoff", "wall_s", "cpu_s", "lock_s"})
_SENTINEL_KEYS = frozenset({
    "session", "network_blocked", "env_denied_names", "modules_pre_import",
    "modules_post_import", "import_surface_violations", "ok", "frase",
})
_SENTINEL_PHRASE = "nenhum caminho de compra observado no ensaio fechado"

# Bootstrap do filho: sentinela ANTES de importar este módulo inteiro.
_CHILD_BOOTSTRAP = (
    "import sys\n"
    "sys.path.insert(0, %r)\n"
    "from engine.ops import buy_sentinel as _s\n"
    "_s.block_network()\n"
    "_pre = {'network_blocked': _s.network_canary(),"
    " 'mods_pre': _s.check_modules_loaded()}\n"
    "from engine.jobs import hunter_shadow_rehearsal as _m\n"
    "sys.exit(_m.child_entry(sys.argv[1:], _pre))\n"
)


class RehearsalError(RuntimeError):
    pass


class _CycleDeadline(Exception):
    pass


class _WallExceeded(Exception):
    pass


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_size(root: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                pass
    return total


def _db_size_bytes(db_path: Path) -> int:
    """DB + WAL + SHM (parciais contam no cap)."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += (db_path.parent / (db_path.name + suffix)).stat().st_size
        except OSError:
            pass
    return total


# --- IPC estrito (pai <-> filho) ---------------------------------------------
def _ipc_serialize(payload: dict) -> bytes:
    if not isinstance(payload, dict):
        raise RehearsalError("IPC payload deve ser dict")
    data = (json.dumps(payload, ensure_ascii=False, allow_nan=False)
            + "\n").encode()
    if len(data) > IPC_CAP_BYTES:
        raise RehearsalError("IPC acima do cap de %d bytes" % IPC_CAP_BYTES)
    return data


def _ipc_write(root: Path, name: str, payload: dict) -> None:
    """Escreve .part FECHADO (fsync) e publica com os.link EXCLUSIVO.
    .part pré-existente (resto de crash) ou final já publicado = erro
    fechado que PRESERVA TUDO: nenhum delete, overwrite ou retry de
    evidência. Nenhum leitor vê JSON parcial. ENOSPC: preserva o
    existente e encerra com rc 77 (SystemExit)."""
    data = _ipc_serialize(payload)
    final = root / name
    part = root / (name + ".part")
    try:
        fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # resto de crash = evidência: NUNCA apagar, sobrescrever ou retry
        raise RehearsalError("IPC .part pré-existente preservado: %s" % part)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            print("ENOSPC: preservando o existente; ensaio interrompido sem "
                  "garantia de abort limpo", file=sys.stderr)
            raise SystemExit(RC_ENOSPC)
        raise
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                print("ENOSPC: preservando o existente; ensaio interrompido "
                      "sem garantia de abort limpo", file=sys.stderr)
                raise SystemExit(RC_ENOSPC)
            raise
    finally:
        os.close(fd)
    try:
        os.link(str(part), str(final))  # publicação exclusiva
    except FileExistsError:
        # duplicata de publicação: preserva AMBOS (final antigo e .part
        # novo com o conteúdo rejeitado) — nada é removido silenciosamente
        raise RehearsalError("IPC duplicado preservado: %s" % final)
    os.unlink(str(part))  # publicação concluída: nome único


def _json_prescan(text: str, name: str) -> None:
    """Varredura ITERATIVA string-aware ANTES do json.loads: profundidade
    de colchetes > 32 é rejeitada aqui (2000 níveis cabem em 1MB e
    estourariam RecursionError dentro do parser). Não valida gramática —
    isso é do parser."""
    depth = 0
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch in "[{":
                depth += 1
                if depth > 32:
                    raise RehearsalError("IPC depth acima do cap: %s" % name)
            elif ch in "]}":
                depth -= 1


def _json_strict(raw: bytes, name: str) -> dict:
    """Decoder limitado: chave duplicada, NaN/Infinity e depth/nodes
    acima do cap são inválidos; raiz deve ser objeto. Pre-scan iterativo
    antes do decode; contagem de nós SEM recursão."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RehearsalError("IPC não é UTF-8 (%s): %s" % (name, exc))
    _json_prescan(text, name)

    def no_dup(pairs):
        keys = [k for k, _v in pairs]
        if len(set(keys)) != len(keys):
            raise ValueError("chave duplicada")
        return dict(pairs)

    def no_const(v):
        raise ValueError("não-finito: %s" % v)

    def no_float(s):
        v = float(s)
        if not math.isfinite(v):  # 1e999 passa RETO pelo parse_constant
            raise ValueError("não-finito: %s" % s)
        return v

    try:
        obj = json.loads(text, object_pairs_hook=no_dup,
                         parse_constant=no_const, parse_float=no_float)
    except (ValueError, RecursionError) as exc:
        raise RehearsalError("IPC JSON inválido (%s): %s" % (name, exc))
    if not isinstance(obj, dict):
        raise RehearsalError("IPC raiz não é objeto: %s" % name)
    nodes = 0
    stack = [(obj, 0)]
    while stack:
        o, depth = stack.pop()
        nodes += 1
        if type(o) is float and not math.isfinite(o):
            raise RehearsalError("IPC float não-finito: %s" % name)
        if depth > 32 or nodes > 10000:
            raise RehearsalError("IPC depth/nodes acima do cap: %s" % name)
        if isinstance(o, dict):
            stack.extend((v, depth + 1) for v in o.values())
        elif isinstance(o, list):
            stack.extend((v, depth + 1) for v in o)
    return obj


def _ipc_read(root: Path, name: str) -> dict | None:
    """Lê mensagem IPC FECHADA contra special files e corridas:
    lstat exige arquivo regular ANTES do open (FIFO/socket/device/
    symlink nunca chegam a abrir — open O_RDONLY em FIFO bloquearia
    indefinidamente); open com O_NOFOLLOW|O_NONBLOCK (janela lstat->open
    não bloqueia); fstat confere regular + MESMO dev/ino do lstat
    (troca entre lstat e open detectada) + nlink 1..2 (hardlink extra
    rejeitado); cap de bytes ANTES e DURANTE; rechecagem ao final;
    decoder limitado."""
    path = root / name
    try:
        lst = os.lstat(str(path))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RehearsalError("IPC não statá (%s): %s" % (name, exc))
    if not stat.S_ISREG(lst.st_mode):
        raise RehearsalError("IPC não é arquivo regular: %s" % path)
    if lst.st_size > IPC_CAP_BYTES:
        raise RehearsalError("IPC acima do cap: %s" % path)
    try:
        fd = os.open(str(path),
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None  # sumiu entre lstat e open
    except OSError as exc:
        raise RehearsalError("IPC não abre sem follow (%s): %s" % (name, exc))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise RehearsalError("IPC não é arquivo regular: %s" % path)
        if (st.st_dev, st.st_ino) != (lst.st_dev, lst.st_ino):
            raise RehearsalError("IPC trocado entre lstat e open: %s" % path)
        if not 1 <= st.st_nlink <= 2:
            raise RehearsalError("IPC com hardlink extra (nlink=%d): %s"
                                 % (st.st_nlink, path))
        if st.st_size > IPC_CAP_BYTES:
            raise RehearsalError("IPC acima do cap: %s" % path)
        raw = b""
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            raw += chunk
            if len(raw) > IPC_CAP_BYTES:
                raise RehearsalError("IPC acima do cap: %s" % path)
        st2 = os.fstat(fd)
        if (st2.st_size, st2.st_ino) != (st.st_size, st.st_ino):
            raise RehearsalError("IPC mudou durante a leitura: %s" % path)
    finally:
        os.close(fd)
    return _json_strict(raw, name)


def _ipc_exists(root: Path, name: str) -> bool:
    try:
        os.lstat(str(root / name))
        return True
    except FileNotFoundError:
        return False


# --- dump canônico (SEMPRE sob authorizer; cap de linhas) --------------------
def canonical_dump(conn: sqlite3.Connection, *, row_cap: int = DUMP_ROW_CAP) -> dict:
    """Dump LÓGICO canônico (ordenação estável, tipos), nunca bytes SQLite.
    Exige conexão já coberta por SqlAllowlist; cap de linhas por tabela."""
    count = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
    if count > row_cap:
        raise RehearsalError("dump de candles acima do cap: %d" % count)
    count = conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0]
    if count > row_cap:
        raise RehearsalError("dump de journal acima do cap: %d" % count)
    candles = conn.execute(
        "SELECT symbol, granularity_s, epoch, open, high, low, close"
        " FROM candles ORDER BY symbol, epoch").fetchall()
    journal = conn.execute(
        "SELECT ts, kind, payload FROM journal ORDER BY ts, kind, payload").fetchall()
    return {
        "candles": [list(r) for r in candles],
        "journal": [list(r) for r in journal],
    }


def _canonical_text(dump: dict) -> str:
    return json.dumps(dump, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _candles_digest(conn: sqlite3.Connection) -> str:
    """Digest só das candles: journal (recibos) pode mudar na fase auditada."""
    return _sha256_text(_canonical_text({"candles": canonical_dump(conn)["candles"]}))


def _post_mortem_conn(db_path: Path) -> sqlite3.Connection:
    """Leitura pós-mortem coberta pelo authorizer da fase EXECUÇÃO."""
    from engine.ops.sql_allowlist import SqlAllowlist
    conn = sqlite3.connect(str(db_path))
    SqlAllowlist("execution").install(conn)
    return conn


# --- fixtures (fase SETUP/FIXTURE do filho; determinísticas pelo seed) ------
def _bucket_rows(symbol, bucket, o, h, l, c):
    mid = (h + l) / 2
    rows = []
    for i in range(15):
        if i == 0:
            row = (o, o, o, o)
        elif i == 14:
            row = (c, c, c, c)
        else:
            row = (mid, h, l, mid)
        rows.append((symbol, 60, bucket + i * 60) + row)
    return rows


def _fixture_buckets(symbol, index):
    """[(bucket_epoch, o, h, l, c)] determinísticos. index = posição no
    universo ordenado: 0 = padrão plantado, 1 = cobertura insuficiente,
    2 = gap interno, demais = flat sem padrão."""
    t0 = REHEARSAL_T0
    n = REHEARSAL_BUCKETS900
    if index == 1:
        # só 30 barra900 (buckets 220..249) -> sem_dados (< 50)
        return [(t0 + i * 900, 1.0, 1.0, 1.0, 1.0) for i in range(220, n)]
    if index == 2:
        # gap interno: buckets 150..159 ausentes
        return [(t0 + i * 900, 1.0, 1.0, 1.0, 1.0) for i in range(n)
                if not 150 <= i <= 159]
    if index == 0:
        # sweep/retest plantado: extremos na janela de referência de todos os
        # cutoffs (buckets 100/102), sweep 243, retest 244, demais quietos
        out = []
        for i in range(n):
            if i == 100:
                out.append((t0 + i * 900, 1.0950, 1.1000, 1.0920, 1.0960))
            elif i == 102:
                out.append((t0 + i * 900, 1.0950, 1.0980, 1.0900, 1.0960))
            elif i == 243:
                out.append((t0 + i * 900, 1.0910, 1.0912, 1.0890, 1.0906))  # sweep
            elif i == 244:
                out.append((t0 + i * 900, 1.0905, 1.0911, 1.0898, 1.0907))  # retest
            elif i >= 226:
                out.append((t0 + i * 900, 1.0940, 1.0955, 1.0925, 1.0945))  # quiet
            else:
                out.append((t0 + i * 900, 1.0950, 1.0980, 1.0920, 1.0960))
        return out
    return [(t0 + i * 900, 1.0, 1.0, 1.0, 1.0) for i in range(n)]


FIXTURE_CANDLE_ROWS = (23 * REHEARSAL_BUCKETS900 + 30
                       + (REHEARSAL_BUCKETS900 - 10)) * 15  # idx0+22 flat, idx1, idx2


def expected_receipt_tally():
    """Tally esperado por ciclo e total (determinístico pelas fixtures)."""
    per_cycle = {"observado": 1, "sem_dados": 1, "gap": 1, "sem_padrao": 22,
                 "erro": 0, "skipped": 0}
    total = {k: v * REHEARSAL_CYCLES for k, v in per_cycle.items()}
    return per_cycle, total


# --- filho ------------------------------------------------------------------
def _validate_go(go: dict, session: str, now_mono: float):
    """GO correlato com deadline monotonic ABSOLUTO (CLOCK_MONOTONIC:
    mesmo epoch pai/filho). NUNCA renova no host, NUNCA usa wall
    para orçamento. Retorna (problemas, deadline_abs, hooks)."""
    problems = []
    if not isinstance(go, dict):
        return (["go.tipo"], None, {})
    if go.get("session") != session:
        problems.append("go.session")
    safety = go.get("safety_s")
    if type(safety) not in (int, float) or not math.isfinite(safety) \
            or safety <= 0 or safety > SAFETY_S:
        problems.append("go.safety_s")
    start_m = go.get("go_start_mono")
    dl = go.get("go_deadline_mono")
    for key, v in (("go_start_mono", start_m), ("go_deadline_mono", dl)):
        if type(v) not in (int, float) or not math.isfinite(v):
            problems.append("go.%s" % key)
    hooks = go.get("hooks") or {}
    if not isinstance(hooks, dict):
        problems.append("go.hooks")
    if problems:
        return (problems, None, {})
    if not start_m < dl or abs((dl - start_m) - float(safety)) > 1e-6:
        return (["go.deadline_incoerente"], None, {})
    if now_mono < start_m or now_mono > dl:
        # expirado OU clocks com epochs divergentes: recusa ANTES de trabalhar
        return (["go.expirado_ou_relogio_divergente"], None, {})
    return ([], dl, hooks)


def _child_fail(root: Path, session: str, reason: str, wall_start: float,
                cpu_start) -> int:
    """ACK de falha ANTES do fluxo normal (pré-READY ou fase inicial)."""
    ru = resource.getrusage(resource.RUSAGE_SELF)
    _ipc_write(root, "ACK.json", {
        "session": session, "status": "failed", "scan": "?",
        "cycles_done": 0, "receipts_written": 0,
        "candles_digest_before": "", "candles_digest_after": "",
        "candles_inalteradas": False, "denied_ops": [], "metrics": [],
        "wall_total_s": round(time.monotonic() - wall_start, 6),
        "cpu_total_s": round((ru.ru_utime + ru.ru_stime)
                             - (cpu_start.ru_utime + cpu_start.ru_stime), 6),
        "db_bytes": 0, "reason": reason,
    })
    return 1


def _wall_check(wall_start: float) -> None:
    if time.monotonic() - wall_start > WALL_LIMIT_S:
        raise _WallExceeded()


def _child_parse(argv):
    """CLI estrita do filho: só --root/--session/--scan. argparse rejeita
    extras (sem parse_known_args). Testflags NUNCA entram por aqui."""
    ap = argparse.ArgumentParser(prog="hunter_shadow_rehearsal --child")
    ap.add_argument("--root", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--scan", choices=("on", "off"), required=True)
    return ap.parse_args(argv)


def child_entry(argv, sentinel_pre: dict) -> int:
    """Entrada do filho (rede JÁ bloqueada pelo bootstrap -I -c)."""
    wall_start = time.monotonic()
    cpu_start = resource.getrusage(resource.RUSAGE_SELF)
    args = _child_parse(argv)
    root = Path(args.root)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise SystemExit("root inválido (absoluto, sem symlink, existente): %s" % root)
    leftovers = {p.name for p in root.iterdir()} - {"child.log", "tmp"}
    if leftovers:
        raise SystemExit("root de sessão reutilizado: %s (%s)"
                         % (root, sorted(leftovers)))

    from engine.ops import buy_sentinel as sentinel
    env_bad = sentinel.check_env(dict(os.environ))
    surface = sentinel.check_import_surface(str(REPO_ROOT))
    # imports REAIS do ensaio, SÓ depois da sentinela de rede/módulos
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    from engine.ops.sql_allowlist import JournalKindGuard, SqlAllowlist
    from engine.signals import hunter as hunter_mod
    mods_post = sentinel.check_modules_loaded()
    sentinel_ok = (bool(sentinel_pre.get("network_blocked"))
                   and not sentinel_pre.get("mods_pre") and not env_bad
                   and not surface and not mods_post)
    _ipc_write(root, "SENTINEL.json", {
        "session": args.session,
        "network_blocked": bool(sentinel_pre.get("network_blocked")),
        "env_denied_names": env_bad,
        "modules_pre_import": sentinel_pre.get("mods_pre", []),
        "modules_post_import": mods_post,
        "import_surface_violations": surface,
        "ok": sentinel_ok,
        "frase": _SENTINEL_PHRASE,
    })
    if not sentinel_ok:
        return RC_SENTINEL

    try:
        db_path = root / "rehearsal.db"
        conn = sqlite3.connect(str(db_path))
        os.chmod(str(db_path), 0o600)
        conn.isolation_level = None  # transações explícitas (BEGIN/COMMIT)
        denied_log = []
        # 3) fase SETUP (DDL/schema) — encerrada antes da auditada
        setup = SqlAllowlist("setup")
        setup.install(conn)
        conn.execute("BEGIN")
        conn.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
                     " open REAL, high REAL, low REAL, close REAL)")
        conn.execute("CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)")
        conn.execute("COMMIT")
        denied_log += setup.denied
        _wall_check(wall_start)
        # 4) fase FIXTURE (só INSERT candles) — encerrada antes da auditada
        fixture = SqlAllowlist("fixture")
        fixture.install(conn)
        conn.execute("BEGIN")
        for index, symbol in enumerate(sorted(FOREX_UNIVERSE_20261112)):
            rows = []
            for bucket, o, h, l, c in _fixture_buckets(symbol, index):
                rows += _bucket_rows(symbol, bucket, o, h, l, c)
            conn.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)", rows)
        conn.execute("COMMIT")
        denied_log += fixture.denied
        count = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
        if count != FIXTURE_CANDLE_ROWS:
            raise RehearsalError("fixture inconsistente: %d != %d linhas"
                                 % (count, FIXTURE_CANDLE_ROWS))
        if _db_size_bytes(db_path) > DB_CAP_BYTES:
            raise RehearsalError("DB_CAP excedido na fixture")
        _wall_check(wall_start)
        # 5) fase EXECUÇÃO (auditada): authorizer NUNCA desligado dentro da fase;
        # digests/dumps usam ESTA conexão coberta.
        execution = SqlAllowlist("execution")
        execution.install(conn)
        digest_before = _candles_digest(conn)
        _ipc_write(root, "READY.json", {"session": args.session,
                                        "cycles": REHEARSAL_CYCLES})
        # 6) espera GO (monotonic interno; deadline_abs de wall NUNCA é lido)
        go = None
        go_wait_deadline = time.monotonic() + SAFETY_S
        while time.monotonic() < go_wait_deadline:
            go = _ipc_read(root, "GO.json")
            if go is not None:
                break
            if _ipc_exists(root, "STOP.json"):
                break
            time.sleep(POLL_S)
        if go is None:
            status = "stopped" if _ipc_exists(root, "STOP.json") else "failed"
            return _child_fail(root, args.session,
                               "STOP antes do GO" if status == "stopped"
                               else "GO_TIMEOUT", wall_start, cpu_start)
        # GO com deadline monotonic ABSOLUTO do pai (mesmo epoch); sem
        # wall, sem renovação no host; expirado/divergente = recusa
        gproblems, go_deadline, hooks = _validate_go(go, args.session,
                                                     time.monotonic())
        if gproblems:
            return _child_fail(root, args.session,
                               "GO_INVALID:%s" % ",".join(gproblems),
                               wall_start, cpu_start)
        if hooks.get("hang") is True:  # só teste: ignora STOP de propósito
            while True:
                time.sleep(3600)
        stop_before = hooks.get("stop_before_cycle", -1)

        # 7) ciclos
        guard = JournalKindGuard(conn, _HUNTER_KINDS)

        def _alarm(_sig, _frame):
            raise _CycleDeadline()

        signal.signal(signal.SIGALRM, _alarm)
        metrics = []
        receipts_total = 0
        status = "ok"
        cycles_done = 0
        if args.scan == "on":
            for cycle, cutoff in enumerate(_CUTOFFS):
                if _ipc_exists(root, "STOP.json") or cycle == stop_before:
                    status = "stopped"
                    break
                if (time.monotonic() - wall_start > WALL_LIMIT_S
                        or time.monotonic() > go_deadline):
                    status = "failed"
                    break
                if _db_size_bytes(db_path) > DB_CAP_BYTES:
                    status = "failed"
                    break
                cycle_start = time.monotonic()
                ru0 = resource.getrusage(resource.RUSAGE_SELF)
                lock_s = -1.0  # inicializado: BEGIN que falha deixa -1
                signal.setitimer(signal.ITIMER_REAL, CYCLE_DEADLINE_S)
                try:
                    lock_start = time.monotonic()
                    conn.execute("BEGIN IMMEDIATE")
                    lock_s = time.monotonic() - lock_start
                    receipts_total += hunter_mod.run_hunter_cycle_with_receipts(
                        guard, now_epoch=cutoff, cutoff_epoch=cutoff,
                        session_id=args.session)
                    conn.execute("COMMIT")
                except _CycleDeadline:
                    conn.execute("ROLLBACK")
                    status = "failed"
                except (sqlite3.Error, ValueError, TypeError, KeyError,
                        OverflowError):
                    conn.execute("ROLLBACK")
                    status = "failed"
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                ru1 = resource.getrusage(resource.RUSAGE_SELF)
                metrics.append({
                    "cycle": cycle, "cutoff": cutoff,
                    "wall_s": round(time.monotonic() - cycle_start, 6),
                    "cpu_s": round((ru1.ru_utime + ru1.ru_stime)
                                   - (ru0.ru_utime + ru0.ru_stime), 6),
                    "lock_s": round(lock_s, 6),
                })
                if lock_s > LOCK_WARN_S:
                    status = "failed"
                if _db_size_bytes(db_path) > DB_CAP_BYTES:
                    status = "failed"
                cycles_done = cycle + 1
                if status != "ok":
                    break
        digest_after = _candles_digest(conn)
        denied_log += execution.denied
        conn.close()
        db_bytes = _db_size_bytes(db_path)

        ru_end = resource.getrusage(resource.RUSAGE_SELF)
        _ipc_write(root, "ACK.json", {
            "session": args.session,
            "status": status,
            "scan": args.scan,
            "cycles_done": cycles_done if args.scan == "on" else 0,
            "receipts_written": receipts_total,
            "candles_digest_before": digest_before,
            "candles_digest_after": digest_after,
            "candles_inalteradas": digest_before == digest_after,
            "denied_ops": [list(d) for d in denied_log],
            "metrics": metrics,
            "wall_total_s": round(time.monotonic() - wall_start, 6),
            "cpu_total_s": round((ru_end.ru_utime + ru_end.ru_stime)
                                 - (cpu_start.ru_utime + cpu_start.ru_stime), 6),
            "db_bytes": db_bytes,
        })
        return 0 if status in ("ok", "stopped") else 1
    except _WallExceeded:
        return _child_fail(root, args.session, "WALL_EXCEDIDO", wall_start,
                           cpu_start)


# --- validação de IPC do pai (shape/tipos FECHADOS) --------------------------
def _valid_hex64(v) -> bool:
    return (isinstance(v, str) and len(v) == 64
            and all(c in "0123456789abcdef" for c in v))


def _validate_ready(ready: dict, session: str) -> list:
    problems = []
    if set(ready.keys()) != {"session", "cycles"}:
        problems.append("ready.keys")
    if ready.get("session") != session:
        problems.append("ready.session")
    if ready.get("cycles") != REHEARSAL_CYCLES:
        problems.append("ready.cycles")
    return problems


def _validate_sentinel(sent: dict, session: str) -> list:
    problems = []
    if not isinstance(sent, dict) or set(sent.keys()) != _SENTINEL_KEYS:
        return ["sentinel.keys"]
    if sent["session"] != session:
        problems.append("sentinel.session")
    if sent["ok"] is not True:
        problems.append("sentinel.ok")
    if sent["network_blocked"] is not True:
        problems.append("sentinel.network")
    for key in ("env_denied_names", "modules_pre_import",
                "modules_post_import", "import_surface_violations"):
        if sent[key] != []:
            problems.append("sentinel.%s" % key)
    if sent["frase"] != _SENTINEL_PHRASE:
        problems.append("sentinel.frase")
    return problems


def _num_ok(v, lo, hi) -> bool:
    """Número EXATO (bool não é número), finito, dentro dos bounds."""
    return type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi


def _validate_metric(m, index: int) -> list:
    problems = []
    if not isinstance(m, dict) or set(m.keys()) != _METRIC_KEYS:
        return ["metric.keys"]
    if type(m["cycle"]) is not int or m["cycle"] != index:
        problems.append("metric.cycle")
    if type(m["cutoff"]) is not int or m["cutoff"] not in _CUTOFFS:
        problems.append("metric.cutoff")
    if not _num_ok(m["wall_s"], 0, CYCLE_DEADLINE_S + CYCLE_WALL_TOL_S):
        problems.append("metric.wall_s")
    if not _num_ok(m["cpu_s"], 0, WALL_LIMIT_S):
        problems.append("metric.cpu_s")
    if type(m["lock_s"]) in (int, float) and math.isfinite(m["lock_s"]):
        if m["lock_s"] != -1 and not 0 <= m["lock_s"] <= LOCK_WARN_S:
            problems.append("metric.lock_s")
    else:
        problems.append("metric.lock_s")
    return problems


def _validate_ack(ack: dict, session: str, scan: str) -> list:
    """ACK correlato e FECHADO: chaves exatas, tipos, enums, coerência."""
    problems = []
    if not isinstance(ack, dict) or set(ack.keys()) != _ACK_KEYS:
        return ["ack.keys"]
    if ack["session"] != session:
        problems.append("ack.session")
    if ack["scan"] != scan:
        problems.append("ack.scan")
    if ack["status"] not in _ACK_STATUS:
        problems.append("ack.status")
    if type(ack["cycles_done"]) is not int or not 0 <= ack["cycles_done"] <= REHEARSAL_CYCLES:
        problems.append("ack.cycles_done")
    if type(ack["receipts_written"]) is not int or ack["receipts_written"] < 0:
        problems.append("ack.receipts_written")
    for key in ("candles_digest_before", "candles_digest_after"):
        if not _valid_hex64(ack[key]):
            problems.append("ack.%s" % key)
    if type(ack["candles_inalteradas"]) is not bool:
        problems.append("ack.candles_inalteradas")
    if not isinstance(ack["denied_ops"], list) or not all(
            isinstance(d, list) and len(d) == 3 for d in ack["denied_ops"]):
        problems.append("ack.denied_ops")
    if not isinstance(ack["metrics"], list):
        problems.append("ack.metrics")
    else:
        for i, m in enumerate(ack["metrics"]):
            problems += _validate_metric(m, i)
    for key in ("wall_total_s", "cpu_total_s"):
        if not _num_ok(ack[key], 0, WALL_LIMIT_S):
            problems.append("ack.%s" % key)
    if type(ack["db_bytes"]) is not int or not 0 <= ack["db_bytes"] <= DB_CAP_BYTES:
        problems.append("ack.db_bytes")
    # coerência
    expected = REHEARSAL_CYCLES if scan == "on" else 0
    if ack["status"] == "ok" and ack.get("cycles_done") != expected:
        problems.append("ack.cycles_done_incoerente")
    if ack["status"] == "ok" and isinstance(ack.get("metrics"), list):
        # lock -1 = BEGIN não observado: incompatível com ciclo concluído ok
        if any(isinstance(m, dict) and m.get("lock_s") == -1
               for m in ack["metrics"]):
            problems.append("ack.lock_nao_observado")
    if isinstance(ack.get("metrics"), list) and \
            len(ack["metrics"]) != ack.get("cycles_done", -1):
        problems.append("ack.metrics_len")
    if isinstance(ack.get("metrics"), list):
        if [m.get("cutoff") for m in ack["metrics"]
                if isinstance(m, dict)] != list(_CUTOFFS[:len(ack["metrics"])]):
            problems.append("ack.metrics_cutoffs")
    return problems


# --- registry de handles retidos (cleanup posterior) -------------------------
_RETAINED = []  # [{"session","root","reason","proc"}]; proc NUNCA exposto no relatório


def _retain(session: str, root, reason: str, proc) -> None:
    _RETAINED.append({"session": session, "root": str(root),
                      "reason": reason, "proc": proc})


def retained_handles() -> list:
    """Handles retidos SEM o objeto proc (seguro para relatório)."""
    return [{"session": r["session"], "root": r["root"], "reason": r["reason"]}
            for r in _RETAINED]


def cleanup_retained(timings=None) -> list:
    """Tenta recolher os handles retidos (terminate->kill->wait). Remove
    os confirmados; devolve os que seguem unconfirmed (handles mantidos)."""
    t = {"drain": 1.0, "terminate": 5.0, "kill": 2.0}
    if timings:
        t.update(timings)
    remaining = []
    for r in _RETAINED:
        proc = r["proc"]
        confirmed = False
        if proc is not None:
            for action in ("wait", "terminate", "kill"):
                try:
                    if action == "wait":
                        proc.wait(timeout=t["drain"])
                    elif action == "terminate":
                        proc.terminate()
                        proc.wait(timeout=t["terminate"])
                    else:
                        proc.kill()
                        proc.wait(timeout=t["kill"])
                    confirmed = True
                    break
                except (subprocess.TimeoutExpired, OSError):
                    continue
        if not confirmed:
            remaining.append(r)
    _RETAINED[:] = remaining
    return [{"session": r["session"], "root": r["root"], "reason": r["reason"]}
            for r in remaining]


# --- pai: owner de sessão ----------------------------------------------------
class SessionOwner:
    """Dono EXCLUSIVO do filho: retém handle/estado, nunca 2º filho,
    STOP sticky, reap escalonado confirmado. Nada é apagado."""

    def __init__(self, parent_root: Path, mode: str, timings: dict, popen):
        self.mode = mode
        self.session = "rehearsal-%s" % mode
        self.root = parent_root / ("session-%s" % mode)
        self.timings = timings
        self.popen = popen
        self.proc = None          # handle RETIDO até reap confirmado (e depois)
        self.started = False
        self.stop_written = False
        self.reaped = False
        self.reap_stage = None

    def start(self) -> None:
        if self.started:
            raise RehearsalError("segundo filho proibido (owner único)")
        self.started = True
        os.mkdir(str(self.root), 0o700)
        os.mkdir(str(self.root / "tmp"), 0o700)
        log_fd = os.open(str(self.root / "child.log"),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        argv = [sys.executable, "-I", "-c",
                _CHILD_BOOTSTRAP % str(REPO_ROOT),
                "--root", str(self.root), "--session", self.session,
                "--scan", self.mode]
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin",
               "HOME": str(self.root),
               "TMPDIR": str(self.root / "tmp"),
               "LANG": "C.UTF-8", "TZ": "UTC"}  # curado: NADA herdado
        try:
            self.proc = self.popen(argv, env=env, cwd=str(REPO_ROOT),
                                   stdout=log_fd, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL)
        except BaseException:
            os.close(log_fd)
            self.proc = None
            raise RehearsalError("START_UNCONFIRMED: Popen falhou")
        os.close(log_fd)  # o filho herdou uma cópia; a do pai não fica aberta

    def write_stop(self, reason: str) -> None:
        """STOP sticky: o PRIMEIRO STOP vale; reescrita é ignorada."""
        if self.stop_written or _ipc_exists(self.root, "STOP.json"):
            self.stop_written = True
            return
        _ipc_write(self.root, "STOP.json",
                   {"session": self.session, "reason": reason})
        self.stop_written = True

    def reap(self) -> tuple:
        """wait(DRAIN) -> terminate(TERM) -> kill(KILL) -> wait. Retorna
        (estágio, reaped). Kill forçado NUNCA é sucesso; OSError (ex.
        ProcessLookup) NÃO escapa: escala e, no limite, CLEANUP_UNCONFIRMED
        com handle RETIDO no registry."""
        if self.proc is None:
            self.reap_stage, self.reaped = ("no_handle", False)
            return self.reap_stage, self.reaped
        try:
            self.proc.wait(timeout=self.timings["drain"])
            self.reap_stage, self.reaped = ("exited", True)
            return self.reap_stage, self.reaped
        except (subprocess.TimeoutExpired, OSError):
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=self.timings["terminate"])
            self.reap_stage, self.reaped = ("terminated", True)
            return self.reap_stage, self.reaped
        except (subprocess.TimeoutExpired, OSError):
            pass
        try:
            self.proc.kill()
            self.proc.wait(timeout=self.timings["kill"])
            self.reap_stage, self.reaped = ("killed", True)
        except (subprocess.TimeoutExpired, OSError):
            self.reap_stage, self.reaped = ("cleanup_unconfirmed", False)
        if not self.reaped:
            _retain(self.session, self.root, "cleanup_unconfirmed", self.proc)
        return self.reap_stage, self.reaped

    def collect(self, interrupted) -> dict:
        """Ciclo de vida completo: READY -> SENTINEL -> recheck sinal ->
        GO -> ACK -> STOP-antes-do-reap -> validação fechada (rc0 + ACK
        correlato + SENTINEL ok). ok NUNCA sobrevive a sinal/STOP do pai.
        BaseException (incl. KeyboardInterrupt/SystemExit) recolhe o filho."""
        outcome = {"session": self.session, "mode": self.mode,
                   "root": str(self.root)}
        try:
            self.start()
        except BaseException as exc:
            _retain(self.session, self.root,
                    "start_unconfirmed: %s" % exc, self.proc)
            outcome.update(status="failed", reason=str(exc),
                           reap_stage="no_handle", reaped=False)
            return outcome
        try:
            # READY
            ready = None
            deadline = time.monotonic() + self.timings["ready_deadline"]
            while time.monotonic() < deadline and interrupted["sig"] is None:
                ready = _ipc_read(self.root, "READY.json")
                if ready is not None:
                    break
                if self.proc.poll() is not None:
                    break
                time.sleep(self.timings["poll"])
            problems = _validate_ready(ready, self.session) if ready else ["ready.ausente"]
            if problems:
                self.write_stop("READY_INVALID")
                stage, reaped = self.reap()
                try:
                    ack = _ipc_read(self.root, "ACK.json")  # diagnóstico
                except RehearsalError:
                    ack = None
                outcome.update(status="failed",
                               reason="READY_INVALID:%s" % ",".join(problems),
                               ack_prematuro=ack, reap_stage=stage, reaped=reaped)
                return outcome
            # SENTINEL validado ANTES de aceitar qualquer resultado
            sent = _ipc_read(self.root, "SENTINEL.json")
            sproblems = _validate_sentinel(sent, self.session) if sent else ["sentinel.ausente"]
            if sproblems:
                self.write_stop("SENTINEL_INVALID")
                stage, reaped = self.reap()
                outcome.update(status="failed",
                               reason="SENTINEL_INVALID:%s" % ",".join(sproblems),
                               reap_stage=stage, reaped=reaped)
                return outcome
            outcome["sentinel_ok"] = True
            # recheck de sinal DEPOIS de validar READY/SENTINEL, ANTES do GO
            if interrupted["sig"] is not None:
                self.write_stop("SIG%d" % interrupted["sig"])
                stage, reaped = self.reap()
                outcome.update(status="failed", reason="INTERROMPIDO_POR_SINAL",
                               reap_stage=stage, reaped=reaped)
                return outcome
            # GO: deadline monotonic ABSOLUTO; o orçamento começa ANTES
            # da escrita e nunca é renovado (sem wall em orçamento)
            go_start_mono = time.monotonic()
            go_deadline = go_start_mono + float(self.timings["safety"])
            _ipc_write(self.root, "GO.json", {
                "session": self.session,
                "safety_s": self.timings["safety"],
                "go_start_mono": go_start_mono,
                "go_deadline_mono": go_deadline,
                "hooks": self.timings.get("test_hooks") or {},
            })
            # ACK com budget de tamanho (DB/WAL/SHM/tmp/logs/relatório)
            ack = None
            while time.monotonic() < go_deadline and interrupted["sig"] is None:
                ack = _ipc_read(self.root, "ACK.json")
                if ack is not None:
                    break
                if _dir_size(self.root) > ROOT_CAP_BYTES:
                    self.write_stop("ROOT_CAP")
                if self.proc.poll() is not None and not _ipc_exists(self.root, "ACK.json"):
                    break
                time.sleep(self.timings["poll"])
            # cap de ROOT conferido OBRIGATORIAMENTE na chegada do ACK:
            # verificação independente do pai, NUNCA depende do ACK
            if ack is not None and _dir_size(self.root) > ROOT_CAP_BYTES:
                self.write_stop("ROOT_CAP")
            # timeout/sem ACK: STOP ANTES do reap (sticky, escalonado)
            if ack is None:
                self.write_stop("SAFETY_TIMEOUT_OU_SEM_ACK")
            stage, reaped = self.reap()
            rc = self.proc.returncode if reaped else None
            outcome.update(reap_stage=stage, reaped=reaped, rc=rc)
            if not reaped:
                outcome.update(status="failed", reason="CLEANUP_UNCONFIRMED")
                return outcome
            if stage != "exited":
                outcome.update(status="failed", reason="forced_reap_%s" % stage)
                return outcome
            if rc != 0:
                outcome.update(status="failed", reason="RC_NAO_ZERO:%s" % rc,
                               ack=ack)
                return outcome
            if ack is None:
                outcome.update(status="failed", reason="SEM_ACK")
                return outcome
            aproblems = _validate_ack(ack, self.session, self.mode)
            if aproblems:
                outcome.update(status="failed",
                               reason="ACK_INVALID:%s" % ",".join(aproblems),
                               ack=ack)
                return outcome
            # ROOT_CAP prevalece sobre ok (e sobre o STOP que ele mesmo
            # gerou): rechecagem pós reap/decode/validação, com evidência
            if _dir_size(self.root) > ROOT_CAP_BYTES:
                outcome.update(status="failed", reason="ROOT_CAP", ack=ack)
                return outcome
            # ok NUNCA sobrevive a sinal nem a STOP do pai
            if interrupted["sig"] is not None or self.stop_written:
                outcome.update(status="failed",
                               reason="INTERROMPIDO_OU_STOP_DO_PAI", ack=ack)
                return outcome
            # sucesso conferido contra o DEADLINE ABSOLUTO após reap +
            # decode + sentinel + validação final (não só no loop pré-ACK)
            if time.monotonic() > go_deadline:
                outcome.update(status="failed",
                               reason="DEADLINE_ABSOLUTO_EXCEDIDO", ack=ack)
                return outcome
            outcome.update(status=ack["status"], ack=ack, ack_valido=True)
            return outcome
        except BaseException:
            # NUNCA perder o filho: STOP sticky + reap escalonado no erro
            try:
                self.write_stop("ERRO_PAI")
            except BaseException:
                pass
            stage, reaped = self.reap()
            outcome.update(status="failed", reason="EXCECAO_PAI",
                           reap_stage=stage, reaped=reaped)
            return outcome
        finally:
            self.reap_stage = self.reap_stage or outcome.get("reap_stage")
            self.reaped = self.reaped or bool(outcome.get("reaped"))


def _check_parent_root(parent_root) -> Path:
    """Root do ensaio: NOVO, absoluto, sem symlink no caminho, 0700,
    sem mkdir parents nem umask default."""
    parent = Path(parent_root)
    if not parent.is_absolute():
        raise RehearsalError("parent_root deve ser absoluto: %s" % parent)
    if os.path.lexists(str(parent)):
        raise RehearsalError("parent_root já existe: %s (root NOVO, nunca "
                             "reutilizado)" % parent)
    resolved = os.path.realpath(str(parent.parent))
    if resolved != str(parent.parent):
        raise RehearsalError("symlink no caminho de %s" % parent)
    os.mkdir(str(parent), 0o700)
    return parent


def run_rehearsal(repo_root, parent_root, *, popen=subprocess.Popen,
                  timings: dict | None = None, tree_id: str = "") -> dict:
    """Ensaio completo: sessões ON e OFF (roots novos), baseline lógico,
    relatório durável. NUNCA apaga nada; falha preserva tudo com hashes.
    OFF não inicia se ON terminou unconfirmed."""
    base = {
        "poll": POLL_S, "ready_deadline": READY_DEADLINE_S, "safety": SAFETY_S,
        "drain": DRAIN_S, "terminate": TERMINATE_S, "kill": KILL_S,
        "test_hooks": {},
    }
    if timings:
        base.update(timings)
    parent = _check_parent_root(parent_root)
    report = {"schema": "omnidayt.hunter_rehearsal.v1", "tree": tree_id,
              "seed": REHEARSAL_SEED, "cutoffs": list(_CUTOFFS),
              "cycles": REHEARSAL_CYCLES,
              "orcamentos": {"wall_s": WALL_LIMIT_S, "cycle_deadline_s": CYCLE_DEADLINE_S,
                             "safety_s": base["safety"],
                             "db_cap_bytes": DB_CAP_BYTES,
                             "root_cap_bytes": ROOT_CAP_BYTES,
                             "ipc_cap_bytes": IPC_CAP_BYTES},
              "comparavel_exclui": ["wallclock", "duracoes", "pid", "UUID"],
              "frase_sentinela": _SENTINEL_PHRASE}
    owners = []
    sessions = {}
    interrupted = {"sig": None}  # handler SÓ seta o escalar do 1º sinal
    old_handlers = {}

    def _handler(signum, _frame):
        if interrupted["sig"] is None:
            interrupted["sig"] = signum  # o loop processa; NADA mais aqui

    for sig in (signal.SIGINT, signal.SIGTERM):
        old_handlers[sig] = signal.signal(sig, _handler)
    try:
        for mode in ("on", "off"):
            if interrupted["sig"] is not None:
                sessions[mode] = {"status": "skipped",
                                  "motivo": "sinal SIG%d recebido"
                                            % interrupted["sig"],
                                  "reaped": False}
                continue
            owner = SessionOwner(parent, mode, base, popen)
            owners.append(owner)
            sessions[mode] = owner.collect(interrupted)
            if not sessions[mode].get("reaped"):
                # CLEANUP_UNCONFIRMED/START: a sessão seguinte NÃO inicia
                seguinte = "off" if mode == "on" else None
                if seguinte is not None:
                    sessions[seguinte] = {
                        "status": "skipped",
                        "motivo": "sessão %s unconfirmed (handle retido)" % mode,
                        "reaped": False}
                break
    finally:
        for owner in owners:
            if owner.proc is not None and owner.proc.poll() is None:
                try:
                    owner.write_stop("PARENT_SHUTDOWN")
                except BaseException:
                    pass
                owner.reap()
        for sig, h in old_handlers.items():
            signal.signal(sig, h)
    report["sessions"] = sessions
    report["handles_retidos"] = retained_handles()
    if interrupted["sig"] is not None:
        report["interrompido_por_sinal"] = True

    # baseline lógico canônico (só se ambas as sessões terminaram ok)
    baseline = {"comparado": False, "motivo": "sessões não concluídas"}
    on, off = sessions.get("on", {}), sessions.get("off", {})
    if on.get("status") == "ok" and off.get("status") == "ok":
        conn_on = _post_mortem_conn(Path(on["root"]) / "rehearsal.db")
        try:
            dump_on = canonical_dump(conn_on)
        finally:
            conn_on.close()
        conn_off = _post_mortem_conn(Path(off["root"]) / "rehearsal.db")
        try:
            dump_off = canonical_dump(conn_off)
        finally:
            conn_off.close()
        journal_on = [r for r in dump_on["journal"] if r[1] not in _HUNTER_KINDS]
        journal_off = dump_off["journal"]
        baseline = {
            "comparado": True,
            "candles_identicos": dump_on["candles"] == dump_off["candles"],
            "journal_igual_fora_hunter": journal_on == journal_off,
            "journal_off_vazio": journal_off == [],
            "linhas_hunter_on": len(dump_on["journal"]) - len(journal_on),
        }
        baseline["ok"] = (baseline["candles_identicos"]
                          and baseline["journal_igual_fora_hunter"])
    report["baseline"] = baseline

    # tally de recibos (sessão ON; leitura sob authorizer execution)
    tally = {}
    if on.get("status") == "ok":
        conn = _post_mortem_conn(Path(on["root"]) / "rehearsal.db")
        try:
            for row in conn.execute(
                    "SELECT json_extract(payload,'$.result'), COUNT(*) FROM journal"
                    " WHERE kind='hunter_scan_receipt' GROUP BY 1"):
                tally[row[0]] = row[1]
        finally:
            conn.close()
    _per, total_esperado = expected_receipt_tally()
    report["receipts"] = {"por_resultado": tally, "esperado": total_esperado,
                          "confere": tally == {k: v for k, v in total_esperado.items() if v}}
    ack_on = on.get("ack") or {}
    report["integridade"] = {
        "candles_inalteradas": ack_on.get("candles_inalteradas"),
        "denied_ops": ack_on.get("denied_ops", []),
        "denied_count": len(ack_on.get("denied_ops", [])),
    }
    report["metricas_verificadas"] = all(
        s.get("ack_valido") for s in sessions.values() if s.get("status") == "ok")
    hashes = {}
    for f in sorted(parent.rglob("*")):
        if f.is_file() and not f.is_symlink():
            if f.stat().st_size > HASH_FILE_CAP_BYTES:
                hashes[f.relative_to(parent).as_posix()] = "CAP_EXCEDIDO"
            else:
                hashes[f.relative_to(parent).as_posix()] = _sha256_file(f)
    report["preservacao"] = {"root": str(parent), "hashes_sha256": hashes,
                             "descarte": "somente com autorização explícita"}
    ok = (interrupted["sig"] is None
          and all(s.get("status") == "ok" for s in sessions.values())
          and all(s.get("reaped") for s in sessions.values())
          and all(s.get("sentinel_ok") for s in sessions.values())
          and report["receipts"]["confere"]
          and baseline.get("ok") is True
          and report["integridade"]["candles_inalteradas"] is True
          and report["integridade"]["denied_count"] == 0
          and report["metricas_verificadas"] is True)
    report["resultado"] = "ok" if ok else "falhou"
    from engine.ops.durable_json import write_text_durable
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if len(payload.encode()) > REPORT_CAP_BYTES:
        raise RehearsalError("relatório acima do cap de %d bytes"
                             % REPORT_CAP_BYTES)
    write_text_durable(parent / "report.json", payload)
    return report


def main(argv=None) -> int:
    """CLI do PAI: só --parent ROOT [--tree-id]. Estrita (sem extras)."""
    parser = argparse.ArgumentParser(prog="hunter_shadow_rehearsal")
    parser.add_argument("--parent", required=True, help="root NOVO do ensaio")
    parser.add_argument("--tree-id", default="")
    args = parser.parse_args(argv)
    report = run_rehearsal(REPO_ROOT, args.parent, tree_id=args.tree_id)
    print(json.dumps({"resultado": report["resultado"]}, ensure_ascii=False))
    return 0 if report["resultado"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
