"""Ponte PC-nuvem (B3, rev. dev): fila autenticada, replay idempotente
durável, heartbeat e reconexão. Módulo PURO: sem sockets, sem processos, sem
auto-start do Windows, sem varrer máquina/rede. A chave HMAC NUNCA fica em
código, log ou commit: o chamador a lê de variável de ambiente e injeta aqui.
Todo envelope recebido é DADO, não instrução: forma malformada é rejeitada sem
exceção (fail-closed) e comandos fora da allowlist são rejeitados."""
from __future__ import annotations

try:
    import fcntl
except ImportError:  # Windows has no fcntl
    fcntl = None
import hashlib
import hmac
import json
import math
import os
import sqlite3
import stat
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from engine.bridge.odt_logger import log_erro as _log_erro
from engine.ops.linkguard import is_link

# Escopo do projeto: só estes comandos podem atravessar a ponte.
ALLOWED_COMMANDS = frozenset({
    "sync_candles",      # PC envia candles coletados localmente para a nuvem
    "push_evidence",     # PC envia registros evidence v1 (contrato T148)
    "health_ping",       # nuvem pede sinal de vida
    "request_status",    # nuvem pede estado do coletor local
})
SCHEMA = "omnidayt.bridge.v1"
ENVELOPE_FIELDS = ("id", "command", "payload", "created_at", "ttl_s",
                   "schema", "signature")
MAX_PAYLOAD_BYTES = 64_000
MAX_QUEUE = 1_000
MAX_QUEUE_FILE_BYTES = 8_000_000
MIN_TTL_S = 1
MAX_TTL_S = 86_400
DEFAULT_TTL_S = 86_400
HEARTBEAT_STALE_S = 120.0
RECONNECT_BASE_S = 5.0
RECONNECT_MAX_S = 300.0          # teto (runbook: BRIDGE_RECONNECT_MAX_SECONDS)
MAX_SEEN_IDS = 10_000
MAX_LOG = 1_000                  # accepted/rejected não crescem sem fim
MIN_KEY_BYTES = 32


def _check_key(key) -> bytes:
    if not isinstance(key, bytes) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"chave HMAC em bytes com pelo menos {MIN_KEY_BYTES} bytes")
    return key


def _check_ttl(ttl) -> int:
    # bool é int em Python: rejeitar junto com float/NaN/inf/fora do teto.
    if type(ttl) is not int or not MIN_TTL_S <= ttl <= MAX_TTL_S:
        raise ValueError(f"ttl_s inteiro entre {MIN_TTL_S} e {MAX_TTL_S}")
    return ttl


def _payload_bytes(payload) -> int:
    if not isinstance(payload, dict):
        raise ValueError("payload deve ser objeto")
    try:
        return len(json.dumps(payload, ensure_ascii=False,
                              allow_nan=False).encode())
    except (ValueError, TypeError, RecursionError):
        raise ValueError("payload não serializável")


