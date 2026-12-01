"""Transporte HTTPS para PollClient (fetch/post_acks) e envio de lote (batch).
PREPARATORY NOT WIRED. Proposed wire contract, not a deployed relay.
Módulo PURO: sem rede em testes (opener injetado), stdlib apenas (urllib),
TLS validado, rotas fixas, timeout de inatividade/socket e caps de bytes, assinatura HMAC.
IMPORTANTE: timeout NÃO é prazo total. DNS, headers e slow-drip podem excedê-lo.
Este delta não fornece deadline operacional e não deve ser ligado ao runtime sem esse gate.
NUNCA credenciais em URL/query/fragment, NUNCA redirecionamento, NUNCA TLS inseguro.
Chave HMAC injetada, nunca em log/URL/repr. Erros: classes fixas sem vazar corpo/cabeçalho/segredo.
Modo: FREE/DEMO apenas; REAL bloqueado; purchase_gate=False."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import ssl
import threading
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

# Rotas permitidas (fixas, imutáveis)
ALLOWED_PATHS = frozenset({"/api/pc/poll", "/api/pc/acks", "/api/pc/batch"})
CONTRACT_VERSION = "omnidayt.bridge.transport.v1"
DEFAULT_TIMEOUT_S = 5.0
DEFAULT_MAX_REQUEST_BYTES = 8_192
DEFAULT_MAX_RESPONSE_BYTES = 65_536
MAX_NONCE_BYTES = 32


class TransportError(Exception):
    """Erro base do transporte: NUNCA vaza corpo, cabeçalhos ou segredo."""
    pass


class TransportConfigError(TransportError):
    """Erro de configuração (URL inválida, rota não permitida, etc.)."""
    pass


class TransportNetworkError(TransportError):
    """Erro de rede/timeout/SSL (fail-closed, sem detalhes)."""
    pass


class TransportHTTPError(TransportError):
    """Erro HTTP (status != 2xx) — sem vazar status/corpo."""
    pass


class TransportProtocolError(TransportError):
    """Erro de protocolo (JSON inválido, não-objeto, redirect, tamanho, etc.)."""
    pass


class TransportAuthError(TransportError):
    """Erro de autenticação/assinatura (chave, nonce, timestamp, etc.)."""
    pass


@dataclass(frozen=True)
class _AuthContext:
    """Contexto de assinatura: método, caminho, timestamp, nonce, bodyhash, device, version."""
    method: str
    path: str
    timestamp: int
    nonce: bytes
    bodyhash: str
    device: str
    version: str

    def canonical(self) -> str:
        """String canônica para HMAC: campos ordenados, sem segredos."""
        return json.dumps({
            "method": self.method,
            "path": self.path,
            "timestamp": self.timestamp,
            "nonce": self.nonce.hex(),
            "bodyhash": self.bodyhash,
            "device": self.device,
            "version": self.version,
        }, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _validate_base_url(base_url: str) -> tuple[str, str]:
    try:
        if type(base_url) is not str or len(base_url)>512 or any(c.isspace() for c in base_url):
            raise ValueError()
        parsed=urllib.parse.urlsplit(base_url)
        if parsed.scheme != "https":
            raise TransportConfigError("apenas HTTPS permitido")
        if parsed.username is not None or parsed.password is not None:
            raise TransportConfigError("credenciais em URL não são permitidas")
        if parsed.query or "?" in base_url:
            raise TransportConfigError("query não permitida")
        if parsed.fragment or "#" in base_url:
            raise TransportConfigError("fragment não permitido")
        if not parsed.hostname or not re.fullmatch(r"[A-Za-z0-9.-]+",parsed.hostname):
            raise TransportConfigError("host inválido")
        if parsed.port not in (None,443) or parsed.path not in ("", "/"):
            raise TransportConfigError("origin inválida")
        return "https://"+parsed.netloc, ""
    except TransportError:
        raise
    except Exception:
        raise TransportConfigError("origin inválida") from None

def _join_path(prefix: str, path: str) -> str:
    """Junta prefixo e caminho garantindo uma barra única."""
    if not prefix:
        return path
    if not path.startswith("/"):
        path = "/" + path
    if prefix.endswith("/"):
        return prefix + path.lstrip("/")
    return prefix + path


def _reject_constant(value):
    raise ValueError("invalid_json")

def _unique_pairs(items):
    out={}
    for k,v in items:
        if k in out:raise ValueError("duplicate_json_key")
        out[k]=v
    return out

def _check_finite_json(value):
    if type(value) is float and not math.isfinite(value):raise ValueError("invalid_json")
    if isinstance(value,dict):
        for v in value.values():_check_finite_json(v)
    elif isinstance(value,list):
        for v in value:_check_finite_json(v)

def _canonical_json(obj: dict) -> str:
    """JSON canônico para hashing/assinatura: chaves ordenadas, sem NaN, UTF-8."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _body_hash(body: bytes) -> str:
    """SHA-256 hex do corpo da requisição."""
    return hashlib.sha256(body).hexdigest()


