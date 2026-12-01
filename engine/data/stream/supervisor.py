"""Supervisor do stream público: UM socket multiplexado, UM leitor, fases
explícitas, heartbeat JSON 30s correlacionado, reconexão com backoff+jitter
e orçamento persistente. Puro: transporte, relógios, sleep e RNG injetados.

Readiness só vira "live" após primeiro dado válido + heartbeat confirmado.
429/403/challenge/identidade/relógio inválido -> latch, NUNCA contornar.
Reconexão nunca rearma PARAR TUDO nem muda risco. Sem token: dados públicos.
"""
from __future__ import annotations

import asyncio
import os

from engine.data.stream.core import (IngressError, ReconnectBudget, Registry,
                                     TickValidator, params_digest,
                                     validate_frame)

HEARTBEAT_INTERVAL_S = 30.0
FIRST_DATA_TIMEOUT_S = 60.0
BACKOFF_BASE_S = 5.0
BACKOFF_MAX_S = 300.0

# códigos de erro do provedor que travam (nunca retry/contorno)
LATCH_ERROR_CODES = frozenset({
    "RateLimit", "429", "Forbidden", "403", "ChallengeRequired",
    "InvalidAppID", "AuthorizationRequired", "InputValidationFailed",
    "ClockSkew", "SchemaMismatch",
})