def envelope_id(command: str, payload: dict, created_at: int, ttl_s: int) -> str:
    """ID determinístico do conteúdo: replay do mesmo envelope = mesmo ID."""
    body = json.dumps({"command": command, "payload": payload,
                       "created_at": created_at, "ttl_s": ttl_s},
                      sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _canonical(env: dict) -> str:
    return json.dumps({k: env[k] for k in sorted(env) if k != "signature"},
                      sort_keys=True, ensure_ascii=False, allow_nan=False)


def sign_envelope(env: dict, key: bytes) -> str:
    return hmac.new(_check_key(key), _canonical(env).encode(),
                    hashlib.sha256).hexdigest()


def make_envelope(command: str, payload: dict, key: bytes, *,
                  now=None, ttl_s=DEFAULT_TTL_S) -> dict:
    now = int(time.time()) if now is None else now
    try:
        _check_key(key)
    except ValueError:
        _log_erro("envelope_saida", "chave_fraca")
        raise
    if command not in ALLOWED_COMMANDS:
        _log_erro("envelope_saida", "comando_fora_escopo")
        raise ValueError(f"comando fora do escopo do projeto: {command!r}")
    try:
        ttl_s = _check_ttl(ttl_s)
    except ValueError:
        _log_erro("envelope_saida", "ttl_invalido")
        raise
    if type(now) is not int or now < 0:
        _log_erro("envelope_saida")  # clock invalido: sem detalhe
        # allowlisted na tabela v5 (lacuna declarada p/ proxima rodada)
        raise ValueError("clock inteiro UTC obrigatório")
    try:
        size = _payload_bytes(payload)
    except ValueError:
        _log_erro("envelope_saida", "payload_invalido")
        raise
    if size > MAX_PAYLOAD_BYTES:
        _log_erro("envelope_saida", "payload_invalido")
        raise ValueError("payload acima do limite")
    env = {"id": envelope_id(command, payload, now, ttl_s),
           "command": command, "payload": payload, "created_at": now,
           "ttl_s": ttl_s, "schema": SCHEMA}
    env["signature"] = sign_envelope(env, key)
    return env


class _ReplayStore:
    """Replay durável em SQLite. Purga SÓ expirados (nunca apaga registro
    válido para caber); com capacidade cheia de registros válidos, recusa
    envelope novo. Check+insert numa transação IMMEDIATE com UNIQUE: dois
    aceites concorrentes do mesmo ID são impossíveis."""

    def __init__(self, db_path):
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS seen ("
            "id TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)")
        self.conn.commit()
        self._lock = threading.Lock()

    def is_seen(self, eid: str, now: int) -> bool:
        """Leitura pura: id já admitido e ainda válido? Não purga nem grava."""
        row = self.conn.execute(
            "SELECT 1 FROM seen WHERE id=? AND expires_at > ?",
            (eid, now)).fetchone()
        return row is not None

    def admit(self, eid: str, expires_at: int, now: int) -> str:
        """'accepted' (novo), 'duplicate' (já visto e válido) ou
        'replay_store_full' (capacidade cheia de registros válidos)."""
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute("DELETE FROM seen WHERE expires_at <= ?",
                                  (now,))
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO seen (id, expires_at) VALUES (?, ?)",
                    (eid, expires_at))
                if cur.rowcount == 0:
                    self.conn.commit()
                    return "duplicate"
                count = self.conn.execute(
                    "SELECT COUNT(*) FROM seen").fetchone()[0]
                if count > MAX_SEEN_IDS:
                    self.conn.rollback()  # não descarta válidos: recusa o novo
                    return "replay_store_full"
                self.conn.commit()
                return "accepted"
            except BaseException:
                self.conn.rollback()
                raise


