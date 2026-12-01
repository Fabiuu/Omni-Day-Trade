"""Núcleo do stream público: registry de assinaturas, validação de entrada
e orçamentos persistentes de taxa/reconexão. Puro: sem rede, sem relógio real
(injetado), sem segredo.

- Registry: (stream_type, symbol, params_digest) -> req_id/subscription_id;
  solicitação duplicada compartilha o stream, nunca abre assinatura em dobro.
- Ingress: limites explícitos de frame/JSON; NaN/Inf, símbolo estranho,
  timestamp futuro ou desordenado, subscription desconhecida -> rejeitado.
- Budgets: janelas por minuto/hora e tentativas de reconexão persistidas;
  receber um frame NÃO zera o contador (janela de estabilidade).
"""
from __future__ import annotations

import hashlib
import json
import math

# ---- registry ------------------------------------------------------------


def params_digest(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()[:16]


class Registry:
    """Dedup de assinaturas por (stream_type, symbol, params_digest)."""

    def __init__(self):
        self._by_key: dict[tuple, dict] = {}
        self._by_req: dict[int, tuple] = {}

    def acquire(self, stream_type: str, symbol: str, digest: str, req_id: int) -> dict:
        key = (stream_type, symbol, digest)
        entry = self._by_key.get(key)
        if entry is not None:
            entry["consumers"] += 1
            return entry
        entry = {"key": key, "req_id": req_id, "subscription_id": None,
                 "consumers": 1, "state": "subscribing"}
        self._by_key[key] = entry
        self._by_req[req_id] = key
        return entry

    def attach_subscription(self, req_id: int, subscription_id: str) -> None:
        key = self._by_req.get(req_id)
        if key is None:
            raise ValueError("req_id desconhecido")
        self._by_key[key]["subscription_id"] = subscription_id
        self._by_key[key]["state"] = "live"

    def release(self, stream_type: str, symbol: str, digest: str) -> dict | None:
        """Um consumidor a menos; devolve a entry quando zera (forget 1 vez)."""
        key = (stream_type, symbol, digest)
        entry = self._by_key.get(key)
        if entry is None:
            return None
        entry["consumers"] -= 1
        if entry["consumers"] > 0:
            return None
        del self._by_key[key]
        self._by_req.pop(entry["req_id"], None)
        return entry

    def get(self, stream_type: str, symbol: str, digest: str) -> dict | None:
        return self._by_key.get((stream_type, symbol, digest))

    def rekey_request(self, entry: dict, new_req_id: int) -> None:
        """Socket novo: troca o req_id da entrada (o antigo morreu com a
        conexão) e marca para reassinatura. Consumers NÃO cresce: é o mesmo
        consumidor (o supervisor) num socket novo, não um consumidor a mais."""
        self._by_req.pop(entry["req_id"], None)
        entry["req_id"] = new_req_id
        entry["subscription_id"] = None
        entry["state"] = "subscribing"
        self._by_req[new_req_id] = entry["key"]

    def by_req_id(self, req_id: int) -> dict | None:
        key = self._by_req.get(req_id)
        return self._by_key.get(key) if key else None

    def entries(self) -> list[dict]:
        return list(self._by_key.values())


# ---- ingress -------------------------------------------------------------

MAX_FRAME_BYTES = 64 * 1024
MAX_JSON_DEPTH = 16
MAX_JSON_KEYS = 256
MAX_JSON_STRING = 4096
FUTURE_SKEW_S = 60


class IngressError(ValueError):
    """Entrada rejeitada; reason é código estável [a-z0-9_]."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _check_json(value, depth: int, budget: dict) -> None:
    if depth > MAX_JSON_DEPTH:
        raise IngressError("json_depth")
    if isinstance(value, dict):
        budget["keys"] = budget.get("keys", 0) + len(value)
        if budget["keys"] > MAX_JSON_KEYS:
            raise IngressError("json_keys")
        for k, v in value.items():
            if not isinstance(k, str) or len(k) > MAX_JSON_STRING:
                raise IngressError("json_string")
            _check_json(v, depth + 1, budget)
    elif isinstance(value, list):
        for v in value:
            _check_json(v, depth + 1, budget)
    elif isinstance(value, str):
        if len(value) > MAX_JSON_STRING:
            raise IngressError("json_string")
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise IngressError("non_finite")


def validate_frame(raw, *, now_epoch: int) -> dict:
    """Valida um frame bruto (bytes/str) e devolve o dict. Rejeições são
    IngressError com reason estável; nada inválido vira dado."""
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_FRAME_BYTES:
            raise IngressError("frame_too_big")
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise IngressError("invalid_utf8") from None
    if not isinstance(raw, str):
        raise IngressError("invalid_frame")
    if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise IngressError("frame_too_big")
    try:
        msg = json.loads(raw)
    except ValueError:
        raise IngressError("invalid_json") from None
    _check_json(msg, 0, {})
    if not isinstance(msg, dict):
        raise IngressError("invalid_json")
    if type(now_epoch) is not int:
        raise IngressError("clock_invalid")
    return msg


class TickValidator:
    """Validação stateful por símbolo: allowlist, epoch futuro/desordenado."""

    def __init__(self, allowed_symbols, *, future_skew_s: int = FUTURE_SKEW_S):
        self.allowed = frozenset(allowed_symbols)
        self.skew = future_skew_s
        self._last_epoch: dict[str, int] = {}

    def tick(self, tick, *, now_epoch: int) -> dict:
        if not isinstance(tick, dict):
            raise IngressError("invalid_tick")
        symbol = tick.get("symbol")
        if symbol not in self.allowed:
            raise IngressError("foreign_symbol")
        epoch = tick.get("epoch")
        quote = tick.get("quote")
        if type(epoch) is not int or epoch < 0:
            raise IngressError("invalid_epoch")
        if epoch > now_epoch + self.skew:
            raise IngressError("future_tick")
        if isinstance(quote, bool) or not isinstance(quote, (int, float)) \
                or not math.isfinite(quote) or quote <= 0:
            raise IngressError("invalid_quote")
        last = self._last_epoch.get(symbol)
        if last is not None and epoch < last:
            raise IngressError("out_of_order_tick")
        self._last_epoch[symbol] = epoch
        return {"symbol": symbol, "epoch": epoch, "quote": float(quote)}


# ---- budgets -------------------------------------------------------------

class RateBudget:
    """Janelas por minuto E por hora, persistentes via dict injetado (o host
    grava onde quiser). TODOS os calls passam por aqui: backfill, catálogo,
    subscriptions, pings aplicáveis."""

    def __init__(self, *, per_minute: int, per_hour: int, state: dict | None = None):
        if type(per_minute) is not int or type(per_hour) is not int \
                or not 0 < per_minute <= per_hour:
            raise ValueError("orçamento inválido")
        self.per_minute, self.per_hour = per_minute, per_hour
        self.state = state if state is not None else {}

    def acquire(self, now_epoch: int) -> bool:
        """True se o call cabe no orçamento; False = esperar (nunca contornar)."""
        minute, hour = now_epoch // 60, now_epoch // 3600
        m = self.state.get("m", [0, -1])
        h = self.state.get("h", [0, -1])
        m = [0, minute] if m[1] != minute else m
        h = [0, hour] if h[1] != hour else h
        if m[0] >= self.per_minute or h[0] >= self.per_hour:
            self.state["m"], self.state["h"] = m, h
            return False
        m[0] += 1
        h[0] += 1
        self.state["m"], self.state["h"] = m, h
        return True


class ReconnectBudget:
    """Tentativas de reconexão por janela, persistentes. Um frame recebido
    NÃO zera o contador: só uma janela inteira de estabilidade zera."""

    def __init__(self, *, max_attempts: int, window_s: int, state: dict | None = None):
        if type(max_attempts) is not int or type(window_s) is not int \
                or max_attempts < 1 or window_s < 1:
            raise ValueError("orçamento de reconexão inválido")
        self.max_attempts, self.window_s = max_attempts, window_s
        self.state = state if state is not None else {}

    def allow(self, now_epoch: int) -> bool:
        start = self.state.get("window_start")
        n = self.state.get("attempts", 0)
        if start is None or now_epoch - start >= self.window_s:
            if n > 0 and start is not None and now_epoch - start < 2 * self.window_s:
                pass  # estabilidade parcial não zera: mantém histórico
            else:
                start, n = now_epoch, 0
        if n >= self.max_attempts:
            self.state.update(window_start=start, attempts=n)
            return False
        self.state.update(window_start=start if start is not None else now_epoch,
                          attempts=n + 1)
        return True

    def stable(self, now_epoch: int) -> None:
        """Chamado quando o link completou window_s estável: zera a janela."""
        start = self.state.get("window_start")
        if start is None or now_epoch - start >= self.window_s:
            self.state.update(window_start=now_epoch, attempts=0)