class StreamLatched(RuntimeError):
    """Latch do supervisor: operador precisa intervir. Sem mensagem externa."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _SessionRefused(Exception):
    """Recusa de sessão do provedor (não-latch): escada própria de cooldown,
    separada do flap budget (decisão do Driver, v15)."""

    def __init__(self, code: str):
        super().__init__("session_refused:" + code)
        self.code = code


SESSION_REFUSED_COOLDOWNS_S = (300, 900, 1800)
SESSION_REFUSED_MAX_PER_DAY = 3
SESSION_REFUSED_WINDOW_S = 86400
SESSION_REFUSED_MARKET_CLOSED_RETRY_S = 1800

# Recusas de sessao TRANSIORIAS conhecidas (revisao Driver, v15): SÓ estas
# entram na escada de cooldown; qualquer outro codigo = LATCH na hora
# (desconhecido nao ganha retry).
TRANSIENT_REFUSAL_CODES = frozenset({
    'WrongResponse', 'ServiceUnavailable', 'InternalServerError',
    'RequestTimeout', 'Busy', 'TemporarilyUnavailable',
})

_CODE_OK = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


def _sanitize_error_code(value) -> str:
    """Código do provedor SANITIZADO para stats/latch: whitelist de
    caracteres, teto de 64, vazio -> 'unknown'. Nunca mensagem/corpo."""
    text = str(value or "")
    clean = "".join(ch for ch in text if ch in _CODE_OK)[:64]
    return clean or "unknown"


def _fresh_refusal_state() -> dict:
    """Registro COMPLETO e fresco da escada (ausencia de registro != JSON
    null/partial persistido, que e corrupcao — revisao Driver, v15)."""
    return {"refusals": [], "latched": False, "latch_until": None,
            "cooldown_until": None, "market_closed_until": None,
            "last_seen": 0}


class SessionRefusalBudget:
    """Escada de cooldown para RECUSAS DE SESSÃO do provedor, SEPARADA do
    flap budget de reconexão: 5/15 min entre as duas primeiras tentativas e
    TETO de 3 recusas em janela MÓVEL de 24h — a 3ª recusa já trava (não há
    4ª tentativa); o latch do teto reabre sozinho quando a recusa mais velha
    sai da janela (latch_until persistido). Latch por estado corrompido,
    relógio invertido ou falha de durabilidade é PERMANENTE (latch_until
    None). Nunca contorna limite de uso/CAPTCHA: RateLimit/429/Challenge já
    travam na hora via provider_latch.
    Estado num dict simples com SCHEMA ESTRITO (chaves, tipos, faixas e
    ordem dos timestamps): qualquer desvio = corrompido = latch permanente,
    persistido ANTES de retornar. Espera de mercado fechado
    (market_closed_until) também é durável. Persistência igual à do
    ReconnectBudget."""

    _STATE_KEYS = frozenset({
        "refusals", "latched", "latch_until", "cooldown_until",
        "market_closed_until", "last_seen",
    })

    def __init__(self, *, state: dict | None = None):
        # Ausencia de registro inicializa o registro COMPLETO (revisao
        # Driver, v15); estado fornecido e validado no uso (schema exato).
        self.state = state if state is not None else _fresh_refusal_state()

    def _schema_ok(self, now_epoch: int) -> bool:
        """Schema completo do estado durável (revisao Driver, v15): chaves
        conhecidas, tipos exatos, faixas (sem timestamp negativo) e ordem
        crescente dos timestamps; relogio invertido tambem reprova."""
        s = self.state
        if type(s) is not dict or set(s) != SessionRefusalBudget._STATE_KEYS:
            return False
        raw = s["refusals"]
        if type(raw) is not list:
            return False
        if any(type(t) is not int or t < 0 for t in raw):
            return False
        if raw != sorted(raw) or (raw and now_epoch < raw[-1]):
            return False
        for k in ("cooldown_until", "latch_until", "market_closed_until"):
            v = s[k]
            if v is not None and (type(v) is not int or v < 0):
                return False
        if type(s["latched"]) is not bool:
            return False
        # Relogio invertido contra a ULTIMA OBSERVACAO duravel (last_seen,
        # avancado em record/record_market_closed; status() NAO avanca —
        # limite documentado: deteccao cobre operacoes de escrita).
        if type(s["last_seen"]) is not int or s["last_seen"] < 0:
            return False
        return now_epoch >= s["last_seen"]

    def _persist_corrupt(self) -> None:
        """Hook de durabilidade do latch por corrupcao (subclasse persiste;
        base em memoria nao tem onde gravar)."""

    def _mark_corrupt(self) -> None:
        """Estado invalido = LATCH PERMANENTE, persistido de imediato
        (best-effort) para o boot seguinte nao voltar a ok. Preserva o
        last_seen mais alto ja visto para o latch nao regredir."""
        last = 0
        prev = self.state.get("last_seen") if type(self.state) is dict else 0
        if type(prev) is int and prev >= 0:
            last = prev
        raw = self.state.get("refusals") if type(self.state) is dict else None
        if type(raw) is list:
            ints = [t for t in raw if type(t) is int and t >= 0]
            if ints:
                last = max(last, max(ints))
        self.state.clear()
        self.state.update(refusals=[], latched=True, latch_until=None,
                          cooldown_until=None, market_closed_until=None,
                          last_seen=last)
        try:
            self._persist_corrupt()
        except Exception:
            pass

    def _recent(self, now_epoch: int) -> list:
        """Timestamps dentro da janela movel (schema ja validado)."""
        return [t for t in self.state.get("refusals", [])
                if now_epoch - t < SESSION_REFUSED_WINDOW_S]

    def _sticky_latch(self, now_epoch: int) -> bool:
        """Latch ativo? O latch de TETO reabre ao deslizar a janela; o
        permanente (latch_until None) nunca reabre sozinho."""
        if self.state.get("latched") is not True:
            return False
        until = self.state.get("latch_until")
        if until is None or now_epoch < until:
            return True
        self.state.update(latched=False, latch_until=None)  # janela deslizou
        return False

    def record(self, now_epoch: int) -> int:
        """Registra a recusa e devolve o cooldown em segundos; -1 = latch.
        TETO 3/24h: a 3a recusa ja devolve -1 (nao ha 4a tentativa)."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        if self._sticky_latch(now_epoch):
            return -1
        recent = self._recent(now_epoch)
        recent.append(now_epoch)
        n = len(recent)
        if n >= SESSION_REFUSED_MAX_PER_DAY:
            self.state.update(refusals=recent, latched=True,
                              latch_until=recent[0] + SESSION_REFUSED_WINDOW_S,
                              cooldown_until=None, last_seen=now_epoch)
            return -1
        cooldown = SESSION_REFUSED_COOLDOWNS_S[
            min(n, len(SESSION_REFUSED_COOLDOWNS_S)) - 1]
        self.state.update(refusals=recent, latched=False, latch_until=None,
                          cooldown_until=now_epoch + cooldown,
                          last_seen=now_epoch)
        return cooldown

    def record_market_closed(self, now_epoch: int) -> int:
        """Mercado COMPROVADAMENTE fechado (trading_times): agenda a espera
        fixa DURAVEL sem consumir a escada; -1 = latch (estado invalido ou
        ja travado)."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return -1
        if self._sticky_latch(now_epoch):
            return -1
        self.state["market_closed_until"] = (
            now_epoch + SESSION_REFUSED_MARKET_CLOSED_RETRY_S)
        self.state["last_seen"] = now_epoch
        return SESSION_REFUSED_MARKET_CLOSED_RETRY_S

    def status(self, now_epoch):
        """Consulta de subida/retomada (revisao Driver, v15): ('latched', None)
        | ('wait', segundos_restantes) | ('ok', 0). Um processo NOVO le o
        estado persistido e honra latch, cooldown e espera de mercado
        fechado em vez de tentar na hora. Estado invalido vira latch
        permanente persistido ANTES de responder."""
        if type(now_epoch) is not int:
            raise ValueError('refusal clock')
        if not self._schema_ok(now_epoch):
            self._mark_corrupt()
            return ('latched', None)
        if self._sticky_latch(now_epoch):
            return ('latched', None)
        cooldown_until = self.state.get("cooldown_until")
        if type(cooldown_until) is int and now_epoch < cooldown_until:
            return ('wait', cooldown_until - now_epoch)
        mc_until = self.state.get("market_closed_until")
        if type(mc_until) is int and now_epoch < mc_until:
            return ('wait', mc_until - now_epoch)
        return ('ok', 0)


class TransientDisconnect(Exception):
    """Queda transitória: único caminho que permite reconexão."""


class StreamSupervisor:
    """Um supervisor por feed/identidade. Transporte injetado:
    factory() -> conn com async send(str), async recv(timeout_s) -> frame
    (TimeoutError sem frame; TransientDisconnect ao fechar) e close().
    O recv com timeout é do transporte: o supervisor NUNCA envolve o
    iterador compartilhado em wait_for (cancelamento corromperia o leitor)."""

    def __init__(self, transport_factory, *, registry: Registry | None = None,
                 clock, monotonic, sleep=asyncio.sleep, rng=None,
                 budget: ReconnectBudget | None = None,
                 refusal_budget: "SessionRefusalBudget | None" = None,
                 heartbeat_s: float = HEARTBEAT_INTERVAL_S,
                 first_data_timeout_s: float = FIRST_DATA_TIMEOUT_S,
                 stale_after_s: float = 120.0,
                 backoff_base_s: float = BACKOFF_BASE_S,
                 backoff_max_s: float = BACKOFF_MAX_S,
                 rss_kb=None, rss_limit_kb=None, on_disconnect=None,
                 memory_directory=None, market_closed=None):
        if memory_directory is not None:
            if not isinstance(memory_directory, (str, os.PathLike)):
                raise ValueError("invalid_memory_directory")
        # Hook mercado-fechado (trading_times, revisao Driver v15): callable
        # sem args -> bool; None desliga o desvio (recusa consome orcamento).
        if market_closed is not None and not callable(market_closed):
            raise ValueError("invalid_market_closed_hook")
        self._market_closed = market_closed
        self._memory_directory = memory_directory
        self._on_disconnect = on_disconnect
        self._factory = transport_factory
        self.registry = registry or Registry()
        self._clock, self._monotonic, self._sleep = clock, monotonic, sleep
        self._rng = rng or (lambda: 0.0)  # jitter determinístico em teste
        self.budget = budget or ReconnectBudget(max_attempts=3, window_s=600)
        self.refusal_budget = refusal_budget or SessionRefusalBudget()
        self.heartbeat_s = float(heartbeat_s)
        self.first_data_timeout_s = float(first_data_timeout_s)
        self.stale_after_s = float(stale_after_s)
        self.backoff_base_s = float(backoff_base_s)
        self.backoff_max_s = float(backoff_max_s)
        # medidor RSS claro (KiB): guard impede restart loop apertado
        self._rss_kb = rss_kb
        # teto do guard: o boot real MEDE o teto do ambiente (cgroup) e passa
        # em rss_limit_kb; a constante é só o fallback conservador offline
        self._rss_limit_kb = int(rss_limit_kb) if rss_limit_kb is not None else 128 * 1024
        self.phase = "stopped"
        self.readiness = "offline"
        self._connected_at = float("inf")
        self.last_data_at: dict[str, float] = {}
        self.heartbeat_confirmed = False
        self._req_seq = 0
        self._conn = None
        self._pending_pings: dict[int, float] = {}
        self.stats = {"frames": 0, "rejected": 0, "reconnects": 0}
        self._socket_id = 0  # geração do socket: assinatura vale só nele
        if self._memory_directory is not None:
            from engine.storage.forex_demo_memory_json import load_memory_snapshot, stats_from_snapshot
            snap = load_memory_snapshot(self._memory_directory, conta='DEMO', kind='stream_stats')
            if snap is not None:
                self.stats.update(stats_from_snapshot(snap))

    def _next_req_id(self) -> int:
        self._req_seq += 1
        return self._req_seq

    def _guard_resources(self) -> None:
        if self._rss_kb is not None and self._rss_kb() >= self._rss_limit_kb:
            raise StreamLatched("rss_limit")

    def subscribe_requests(self, symbols) -> list[dict]:
        """UMA assinatura por símbolo POR SOCKET. Dedup pela registry dentro
        do mesmo socket; num socket novo (reconexão) TODA entrada é
        reassinada exatamente 1 vez — a assinatura anterior morreu com a
        conexão. Consumers não crescem em reconexão (mesmo consumidor)."""
        out = []
        for symbol in symbols:
            digest = params_digest({"ticks": symbol})
            entry = self.registry.get("ticks", symbol, digest)
            if entry is not None and entry.get("socket_id") == self._socket_id:
                continue  # já assinado NESTE socket
            if entry is None:
                entry = self.registry.acquire("ticks", symbol, digest,
                                              self._next_req_id())
            else:
                self.registry.rekey_request(entry, self._next_req_id())
                entry["consumers"] = 1
            entry["socket_id"] = self._socket_id
            out.append({"ticks": symbol, "subscribe": 1,
                        "req_id": entry["req_id"]})
        return out

    async def _open(self, symbols) -> None:
        self._guard_resources()
        self.phase = "connecting"
        self._socket_id += 1
        self._connected_at = self._monotonic()
        try:
            self._conn = await self._factory()
            self.phase = "subscribing"
            for req in self.subscribe_requests(symbols):
                await self._conn.send(__import__("json").dumps(req))
        except (StreamLatched, TransientDisconnect):
            await self._safe_close()
            raise
        except (OSError, asyncio.TimeoutError) as exc:
            # DNS/connect/send falham como TRANSITÓRIO: reconexão com backoff
            # (403/429/challenge chegam como StreamLatched da factory, sem retry)
            await self._safe_close()
            raise TransientDisconnect("connect_failed") from exc
        self.phase = "live_wait"

    async def _handle_message(self, msg: dict, validator: TickValidator,
                              on_tick) -> None:
        if not isinstance(msg, dict):
            raise IngressError("invalid_json")
        if "error" in msg:
            # Código registrado SANITIZADO (decisão do Driver, v15): nunca a
            # mensagem/corpo do provedor em stats ou exceções.
            code = _sanitize_error_code((msg.get("error") or {}).get("code"))
            self.stats["last_provider_error"] = code
            if code in LATCH_ERROR_CODES:
                raise StreamLatched("provider_latch:" + code)
            if code not in TRANSIENT_REFUSAL_CODES:
                # Desconhecido = LATCH, nao retry (revisao Driver, v15): so a
                # allowlist de recusas transitorias entra na escada.
                raise StreamLatched("session_refused_latch:" + code)
            raise IngressError("session_refused:" + code)
        req_id = msg.get("req_id")
        if msg.get("msg_type") == "ping" or "ping" in msg:
            if req_id in self._pending_pings:
                del self._pending_pings[req_id]
                self.heartbeat_confirmed = True
            return
        sub = msg.get("subscription")
        if isinstance(sub, dict) and req_id is not None:
            entry = self.registry.by_req_id(req_id)
            if entry is not None and entry["subscription_id"] is None:
                self.registry.attach_subscription(req_id, str(sub.get("id")))
            elif entry is None:
                raise IngressError("unknown_subscription")
        if msg.get("msg_type") == "tick":
            tick = msg.get("tick")
            tick_sub = (tick or {}).get("id")
            sym = (tick or {}).get("symbol")
            if tick_sub is not None and not any(
                    e["subscription_id"] == tick_sub for e in self.registry.entries()):
                raise IngressError("unknown_subscription")
            clean = validator.tick(tick, now_epoch=int(self._clock()))
            self.last_data_at[clean["symbol"]] = self._monotonic()
            if on_tick is not None:
                on_tick(clean)
        self.stats["frames"] += 1

    async def _heartbeat_once(self) -> None:
        req_id = self._next_req_id()
        self._pending_pings[req_id] = self._monotonic()
        await self._conn.send(__import__("json").dumps({"ping": 1, "req_id": req_id}))

    def _stale(self, symbols) -> bool:
        """Símbolo com dado: stale pela idade. Símbolo sem NENHUM dado: stale
        só depois da graça de primeiro dado (não é infinitamente velho)."""
        now = self._monotonic()
        for s in symbols:
            last = self.last_data_at.get(s)
            if last is None:
                if now - self._connected_at > self.first_data_timeout_s:
                    return True
            elif now - last > self.stale_after_s:
                return True
        return False

    async def run(self, symbols, *, validator: TickValidator, on_tick=None,
                  should_stop=None, on_iteration=None) -> str:
        """Laço principal. on_iteration (opcional): chamado a cada passada do laço interno (progresso real,
        nao timer); falha do callback nunca mata o laço. Retorna o motivo terminal: stopped ou latched:*."""
        should_stop = should_stop or (lambda: False)
        # Retomada (revisao Driver, v15): um processo NOVO honra o cooldown e
        # o latch DURAVEIS da escada de recusas em vez de tentar na hora.
        st, rem = self.refusal_budget.status(int(self._clock()))
        if st == 'latched':
            self.phase = "latched"
            raise StreamLatched("session_refused_latch:restart")
        if st == 'wait':
            await self._sleep(rem)
        backoff = self.backoff_base_s
        while not should_stop():
            try:
                await self._open(symbols)
                first_data_deadline = self._monotonic() + self.first_data_timeout_s
                next_ping = self._monotonic() + self.heartbeat_s
                while not should_stop():
                    self._guard_resources()
                    if on_iteration is not None:
                        try:
                            on_iteration()
                        except Exception:
                            pass
                    now = self._monotonic()
                    if now >= next_ping:
                        await self._heartbeat_once()
                        next_ping = now + self.heartbeat_s
                    if self.last_data_at and self.heartbeat_confirmed:
                        self.readiness = "live"
                        self.phase = "live"
                        self.stats["went_live"] = True
                        self.budget.stable(int(self._clock()))
                    if not self.last_data_at and now > first_data_deadline:
                        raise TransientDisconnect("first_data_timeout")
                    if self.last_data_at and self._stale(symbols):
                        raise TransientDisconnect("stale_data")
                    if self._pending_pings and any(
                            now - sent > self.heartbeat_s
                            for sent in self._pending_pings.values()):
                        raise TransientDisconnect("pong_timeout")
                    try:
                        raw = await self._conn.recv(1.0)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        msg = validate_frame(raw, now_epoch=int(self._clock()))
                        await self._handle_message(msg, validator, on_tick)
                    except IngressError as exc:
                        self.stats["rejected"] += 1
                        reason = str(exc.args[0]) if exc.args else ""
                        if reason.startswith("session_refused:"):
                            # Recusa de sessão: não é frame inválido — passa
                            # pela escada própria de cooldown (fora do flap).
                            raise _SessionRefused(reason.split(":", 1)[1])
                        # frame inválido não derruba o link; gap é marcado
                        # pelo consumidor via cobertura, nunca silenciado
                break
            except StreamLatched:
                self.phase = "latched"
                self.readiness = "offline"
                await self._safe_close()
                raise
            except TransientDisconnect as exc:
                self.stats["reconnects"] += 1
                if self._on_disconnect is not None:
                    try:  # gap é DADO; falha do callback nunca mata o laço
                        self._on_disconnect(
                            str(exc.args[0]) if exc.args else "transient_other")
                    except Exception:
                        pass
                self.phase = "degraded"
                self.readiness = "offline"
                self.heartbeat_confirmed = False
                self.last_data_at = {}
                self._pending_pings = {}
                self._connected_at = float("inf")
                await self._safe_close()
                if not self.budget.allow(int(self._clock())):
                    self.phase = "latched"
                    raise StreamLatched("reconnect_budget_exhausted")
                jitter = backoff * 0.5 * float(self._rng())
                await self._sleep(min(backoff + jitter, self.backoff_max_s))
                backoff = min(backoff * 2, self.backoff_max_s)
            except _SessionRefused as exc:
                # Escada SEPARADA do flap budget (decisão do Driver, v15):
                # 5/15/30 min entre tentativas, teto 3 recusas/24h -> latch.
                self.stats["reconnects"] += 1
                if self._on_disconnect is not None:
                    try:  # gap é DADO; falha do callback nunca mata o laço
                        self._on_disconnect("session_refused")
                    except Exception:
                        pass
                self.phase = "degraded"
                self.readiness = "offline"
                self.heartbeat_confirmed = False
                self.last_data_at = {}
                self._pending_pings = {}
                self._connected_at = float("inf")
                # Persiste ANTES de fechar (revisao Driver, v15): uma falha
                # durante o close nao pode perder a recusa registrada.
                # Mercado FECHADO por trading_times (nao pela escada): a
                # recusa nao consome o orcamento quando o mercado esta
                # COMPROVADAMENTE fechado — veredito EXATO True; qualquer
                # outro valor (truthy ou excecao do hook) segue a escada.
                # A espera e DURAVEL: reboot honra o restante via status().
                verdict = None
                if self._market_closed is not None:
                    try:
                        verdict = self._market_closed()
                    except Exception:
                        verdict = None
                if verdict is True:
                    now = int(self._clock())
                    # Chaves ADITIVAS so quando o caminho dispara (dict
                    # inicial de stats e pinado por teste legado).
                    self.stats["market_closed_retries"] = (
                        self.stats.get("market_closed_retries", 0) + 1)
                    self.stats["last_market_closed_at"] = now
                    wait_s = self.refusal_budget.record_market_closed(now)
                    await self._safe_close()
                    if wait_s < 0:
                        self.phase = "latched"
                        raise StreamLatched("session_refused_latch:" + exc.code)
                    await self._sleep(wait_s)
                    continue
                cooldown = self.refusal_budget.record(int(self._clock()))
                await self._safe_close()
                if cooldown < 0:
                    self.phase = "latched"
                    raise StreamLatched("session_refused_latch:" + exc.code)
                await self._sleep(cooldown)
            except asyncio.CancelledError:
                break
        self.phase = "stopped"
        self.readiness = "offline"
        await self._safe_close()
        return "stopped"

    async def _safe_close(self) -> None:
        """Fecha socket e limpa pendentes antes de qualquer novo handshake;
        cancelamento não é erro a repetir."""
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                await conn.close()
            except Exception:
                pass  # close best-effort; forget limitado é fase do consumidor
        if self._memory_directory is not None:
            try:
                from engine.storage.forex_demo_memory_json import save_memory_snapshot, snapshot_stream_stats
                save_memory_snapshot(self._memory_directory, snapshot_stream_stats(self.stats))
            except Exception:
                pass  # persistencia best-effort; nunca derruba o supervisor