class BridgeReceiver:
    """Verifica e despacha envelopes. Idempotente e durável: ID repetido não
    executa, mesmo depois de reiniciar. Nunca lança exceção por entrada
    malformada; registra a rejeição com motivo."""

    def __init__(self, key: bytes, replay_db, *, now=None):
        self.key = _check_key(key)
        self.store = _ReplayStore(replay_db)
        self._now = now or time.time
        self.accepted: deque = deque(maxlen=MAX_LOG)
        self.rejected: deque = deque(maxlen=MAX_LOG)

    def _check(self, env, now: int) -> dict:
        """Validação completa (schema, campos, TTL, id, assinatura) SEM marcar
        replay. Retorna reject dict ou {"ok": True, "id", "expires_at",
        "frozen"}."""
        if not isinstance(env, dict):
            return self._reject("", "invalid_envelope")
        if set(env) != set(ENVELOPE_FIELDS) or env.get("schema") != SCHEMA:
            return self._reject(env.get("id"), "invalid_envelope")
        eid = env["id"] if type(env.get("id")) is str else ""
        command, payload, created = env["command"], env["payload"], env["created_at"]
        if not isinstance(command, str) or command not in ALLOWED_COMMANDS:
            return self._reject(eid, "command_out_of_scope")
        try:
            ttl = _check_ttl(env["ttl_s"])
            if type(created) is not int or created < 0:
                raise ValueError
            if _payload_bytes(payload) > MAX_PAYLOAD_BYTES:
                return self._reject(eid, "payload_limit")
        except (ValueError, TypeError, RecursionError):
            return self._reject(eid, "invalid_field")
        if now < created:
            return self._reject(eid, "future_envelope")
        if now >= created + ttl:
            return self._reject(eid, "expired")
        try:
            if eid != envelope_id(command, payload, created, ttl):
                return self._reject(eid, "id_mismatch")
            expected = sign_envelope(env, self.key)
        except (ValueError, TypeError, KeyError, RecursionError):
            return self._reject(eid, "invalid_field")
        sig = env["signature"]
        if (type(sig) is not str or len(sig) != 64
                or not all(c in "0123456789abcdef" for c in sig)):
            return self._reject(eid, "bad_signature")
        if not hmac.compare_digest(expected, sig):
            return self._reject(eid, "bad_signature")
        # cópia profunda via round trip JSON: o caller não muta o aceito
        frozen = json.loads(_canonical(env))
        return {"ok": True, "id": eid, "expires_at": created + ttl,
                "frozen": frozen}

    def receive(self, env) -> dict:
        now = int(self._now())
        checked = self._check(env, now)
        if not checked.get("ok"):
            return checked
        outcome = self.store.admit(checked["id"], checked["expires_at"], now)
        if outcome == "duplicate":
            return {"status": "duplicate", "id": checked["id"]}
        if outcome == "replay_store_full":
            return self._reject(checked["id"], "replay_store_full")
        self.accepted.append(checked["frozen"])
        return {"status": "accepted", "id": checked["id"]}

    def validate(self, env) -> dict:
        """Duas fases (escritor que persiste depois): valida SEM marcar o
        replay-id. "validated" exige confirm_processed APÓS persistir; se a
        escrita falhar, o id continua limpo e o retry não vira duplicate."""
        now = int(self._now())
        checked = self._check(env, now)
        if not checked.get("ok"):
            return checked
        if self.store.is_seen(checked["id"], now):
            return {"status": "duplicate", "id": checked["id"]}
        return {"status": "validated", "id": checked["id"],
                "expires_at": checked["expires_at"],
                "envelope": checked["frozen"]}

    def confirm_processed(self, eid: str, expires_at: int) -> str:
        """Marca o replay-id depois da persistência. Retorna 'accepted',
        'duplicate' (outro processo persistiu primeiro — seguro: o dado já
        está gravado) ou 'replay_store_full' (chamador NÃO pode descartar o
        dado persistido; o id fica de fora até purgar expirados)."""
        return self.store.admit(eid, expires_at, int(self._now()))

    def _reject(self, eid, reason: str) -> dict:
        eid = str(eid or "")[:64]
        _log_erro("envelope_rejeitado", reason)
        self.rejected.append({"id": eid, "reason": reason})
        return {"status": "rejected", "reason": reason, "id": eid}


def _check_project_root(root) -> Path:
    root = Path(root)
    # valida cada componente ANTES de resolve: symlink em qualquer pai nega
    parts = root.absolute().parts
    current = Path(parts[0])
    for part in parts[1:]:
        current = current / part
        if is_link(current):
            _log_erro("fila_local", "symlink_recusado")
            raise ValueError("symlink no caminho do root não é aceito")
    resolved = root.resolve()
    if not resolved.is_dir():
        _log_erro("fila_local", "raiz_invalida")
        raise ValueError("root do projeto inexistente")
    return resolved


def _open_nofollow(path: Path, flags: int, mode: int = 0o600):
    try:
        if is_link(path):
            _log_erro("fila_local", "symlink_recusado")
            raise ValueError("symlink não permitido")
        fd = os.open(str(path), flags | getattr(os, "O_NOFOLLOW", 0), mode)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            _log_erro("fila_local", "raiz_invalida")
            raise ValueError("arquivo regular obrigatório")
        return fd
    except OSError as exc:
        if exc.errno == 40:  # ELOOP (symlink)
            _log_erro("fila_local", "symlink_recusado")
            raise ValueError("fila não pode ser symlink")
        if exc.errno == 21:  # EISDIR
            _log_erro("fila_local", "raiz_invalida")
            raise ValueError("fila não pode ser diretório")
        raise