def _make_nonce() -> bytes:
    """Nonce criptograficamente aleatório."""
    return os.urandom(MAX_NONCE_BYTES)


def _sign_request(ctx: _AuthContext, key: bytes) -> str:
    """HMAC-SHA256 do contexto canônico."""
    if not isinstance(key, bytes) or len(key) < 32:
        raise TransportAuthError("chave HMAC inválida")
    return hmac.new(key, ctx.canonical().encode(), hashlib.sha256).hexdigest()


class HttpsTransport:
    """Cliente HTTPS para as rotas fixas do relay: /api/pc/poll, /api/pc/acks, /api/pc/batch.

    - TLS validado (stdlib default ssl context)
    - Sem redirecionamentos (fail-closed)
    - Timeouts e caps de bytes finitos
    - Assinatura HMAC canônica em cada requisição
    - Opener injetável para testes puros (sem rede)
    - Fecho explícito de recursos (close)
    """

    def __init__(
        self,
        base_url: str,
        key: bytes,
        device: str,
        version: str,
        *,
        opener: Optional[urllib.request.OpenerDirector] = None,
        timeout: float = DEFAULT_TIMEOUT_S,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> None:
        """
        Args:
            base_url: URL base do relay (ex.: https://relay.example.com). Apenas HTTPS,
                      sem credenciais, query ou fragment. O path prefixo é preservado.
            key: Chave HMAC (bytes, >= 32 bytes). NUNCA logada, serializada ou exposta.
            device: Identificador do dispositivo (ex.: "pc1").
            version: Versão do cliente/engine (ex.: "1.0.0").
            opener: OpenerDirector injetável (para testes). Se None, cria opener padrão
                    com HTTPSHandler (TLS validado) e redirect handler que falha.
            timeout: Timeout de inatividade/socket em segundos (0 < valor <= 30), NÃO total.
            max_request_bytes: Teto de bytes do corpo da requisição (> 0).
            max_response_bytes: Teto de bytes da resposta (> 0).
        """
        if not isinstance(key, bytes) or len(key) < 32:
            raise TransportConfigError("chave HMAC deve ter pelo menos 32 bytes")
        if type(device) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", device):
            raise TransportConfigError("device obrigatório")
        if type(version) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", version):
            raise TransportConfigError("version obrigatória")
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0 < timeout <= 30:
            raise TransportConfigError("timeout deve ser > 0")
        if type(max_request_bytes) is not int or not 0 < max_request_bytes <= 262144:
            raise TransportConfigError("max_request_bytes deve ser > 0")
        if type(max_response_bytes) is not int or not 0 < max_response_bytes <= 262144:
            raise TransportConfigError("max_response_bytes deve ser > 0")

        self._origin, self._path_prefix = _validate_base_url(base_url)
        self._key = key
        self._device = device
        self._version = version
        self._timeout = float(timeout)
        self._max_request_bytes = max_request_bytes
        self._max_response_bytes = max_response_bytes
        self._closed = False

        # Opener padrão: HTTPSHandler com TLS validado + redirect handler que falha
        if opener is None:
            # Handler que rejeita redirecionamentos (fail-closed)
            class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
                def http_error_302(self, req, fp, code, msg, headers):
                    raise TransportProtocolError("redirecionamento não permitido")
                https_error_302 = http_error_302
                http_error_301 = http_error_302
                https_error_301 = http_error_302
                http_error_303 = http_error_302
                https_error_303 = http_error_302
                http_error_307 = http_error_302
                https_error_307 = http_error_302
                http_error_308 = http_error_302
                https_error_308 = http_error_302

            self._opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=ssl.create_default_context()),  # TLS validado (default context)
                _NoRedirectHandler(),
            )
        else:
            self._opener = opener

    # -- API pública ------------------------------------------------------

    def fetch(self) -> dict:
        """GET /api/pc/poll -> resposta JSON (beat + commands)."""
        return self._request("GET", "/api/pc/poll", body=None)

    def post_acks(self, results: list) -> dict:
        """POST /api/pc/acks com lista de resultados -> resposta JSON (ack)."""
        if not isinstance(results, list):
            raise TransportProtocolError("results deve ser lista")
        body = self._encode({"results": results})
        return self._request("POST", "/api/pc/acks", body=body)

    def post_batch(self, batch: dict) -> dict:
        """POST /api/pc/batch com lote assinado -> resposta JSON (ack)."""
        if not isinstance(batch, dict):
            raise TransportProtocolError("batch deve ser objeto")
        body = self._encode(batch)
        return self._request("POST", "/api/pc/batch", body=body)

    def _encode(self, obj):
        try:
            return _canonical_json(obj).encode("utf-8")
        except Exception:
            raise TransportProtocolError("invalid request JSON") from None

    def close(self) -> None:
        """Fecha recursos explicitamente. Idempotente."""
        self._closed = True
        # urllib opener não tem close explícito; marcação basta para uso correto

    @property
    def closed(self) -> bool:
        return self._closed

    # -- Interno ----------------------------------------------------------

    def _request(self, method: str, path: str, body: Optional[bytes]) -> dict:
        if self._closed:
            raise TransportError("transporte fechado")
        if (path not in ALLOWED_PATHS or method != ("GET" if path == "/api/pc/poll" else "POST")):
            raise TransportConfigError("rota não permitida")
        if body is not None and len(body) > self._max_request_bytes:
            raise TransportProtocolError("corpo da requisição excede o limite")

        url = _join_path(self._path_prefix, path)
        full_url = self._origin + url

        timestamp = int(time.time())
        nonce = _make_nonce()
        bodyhash = _body_hash(body or b"")

        ctx = _AuthContext(
            method=method,
            path=path,
            timestamp=timestamp,
            nonce=nonce,
            bodyhash=bodyhash,
            device=self._device,
            version=self._version,
        )
        signature = _sign_request(ctx, self._key)

        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "X-Contract-Version": CONTRACT_VERSION,
            "X-Device": self._device,
            "X-Timestamp": str(timestamp),
            "X-Nonce": nonce.hex(),
            "X-Body-Hash": bodyhash,
            "X-Signature": signature,
        }

        req = urllib.request.Request(full_url, data=body, headers=headers, method=method)

        try:
            with self._opener.open(req, timeout=self._timeout) as resp:
                # Ler com teto + 1 byte para detectar overflow
                raw = resp.read(self._max_response_bytes + 1)
                if type(raw) is not bytes:
                    raise TransportProtocolError("invalid response bytes")
                if len(raw) > self._max_response_bytes:
                    raise TransportProtocolError("resposta excede o limite de bytes")
                # Verificar status HTTP (urllib lança para 4xx/5xx, mas checamos)
                status = getattr(resp, "status", None)
                if type(status) is not int or not (200 <= status < 300):
                    raise TransportHTTPError("status HTTP não bem-sucedido")
        except urllib.error.HTTPError as e:
            # Não vazar status/corpo
            raise TransportHTTPError("status HTTP não bem-sucedido") from None
        except urllib.error.URLError as e:
            raise TransportNetworkError("erro de rede/SSL/timeout") from None
        except TimeoutError as e:
            raise TransportNetworkError("timeout") from None
        except TransportError:
            raise TransportProtocolError("redirecionamento/protocolo inválido") from None
        except Exception as e:
            raise TransportNetworkError("erro de rede/SSL/timeout") from None

        # Parse JSON estrito: deve ser objeto, sem NaN/Infinity
        try:
            text = raw.decode("utf-8")
            data = json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_pairs)
            _check_finite_json(data)
        except (UnicodeDecodeError, ValueError, RecursionError) as e:
            raise TransportProtocolError("resposta não é JSON válido UTF-8") from None

        if not isinstance(data, dict):
            raise TransportProtocolError("resposta JSON não é objeto")

        return data


