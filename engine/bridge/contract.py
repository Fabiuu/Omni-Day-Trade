"""Contrato da ponte PC-nuvem-celular (frente F, v1). Módulo PURO: sem sockets,
sem processos, sem servidor, sem auto-start. O PC só abre conexão de SAÍDA; a
nuvem nunca chama o PC. Comandos chegam como DADO (polling iniciado pelo PC) e
são verificados antes de qualquer efeito. Primeira versão: somente leitura e
PARAR TUDO. REAL é bloqueado: qualquer sinal de conta real, token, chave ou
comando livre rejeita o envelope. Chaves HMAC vêm do chamador (ambiente), nunca
ficam em código, log ou commit."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import sqlite3
import threading
import time

from engine.bridge.pc_cloud_bridge import MIN_KEY_BYTES
from engine.bridge.odt_logger import log_erro as _log_erro

CONTRACT_VERSION = "omnidayt.bridge.contract.v1"
# Fase 1: só leitura e PARAR TUDO. Nada de iniciar, configurar ou subir limite.
COMMANDS = frozenset({"STOP_ALL", "READ_STATUS"})
MAX_PARAM_BYTES = 2_000
MAX_VALIDITY_S = 300          # comando remoto vale poucos minutos
MAX_BATCH_EVENTS = 200
MAX_BATCH_BYTES = 64_000
MAX_DEPTH = 6
STALE_CONTROL_S = 120.0
# Tolerância de relógio PC x relay. Igual à da batida (poller.BEAT_MAX_SKEW_S):
# com tolerância menor, o link ficaria CONECTADO e o STOP_ALL seria rejeitado.
FUTURE_SKEW_S = 60

# Palavras proibidas em chaves de payload/params. Casam por PALAVRA inteira
# (separada por _ - . espaço ou camelCase já em minúsculas), para não barrar
# campos legítimos como "realized_profit" ou "last_activity_age_s".
FORBIDDEN_KEY_WORDS = frozenset({
    "real", "token", "tokens", "secret", "secrets", "password", "senha",
    "apikey", "private", "credential", "credentials", "cookie", "cookies",
    "session", "shell", "exec", "cmd", "url", "path", "file", "authorize",
    "loginid"})
FORBIDDEN_COMPACT = ("apikey", "accesskey", "privatekey", "secretkey")
COMMAND_FIELDS = ("v", "id", "owner", "device", "expected_version",
                  "expires_at", "created_at", "nonce", "command", "params",
                  "signature")


def _key(key) -> bytes:
    if not isinstance(key, bytes) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"chave em bytes com pelo menos {MIN_KEY_BYTES} bytes")
    return key


def _canon(obj: dict) -> str:
    return json.dumps({k: obj[k] for k in sorted(obj) if k != "signature"},
                      sort_keys=True, ensure_ascii=False, allow_nan=False)


def _sign(obj: dict, key: bytes) -> str:
    return hmac.new(_key(key), _canon(obj).encode(), hashlib.sha256).hexdigest()


def _bad_key(low: str) -> bool:
    words = [w for w in re.split(r"[^a-z0-9]+", low) if w]
    if any(w in FORBIDDEN_KEY_WORDS for w in words):
        return True
    compact = "".join(words)
    return any(c in compact for c in FORBIDDEN_COMPACT)


def find_forbidden(obj, depth: int = 0):
    """Primeira violação (texto curto) ou None. Varre chaves e is_virtual."""
    if depth > MAX_DEPTH:
        return "profundidade"
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                return "chave_nao_texto"
            low = k.lower()
            if low == "is_virtual":
                if type(v) is not int or v != 1:
                    return "is_virtual"
            elif _bad_key(low):
                return "chave_proibida"
            bad = find_forbidden(v, depth + 1)
            if bad:
                return bad
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            bad = find_forbidden(v, depth + 1)
            if bad:
                return bad
    elif isinstance(obj, float) and not math.isfinite(obj):
        return "numero_invalido"
    return None


def _size(obj) -> int:
    return len(json.dumps(obj, ensure_ascii=False, allow_nan=False).encode())


def make_command(command: str, params: dict, key: bytes, *, owner: str,
                 device: str, expected_version: int, nonce: str,
                 now: int, validity_s: int = 60) -> dict:
    """Lado nuvem/relay (usado em testes e no relay): cria comando assinado."""
    if command not in COMMANDS:
        raise ValueError("comando fora da allowlist da fase 1")
    if type(validity_s) is not int or not 1 <= validity_s <= MAX_VALIDITY_S:
        raise ValueError("validade fora do limite")
    cmd = {"v": CONTRACT_VERSION, "owner": owner, "device": device,
           "expected_version": expected_version, "created_at": now,
           "expires_at": now + validity_s, "nonce": nonce,
           "command": command, "params": params}
    cmd["id"] = hashlib.sha256(_canon(cmd).encode()).hexdigest()
    cmd["signature"] = _sign(cmd, key)
    return cmd


class StopLatch:
    """PARAR TUDO: uma vez acionado, só o operador LOCAL rearma. Nenhum
    caminho remoto, reconexão, reinício do processo ou do PC rearma.
    Persistente quando ligado a um SQLite (bind): o estado vai ao disco ANTES
    de o STOP_ALL ser confirmado e é restaurado ao iniciar. Falha ao ler o
    armazenamento restaura PARADO (fail-closed). Falha ao gravar não impede a
    parada em memória."""

    def __init__(self):
        self._stopped = False
        self._lock = threading.Lock()
        self._conn = None

    @property
    def stopped(self) -> bool:
        return self._stopped

    def bind(self, conn) -> None:
        """Liga ao SQLite do journal e restaura. Parado se: já parado em
        memória, gravado como parado, STOP_ALL 'received' no journal (processo
        morreu entre journal e trip) ou qualquer erro de leitura."""
        with self._lock:
            self._conn = conn
            try:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS latch_state ("
                    "id INTEGER PRIMARY KEY CHECK (id = 1),"
                    " stopped INTEGER NOT NULL)")
                row = conn.execute(
                    "SELECT stopped FROM latch_state WHERE id = 1").fetchone()
                pending = conn.execute(
                    "SELECT 1 FROM journal WHERE command = 'STOP_ALL' "
                    "AND state = 'received' LIMIT 1").fetchone()
                stopped = (self._stopped or pending is not None
                           or (row is not None and row[0] != 0))
            except Exception:
                _log_erro("latch_persistencia", "leitura_restore")
                stopped = True
            self._stopped = stopped
            self._persist(stopped)

    def _persist(self, stopped: bool) -> bool:
        if self._conn is None:
            return True
        try:
            self._conn.execute(
                "INSERT INTO latch_state (id, stopped) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET stopped = excluded.stopped",
                (1 if stopped else 0,))
            self._conn.commit()
            return True
        except Exception:
            _log_erro("latch_persistencia", "gravacao")
            return False

    def trip(self) -> None:
        with self._lock:
            self._stopped = True          # memória primeiro: nunca falha
            self._persist(True)

    def rearm_local(self, operator_ack: bool) -> bool:
        """Chamado só pelo botão/UI local do PC, com confirmação humana.
        Só devolve True e libera se a gravação do rearme deu certo."""
        if operator_ack is not True:
            return False
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute(
                        "UPDATE journal SET state = 'superseded' WHERE "
                        "command = 'STOP_ALL' AND state = 'received'")
                except Exception:
                    _log_erro("latch_persistencia", "gravacao")
                    return False
            if not self._persist(False):
                return False
            self._stopped = False
        return True


class CommandGate:
    """Verifica, registra e executa comandos remotos no PC.
    - registra ANTES de executar (journal) e persiste resultado;
    - repetição (mesmo id ou mesmo nonce) devolve o resultado anterior,
      nunca executa de novo;
    - 'executed' só com ACK local verdadeiro do motor; falha/dúvida vira
      'uncertain' e NUNCA tenta de novo sozinho;
    - qualquer rejeição é fail-closed e não lança exceção."""

    def __init__(self, key: bytes, *, owner: str, device: str, db_path,
                 stop_callback, status_callback=None, version_callback=None,
                 clock=None, latch: StopLatch | None = None):
        self._key = _key(key)
        self.owner, self.device = owner, device
        self._stop_cb = stop_callback
        self._status_cb = status_callback
        self._version_cb = version_callback or (lambda: 0)
        self._clock = clock or time.time
        self.latch = latch or StopLatch()
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS journal (id TEXT PRIMARY KEY,"
            " nonce TEXT UNIQUE NOT NULL, command TEXT NOT NULL,"
            " expires_at INTEGER NOT NULL, state TEXT NOT NULL,"
            " result TEXT NOT NULL)")
        self.conn.commit()
        self.latch.bind(self.conn)  # restaura PARAR TUDO do disco

    # -- validação -------------------------------------------------------
    def _reject(self, cid, reason: str) -> dict:
        _log_erro("comando_rejeitado", reason)
        return {"state": "rejected", "reason": reason,
                "id": cid if isinstance(cid, str) else ""}

    def _validate(self, cmd, now: int):
        if not isinstance(cmd, dict) or set(cmd) != set(COMMAND_FIELDS):
            return self._reject("", "invalid_envelope")
        cid = cmd["id"]
        if cmd["v"] != CONTRACT_VERSION:
            return self._reject(cid, "version")
        for f in ("id", "owner", "device", "nonce", "command", "signature"):
            if not isinstance(cmd[f], str) or not cmd[f] or len(cmd[f]) > 128:
                return self._reject(cid, "invalid_field")
        if (type(cmd["created_at"]) is not int
                or type(cmd["expires_at"]) is not int
                or type(cmd["expected_version"]) is not int):
            return self._reject(cid, "invalid_field")
        if not isinstance(cmd["params"], dict):
            return self._reject(cid, "invalid_params")
        try:
            if _size(cmd["params"]) > MAX_PARAM_BYTES:
                return self._reject(cid, "params_limit")
        except (ValueError, TypeError, RecursionError):
            return self._reject(cid, "invalid_params")
        if cmd["command"] not in COMMANDS:
            return self._reject(cid, "command_out_of_scope")
        if find_forbidden(cmd["params"]):
            return self._reject(cid, "forbidden_content")
        if cmd["command"] == "STOP_ALL" and cmd["params"]:
            return self._reject(cid, "stop_takes_no_params")
        if not 0 < cmd["expires_at"] - cmd["created_at"] <= MAX_VALIDITY_S:
            return self._reject(cid, "validity")
        try:
            sig_ok = (len(cmd["signature"]) == 64 and hmac.compare_digest(
                _sign(cmd, self._key), cmd["signature"]))
            id_ok = hmac.compare_digest(
                hashlib.sha256(_canon({k: v for k, v in cmd.items()
                                       if k not in ("id", "signature")}
                                      ).encode()).hexdigest(), cid)
        except (ValueError, TypeError):
            return self._reject(cid, "invalid_field")
        if not sig_ok:
            return self._reject(cid, "bad_signature")
        if not id_ok:
            return self._reject(cid, "id_mismatch")
        if cmd["owner"] != self.owner:
            return self._reject(cid, "wrong_owner")
        if cmd["device"] != self.device:
            return self._reject(cid, "wrong_device")
        if now < cmd["created_at"] - FUTURE_SKEW_S:
            return self._reject(cid, "future")
        return None

    def _previous(self, cmd):
        try:
            row = self.conn.execute(
                "SELECT result FROM journal WHERE id=? OR nonce=?",
                (cmd["id"], cmd["nonce"])).fetchone()
        except sqlite3.Error:
            _log_erro("coletor_runtime", "sqlite_erro")
            raise
        return json.loads(row[0]) if row else None

    def _save(self, cid, state, result):
        try:
            self.conn.execute(
                "UPDATE journal SET state=?, result=? WHERE id=?",
                (state, json.dumps(result), cid))
            self.conn.commit()
        except sqlite3.Error:
            _log_erro("coletor_runtime", "sqlite_erro")
            raise

    # -- entrada única ---------------------------------------------------
    def handle(self, cmd) -> dict:
        now = int(self._clock())
        with self._lock:
            bad = self._validate(cmd, now)
            if bad:
                return bad
            prev = self._previous(cmd)
            if prev is not None:
                return dict(prev, replay=True)  # nunca repete efeito
            # PARAR TUDO é priorizado: vale mesmo com versão defasada ou
            # expirado? NÃO para expirado (anti-replay); sim para versão.
            if now >= cmd["expires_at"]:
                return self._reject(cmd["id"], "expired")
            if (cmd["command"] != "STOP_ALL"
                    and cmd["expected_version"] != self._version_cb()):
                return self._reject(cmd["id"], "version_mismatch")
            # journal ANTES de executar
            received = {"state": "received", "id": cmd["id"]}
            try:
                self.conn.execute(
                    "INSERT INTO journal VALUES (?,?,?,?,?,?)",
                    (cmd["id"], cmd["nonce"], cmd["command"],
                     cmd["expires_at"], "received", json.dumps(received)))
                self.conn.commit()
            except sqlite3.Error:
                _log_erro("coletor_runtime", "sqlite_erro")
                raise
            return self._execute(cmd)

    def _execute(self, cmd) -> dict:
        cid = cmd["id"]
        try:
            if cmd["command"] == "STOP_ALL":
                self.latch.trip()  # bloqueia novas entradas já, antes do ACK
                ack = self._stop_cb()
                if ack is True:
                    res = {"state": "executed", "id": cid,
                           "stopped": True, "ack": "local"}
                else:
                    res = {"state": "uncertain", "id": cid,
                           "reason": "no_local_ack"}
            else:  # READ_STATUS
                status = self._status_cb() if self._status_cb else {}
                if find_forbidden(status):
                    res = {"state": "uncertain", "id": cid,
                           "reason": "status_not_sanitized"}
                else:
                    res = {"state": "executed", "id": cid, "status": status,
                           "ack": "local"}
        except Exception:
            res = {"state": "uncertain", "id": cid, "reason": "callback_error"}
        if res["state"] == "uncertain":
            _log_erro("comando_incerto", res["reason"])
        self._save(cid, res["state"], res)
        return res


def build_batch(seq: int, events: list, key: bytes, *, event_ts: int,
                sent_ts: int, engine_version: str, config_version: int,
                heartbeat: bool = True, snapshot: dict | None = None) -> dict:
    """PC -> nuvem. Lote limitado, sequenciado e assinado. Só dados DEMO
    sanitizados: rejeita chave proibida e is_virtual != 1."""
    if type(seq) is not int or seq < 0:
        _log_erro("lote_invalido", "seq_invalida")
        raise ValueError("seq inteiro >= 0")
    if len(events) > MAX_BATCH_EVENTS:
        _log_erro("lote_invalido", "acima_limite_eventos")
        raise ValueError("lote acima do limite de eventos")
    body = {"v": CONTRACT_VERSION, "seq": seq, "event_ts": event_ts,
            "sent_ts": sent_ts, "engine_version": engine_version,
            "config_version": config_version, "heartbeat": bool(heartbeat),
            "events": events, "snapshot": snapshot or {}, "mode": "DEMO"}
    bad = find_forbidden(body)
    if bad:
        _log_erro("lote_invalido", "conteudo_proibido")
        raise ValueError(f"conteudo proibido no lote: {bad}")
    if _size(body) > MAX_BATCH_BYTES:
        _log_erro("lote_invalido", "acima_limite_bytes")
        raise ValueError("lote acima do limite de bytes")
    body["signature"] = _sign(body, key)
    return body


def verify_batch(batch, key: bytes, last_seq: int) -> dict:
    """Relay/nuvem: valida lote. Fora de ordem ou repetido não é aceito."""
    try:
        if not isinstance(batch, dict) or batch.get("v") != CONTRACT_VERSION:
            _log_erro("lote_rejeitado_relay", "invalid_envelope")
            return {"ok": False, "reason": "invalid_envelope"}
        if batch.get("mode") != "DEMO" or find_forbidden(batch):
            _log_erro("lote_rejeitado_relay", "forbidden_content")
            return {"ok": False, "reason": "forbidden_content"}
        sig = batch.get("signature")
        if (not isinstance(sig, str) or len(sig) != 64
                or not hmac.compare_digest(_sign(batch, key), sig)):
            _log_erro("lote_rejeitado_relay", "bad_signature")
            return {"ok": False, "reason": "bad_signature"}
        if type(batch.get("seq")) is not int or batch["seq"] <= last_seq:
            _log_erro("lote_rejeitado_relay", "out_of_sequence")
            return {"ok": False, "reason": "out_of_sequence"}
        if batch["seq"] != last_seq + 1:
            return {"ok": True, "gap": True, "seq": batch["seq"]}
        return {"ok": True, "gap": False, "seq": batch["seq"]}
    except (ValueError, TypeError, KeyError, RecursionError):
        _log_erro("lote_rejeitado_relay", "invalid_envelope")
        return {"ok": False, "reason": "invalid_envelope"}


def link_state(last_control_beat, now: float,
               stale_after_s: float = STALE_CONTROL_S) -> dict:
    """OFFLINE/desconhecido com idade explícita; nunca 'rodando' congelado.
    allow_new_entries é conservador: sinal obsoleto ou PARAR TUDO ativo
    bloqueia novas entradas. Contratos já abertos não são cancelados aqui."""
    if (last_control_beat is None or not math.isfinite(now)
            or now < last_control_beat):
        return {"state": "OFFLINE", "age_s": None, "allow_new_entries": False}
    age = now - last_control_beat
    if age >= stale_after_s:
        return {"state": "OFFLINE", "age_s": age, "allow_new_entries": False}
    return {"state": "CONECTADO", "age_s": age, "allow_new_entries": True}


def allow_new_entries(latch: StopLatch, link: dict) -> bool:
    return (not latch.stopped) and bool(link.get("allow_new_entries"))