class LocalQueue:
    """Fila JSONL persistente restrita a <project_root>/bridge_queue.jsonl.
    Offline-first: envelopes esperam aqui até a nuvem confirmar; ack reescreve
    de forma atômica (tmp + fsync + rename). O_NOFOLLOW em toda abertura e
    lock de projeto (flock) em enqueue/ack: sem race de symlink pós-init.
    Leitura é fail-closed: arquivo acima do limite, linhas além de MAX_QUEUE
    ou linha corrompida levantam ValueError — nada é descartado em silêncio."""

    NAME = "bridge_queue.jsonl"
    LOCK = ".bridge_queue.lock"

    def __init__(self, project_root):
        self.root = _check_project_root(project_root)
        self.path = self.root / self.NAME
        self.lock_path = self.root / self.LOCK
        if is_link(self.path) or is_link(self.lock_path):
            _log_erro("fila_local", "symlink_recusado")
            raise ValueError("fila não pode ser symlink")

    class _locked:
        def __init__(self, q, falha=None):
            self.q = q
            self.falha = falha  # detalhe p/ OSError no open/flock do lock

        def _log_falha(self):
            if self.falha is not None:
                _log_erro("fila_local", self.falha)
            else:
                _log_erro("fila_local")  # leitura: sem detalhe
                # allowlisted na tabela v5 (lacuna declarada)

        def __enter__(self):
            try:
                fd = _open_nofollow(self.q.lock_path, os.O_RDWR | os.O_CREAT)
                self.fh = os.fdopen(fd, "r+")
                try:
                    if fcntl is not None:
                        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
                    else:
                        import msvcrt
                        if os.fstat(self.fh.fileno()).st_size == 0:
                            self.fh.write("0"); self.fh.flush()
                        # lock unico do sistema (NBLCK em laco curto, sem a
                        # fome do LK_LOCK); mesmo OSError ao estourar o prazo
                        from engine.ops.filelock import _trava_win
                        _trava_win(msvcrt, self.fh.fileno(), jitter=True)
                except BaseException:
                    try:
                        self.fh.close()  # aquisicao falhou: handle nao vaza
                    except OSError:
                        self._log_falha()  # close falhou no cleanup:
                        # logada, NUNCA mascara a primaria da aquisicao
                    raise
            except OSError:
                self._log_falha()
                raise
            return self.q

        def __exit__(self, exc_type, exc, tb):
            # Politica explicita (R22): cada falha loga 1 linha; a excecao
            # do CORPO tem prioridade, depois a do unlock, depois a do
            # close; falha de close nunca mascara primaria; sem primaria,
            # o erro de close e o que sobe.
            falha = None
            try:
                if fcntl is not None:
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
                else:
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError as e:
                falha = e  # falha do unlock (primaria de saida)
                self._log_falha()
            try:
                self.fh.close()  # sempre fecha, com ou sem falha no unlock
            except OSError as e:
                self._log_falha()  # falha do close: evento distinto
                if falha is None and exc_type is None:
                    falha = e  # sem primaria: o close e o que sobe
            if falha is not None and exc_type is None:
                raise falha
            return None  # nunca suprime excecao do corpo

    def _read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            fd = _open_nofollow(self.path, os.O_RDONLY)
        except OSError:
            _log_erro("fila_local")  # leitura: sem detalhe allowlisted
            raise
        try:
            # R24: newline="" = SEM traducao universal na leitura: o raw
            # preserva \r\n e len(raw.encode()) bate com os bytes FISICOS do
            # disco (legado CRLF conta 1 byte extra por linha, igual ao
            # st_size do enqueue). Leitura nunca reescreve o arquivo:
            # originais CRLF preservados, sem migracao destrutiva.
            with os.fdopen(fd, "r", encoding="utf-8", newline="") as fh:
                raw = fh.read(MAX_QUEUE_FILE_BYTES + 1)
        except UnicodeDecodeError:
            _log_erro("fila_local", "linha_corrompida")
            raise ValueError("linha corrompida na fila: intervenção manual")
        except OSError:
            _log_erro("fila_local")  # leitura: sem detalhe allowlisted
            raise
        if len(raw.encode()) > MAX_QUEUE_FILE_BYTES:
            _log_erro("fila_local", "acima_limite_bytes")
            raise ValueError("arquivo de fila acima do limite")
        lines = raw.splitlines()
        if len(lines) > MAX_QUEUE:
            _log_erro("fila_local", "fila_cheia")
            raise ValueError("fila acima do limite de linhas")
        out = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                env = json.loads(line)
            except ValueError:
                _log_erro("fila_local", "linha_corrompida")
                raise ValueError("linha corrompida na fila: intervenção manual")
            if not isinstance(env, dict) or type(env.get("id")) is not str:
                _log_erro("fila_local", "linha_invalida")
                raise ValueError("linha inválida na fila: intervenção manual")
            out.append(env)
        return out

    def enqueue(self, env: dict) -> int:
        with LocalQueue._locked(self, "falha_escrita"):
            items = self._read_all()
            if any(e["id"] == env.get("id") for e in items):
                return len(items)  # idempotente também na fila local
            if len(items) >= MAX_QUEUE:
                _log_erro("fila_local", "fila_cheia")
                raise ValueError("fila cheia: resolver pendências antes de enfileirar")
            line = json.dumps(env, ensure_ascii=False, allow_nan=False) + "\n"
            existing = self.path.stat().st_size if self.path.exists() else 0
            if existing + len(line.encode()) > MAX_QUEUE_FILE_BYTES:
                _log_erro("fila_local", "acima_limite_bytes")
                raise ValueError("fila excederia limite de bytes")
            try:
                fd = _open_nofollow(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
                # R24: newline="\n" explicito: \n nunca vira \r\n (Windows),
                # bytes da fila identicos em toda plataforma.
                with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line)
                    fh.flush()
                    os.fsync(fh.fileno())
            except OSError:
                _log_erro("fila_local", "falha_escrita")
                raise
            return len(items) + 1

    def pending(self) -> list[dict]:
        with LocalQueue._locked(self):
            return self._read_all()

    def ack(self, envelope_ids) -> int:
        """Remove só IDs confirmados pela nuvem, com reescrita atômica sob
        lock. Corrupção ou overflow levantam antes de qualquer reescrita."""
        ids = set(envelope_ids)
        with LocalQueue._locked(self, "falha_ack"):
            remaining = [e for e in self._read_all() if e["id"] not in ids]
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(dir=str(self.root),
                                           prefix=".bridge_queue_")
                # R24: reescrita de ack com newline="\n" fixo (ver enqueue).
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    for e in remaining:
                        fh.write(json.dumps(e, ensure_ascii=False,
                                            allow_nan=False) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                if is_link(self.path):
                    _log_erro("fila_local", "symlink_recusado")
                    raise ValueError("fila virou symlink durante ack")
                os.replace(tmp, self.path)
                tmp = None  # rename feito: nada a limpar
            except BaseException as exc:
                if isinstance(exc, OSError):
                    _log_erro("fila_local", "falha_ack")
                if tmp is not None:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                raise
            return len(remaining)


@dataclass
class HeartbeatMonitor:
    """Estado da conexão pelo último heartbeat visto. Não pinga nada: quem
    chama registra beats; o monitor só classifica. Backoff com teto."""
    stale_after_s: float = HEARTBEAT_STALE_S
    last_beat: float | None = None
    attempts: int = 0
    _logged_state: str | None = None

    def beat(self, now: float) -> None:
        if not math.isfinite(now) or now < 0:
            _log_erro("heartbeat", "clock_invalido")
            raise ValueError("clock inválido")
        self.last_beat = now
        self.attempts = 0
        self._logged_state = None  # recuperacao: proximo problema loga de novo

    def state(self, now: float) -> str:
        if not math.isfinite(now) or now < 0:
            _log_erro("heartbeat", "clock_invalido")
            raise ValueError("clock inválido")
        if self.last_beat is None or now < self.last_beat:
            state = "disconnected"  # sem beat ou skew: nunca conectado
        elif now >= self.last_beat + self.stale_after_s:
            state = "stale"
        else:
            state = "connected"
        # 1 linha por TRANSICAO p/ problema (stale/desconectado), nao por
        # poll: estado persistente nao e falha nova (bound de disco).
        if state != "connected" and state != self._logged_state:
            _log_erro("heartbeat",
                      "stale" if state == "stale" else "desconectado")
            self._logged_state = state
        elif state == "connected":
            self._logged_state = None
        return state

    def next_retry_s(self) -> float:
        """Backoff exponencial com teto; chamador decide quando tentar."""
        delay = RECONNECT_BASE_S * (2 ** min(self.attempts, 10))
        self.attempts += 1
        return float(min(delay, RECONNECT_MAX_S))


def manual_command(command: str, payload: dict, key: bytes, queue: LocalQueue,
                   *, now=None, ttl_s=DEFAULT_TTL_S) -> dict:
    """Comando manual do operador (ex.: .exe na máquina local): valida escopo,
    assina, enfileira. Não inicia nada com o Windows, não instala nada."""
    env = make_envelope(command, payload, key, now=now, ttl_s=ttl_s)
    size = queue.enqueue(env)
    return {"queued": True, "id": env["id"], "queue_size": size}