# -- Helpers de verificação para testes de fixture (relay) ----------------

class FixtureReplayCache:
    """Bounded in-memory replay fixture, NOT durable relay storage.

    Never evicts valid claims to make room: full capacity rejects. A real relay
    needs a durable atomic claim; restarting this fixture is not replay-safe.
    """
    def __init__(self, capacity=1000):
        if type(capacity) is not int or not 1 <= capacity <= 100000:
            raise ValueError("invalid_capacity")
        self._lock=threading.Lock()
        self._seen=set()
        self._capacity=capacity
    def claim(self, device, nonce):
        with self._lock:
            item=(device,nonce)
            if item in self._seen or len(self._seen)>=self._capacity:
                return False
            self._seen.add(item)
            return True

def verify_request_signature(method,path,timestamp,nonce_hex,bodyhash,device,version,signature,key,
        *,body,expected_device,expected_version,claim_nonce,max_age_s=60.0,future_skew_s=5.0,now=None):
    """Pure proposed relay fixture. Hashes actual bytes and requires an atomic
    replay claim after full auth; failures never consume claims. No service.
    """
    try:
        now=time.time() if now is None else now
        if path not in ALLOWED_PATHS:return {"ok":False,"reason":"path_not_allowed"}
        if method != ("GET" if path=="/api/pc/poll" else "POST"):
            return {"ok":False,"reason":"method_not_allowed"}
        for val in (now,max_age_s,future_skew_s):
            if type(val) not in (int,float) or not math.isfinite(val) or val<0:
                return {"ok":False,"reason":"invalid_clock"}
        if type(timestamp) is not int or timestamp<=0:return {"ok":False,"reason":"invalid_timestamp"}
        if now-timestamp>max_age_s:return {"ok":False,"reason":"stale_timestamp"}
        if timestamp>now+future_skew_s:return {"ok":False,"reason":"future_timestamp"}
        if type(nonce_hex) is not str or not re.fullmatch(r"[0-9a-f]{64}",nonce_hex):
            return {"ok":False,"reason":"invalid_nonce"}
        if type(body) is not bytes or len(body)>262144 or (method=="GET" and body):
            return {"ok":False,"reason":"invalid_body"}
        if type(bodyhash) is not str or not hmac.compare_digest(_body_hash(body),bodyhash):
            return {"ok":False,"reason":"invalid_bodyhash"}
        if type(device) is not str or device!=expected_device or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",device):
            return {"ok":False,"reason":"invalid_device"}
        if type(version) is not str or version!=expected_version or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",version):
            return {"ok":False,"reason":"invalid_version"}
        if type(signature) is not str or not re.fullmatch(r"[0-9a-f]{64}",signature):
            return {"ok":False,"reason":"invalid_signature"}
        ctx=_AuthContext(method,path,timestamp,bytes.fromhex(nonce_hex),bodyhash,device,version)
        if not hmac.compare_digest(_sign_request(ctx,key),signature):
            return {"ok":False,"reason":"bad_signature"}
        if claim_nonce(device,nonce_hex) is not True:
            return {"ok":False,"reason":"replay_or_full","replay":True}
        return {"ok":True,"replay":False}
    except Exception:
        return {"ok":False,"reason":"invalid_auth"}

def make_test_request_headers(
    method: str,
    path: str,
    body: bytes,
    key: bytes,
    device: str,
    version: str,
    *,
    timestamp: Optional[int] = None,
    nonce: Optional[bytes] = None,
) -> dict:
    """Gera headers assinados para testes de fixture (lado cliente simulado).
    Não faz rede — apenas constrói o dicionário de headers."""
    if path not in ALLOWED_PATHS:
        raise ValueError("path não permitido")
    ts = timestamp or int(time.time())
    nc = nonce or _make_nonce()
    bh = _body_hash(body)
    ctx = _AuthContext(
        method=method,
        path=path,
        timestamp=ts,
        nonce=nc,
        bodyhash=bh,
        device=device,
        version=version,
    )
    sig = _sign_request(ctx, key)
    return {
        "X-Contract-Version": CONTRACT_VERSION,
        "X-Device": device,
        "X-Timestamp": str(ts),
        "X-Nonce": nc.hex(),
        "X-Body-Hash": bh,
        "X-Signature": sig,
    }
