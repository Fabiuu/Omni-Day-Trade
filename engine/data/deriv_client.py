"""Cliente assíncrono mínimo para o WebSocket da Deriv."""
from __future__ import annotations

from engine.data.w3_selector import APPROVED_SYMBOLS
# UNION segura (frozenset | frozenset -> frozenset): adiciona R_100 ao universo público
PUBLIC_APPROVED_SYMBOLS: frozenset = APPROVED_SYMBOLS | frozenset({"R_100"})

import asyncio
import json
import math
import time
from typing import Any

import websockets

from engine.models import Candle, Tick


class DerivError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


class DerivClient:
    def __init__(self, ws_url: str, app_id: int, token: str = "", log=None):
        self._log = log  # callable(causa, detalhe) ou None (sem log)
        self.ws_url = ws_url
        self.app_id = app_id
        self.token = token
        self._ws = None
        self._reader: asyncio.Task | None = None
        self._req_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._tick_queues: dict[str, asyncio.Queue] = {}
        self._sub_queues: dict[int, asyncio.Queue] = {}
        # Geracao da CONEXAO: cada future/fila registra a geracao em que nasceu. O fim de um read_loop antigo (EOF,
        # erro, cancel) so avisa o que e DELE; nunca cancela futures/filas de uma conexao nova.
        self._conn_gen = 0
        self._pending_gen: dict[int, int] = {}
        self._sub_gen: dict[int, int] = {}
        self._tick_gen: dict[str, int] = {}
        self._conns: dict[int, tuple] = {}     # geracao -> (ws, reader): DONO de todos os recursos de conexao vivos
        self._cleanup_pending: set[int] = set()
        self._cleanup_timeout_s = 10.0         # limite de CADA etapa da aposentadoria (reader, close); estourou => pendente
        self._close_tasks: dict[int, asyncio.Task] = {}   # close do ws como task REGISTRADA (nunca orfa)
        self._life: asyncio.Lock | None = None   # lifecycle lock: connect/close SERIALIZADOS (criado no loop em uso)
        self._closing = False                  # True enquanto close() roda: novos call/subscribe/authorize recusados
        self._epoch = 0                        # incrementa a cada transicao (connect/close); snapshot de auth antigo morre
        self._dirty = False                    # cleanup pendente apos connect: cliente inutilizavel ate close() concluir
        self._auth: dict | None = None         # authorize atado a UMA conexao (geracao); invalidado na troca/close

    @property
    def cleanup_timeout_s(self) -> float:
        return self._cleanup_timeout_s

    @cleanup_timeout_s.setter
    def cleanup_timeout_s(self, v) -> None:
        if type(v) not in (int, float) or isinstance(v, bool) or not math.isfinite(v) or v <= 0:
            raise ValueError("cleanup_timeout_s deve ser numero finito e positivo")
        self._cleanup_timeout_s = float(v)

    async def _retire(self, gen: int) -> None:
        """Cancela e AGUARDA o reader da geracao e fecha o socket dela. A geracao SO sai do registry depois do fechamento
        CONFIRMADO; cancelamento externo na espera ou falha do close deixam-na registrada (cleanup_pending) para o proximo
        close()/connect() tentar de novo."""
        entry = self._conns.get(gen)
        if entry is None:
            return
        ws, reader = entry
        self._cleanup_pending.add(gen)
        if not reader.done():
            reader.cancel()
        _done, still = await asyncio.wait({reader}, timeout=self.cleanup_timeout_s)   # cancelamento EXTERNO propaga
        if still:
            raise RuntimeError("reader nao encerrou no prazo (cleanup_pending)")
        # PRAZO DURO: o close roda como task REGISTRADA e esperamos com asyncio.wait (nao cancela a task). Estourou =>
        # a task continua referenciada em _close_tasks (nada de close orfao) e o proximo retry a REUSA (um unico close).
        task = self._close_tasks.get(gen)
        if task is None:
            task = asyncio.ensure_future(ws.close())
            self._close_tasks[gen] = task
        _d, waiting = await asyncio.wait({task}, timeout=self.cleanup_timeout_s)
        if waiting:
            raise RuntimeError("close do socket estourou o prazo (cleanup_pending)")
        self._close_tasks.pop(gen, None)
        if task.cancelled():
            raise RuntimeError("close do socket foi cancelado")
        if task.exception() is not None:
            raise task.exception()
        # Confirmacao EXPLICITA: estado ausente/ilegivel/diferente de CLOSED NAO confirma (sem default favoravel).
        if getattr(getattr(ws, "state", None), "name", None) != "CLOSED":
            raise RuntimeError("socket nao confirmou fechamento")
        self._conns.pop(gen, None)
        self._cleanup_pending.discard(gen)

    @property
    def epoch(self) -> int:
        return self._epoch

    def lifecycle_clean_state(self) -> dict[str, Any]:
        """Snapshot SOMENTE LEITURA: clean=False se dirty/closing/cleanup pendente; clean=True so significa NENHUM dirty/closing/cleanup
        conhecido (vale ate antes de connect e apos close): NAO e conectado/ws OPEN/reader vivo/autorizado/pronto, nao e gate de operacao. E um instantaneo
        (valido so ate o proximo await); quem o usa deve recapturar epoch+gen apos cada await. Nao e sessao nem lease."""
        pending = tuple(sorted(self._cleanup_pending))
        return {"clean": not (self._dirty or self._closing or pending), "dirty": self._dirty, "closing": self._closing,
                "cleanup_pending": pending, "epoch": self._epoch, "gen": self._conn_gen}

    def readiness_state(self) -> dict[str, Any]:
        """Snapshot SOMENTE LEITURA de prontidao LOCAL da conexao atual (contrato separado de lifecycle_clean_state):
        connected (gen atual registrada), reader_alive, ws_open (state.name == "OPEN"), authorized (auth_state() valido
        para esta gen+epoch) e ready = todos + clean. E instantaneo (vale ate o proximo await; recapturar epoch+gen).
        NAO prova DEMO alem do que o broker declarou, nao e sessao/owner/lease e nao autoriza operacao (gate False)."""
        clean = self.lifecycle_clean_state()
        entry = self._conns.get(self._conn_gen)
        connected = entry is not None and self._ws is entry[0] and self._reader is entry[1]
        reader_alive = bool(connected and not entry[1].done())
        ws_open = bool(connected and getattr(getattr(entry[0], "state", None), "name", "") == "OPEN")
        authorized = self.auth_state() is not None
        return {"ready": bool(clean["clean"] and connected and reader_alive and ws_open and authorized),
                "clean": clean["clean"], "connected": connected, "reader_alive": reader_alive, "ws_open": ws_open,
                "authorized": authorized, "epoch": clean["epoch"], "gen": clean["gen"]}

    def _folha(self, detalhe: str) -> None:
        if self._log is not None:
            self._log("coletor_runtime", detalhe)

    def _lock(self) -> asyncio.Lock:
        if self._life is None:
            self._life = asyncio.Lock()
        return self._life

    async def connect(self) -> None:
        async with self._lock():
            await self._connect_locked()

    async def _connect_locked(self) -> None:
        try:
            ws = await websockets.connect(f"{self.ws_url}?app_id={self.app_id}")
        except Exception:
            self._folha("ws_queda")  # falha de conexao (1 por tentativa)
            raise
        old = list(self._conns)
        self._auth = None                      # conexao nova NAO herda authorize
        self._epoch += 1
        self._conn_gen += 1
        gen = self._conn_gen
        self._ws = ws
        self._reader = asyncio.create_task(self._read_loop(ws, gen))
        self._conns[gen] = (ws, self._reader)
        for g in old:                          # troca: geracao(oes) antiga(s) fechadas e aguardadas, sem tocar a nova
            try:
                await self._retire(g)
            except asyncio.CancelledError:
                self._dirty = True
                raise
            except Exception:
                self._dirty = True             # nova publicada, antiga pendente: cliente INUTILIZAVEL ate close() concluir
                raise

    @staticmethod
    def _notify_eof(queue: asyncio.Queue) -> None:
        """Avisa a fila do término mesmo cheia: libera um slot se preciso —
        nenhum consumidor fica pendurado em queue.get após EOF/erro."""
        msg = {"error": {"code": "Disconnect", "message": ""}}
        try:
            queue.put_nowait(msg)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(msg)
            except asyncio.QueueFull:
                pass

    async def _read_loop(self, ws=None, gen=None) -> None:
        ws = self._ws if ws is None else ws
        gen = self._conn_gen if gen is None else gen
        mine_p = lambda: [(k, f) for k, f in list(self._pending.items()) if self._pending_gen.get(k) == gen]  # noqa: E731
        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("msg_type") == "tick":
                    tick = msg.get("tick", {})
                    sym = tick.get("symbol")
                    queue = self._tick_queues.get(sym)
                    if queue is not None and self._tick_gen.get(sym) == gen:
                        try:
                            queue.put_nowait(tick)
                        except asyncio.QueueFull:
                            # consumidor lento: canal morre com Disconnect
                            # explicito, nunca perda silenciosa nem fila sem teto
                            self._notify_eof(queue)
                req_id = msg.get("req_id")
                queue = self._sub_queues.get(req_id)
                if queue is not None and self._sub_gen.get(req_id) != gen:
                    queue = None
                if queue is not None:
                    try:
                        queue.put_nowait(msg)  # canal persistente: todo update chega
                    except asyncio.QueueFull:
                        # consumidor lento é bug do consumidor: o canal morre
                        # com Disconnect explícito, nunca com perda silenciosa
                        self._notify_eof(queue)
                    continue
                future = self._pending.get(req_id)
                if future is not None and not future.done() and self._pending_gen.get(req_id) == gen:
                    future.set_result(msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # erro real da conexao: 1 linha por episodio, SO se a conexao
            # ainda e a corrente e nao ha close local em andamento (mesmo
            # criterio do EOF: geracao aposentada/fechamento local NAO logam)
            if not self._closing and gen == self._conn_gen:
                self._folha("ws_queda")
            for _k, future in mine_p():
                if not future.done():
                    future.set_exception(exc)
        else:
            # EOF normal (async for terminou sem excecao): so e queda se for
            # INESPERADO - conexao ainda corrente e sem close() local.
            # Geracao aposentada (swap) ou close local NAO logam.
            if not self._closing and gen == self._conn_gen:
                self._folha("ws_queda")
        finally:
            if self._auth is not None and self._auth.get("gen") == gen:
                self._auth = None               # EOF/erro/cancel desta conexao invalida o authorize DELA (nunca o de outra)
            # EOF normal (async for termina sem exceção), cancel ou erro: os canais/futures DESTA conexao sao avisados.
            # Nada fica pendurado, e nada de conexao NOVA e tocado.
            for _k, future in mine_p():
                if not future.done():
                    future.set_exception(DerivError("Disconnect", ""))
            for k, queue in list(self._sub_queues.items()):
                if self._sub_gen.get(k) == gen:
                    self._notify_eof(queue)
            for sym, queue in list(self._tick_queues.items()):
                if self._tick_gen.get(sym) == gen:
                    self._notify_eof(queue)

    async def call(self, request: dict[str, Any]) -> dict[str, Any]:
        self._require_clean()
        if self._ws is None:
            raise RuntimeError("cliente Deriv não conectado")
        self._req_id += 1
        req_id = self._req_id
        request = {**request, "req_id": req_id}
        future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = future
        gen, epoch = self._conn_gen, self._epoch
        self._pending_gen[req_id] = gen
        try:
            await self._ws.send(json.dumps(request))
            response = await asyncio.wait_for(future, timeout=30)
        finally:
            self._pending.pop(req_id, None)
            self._pending_gen.pop(req_id, None)
        if gen != self._conn_gen or epoch != self._epoch:
            # resposta ja pronta de conexao anterior: NAO e evidencia da sessao atual
            raise DerivError("Disconnect", "conexao trocada durante call")
        if "error" in response:
            error = response["error"]
            raise DerivError(error["code"], error["message"])
        return response

    async def subscribe_channel(self, request: dict[str, Any]):
        """UMA assinatura por chamada; devolve (req_id, fila de updates).
        Cada update chega na fila com o mesmo req_id; o consumidor itera até
        o terminal e chama forget_once UMA vez."""
        self._require_clean()
        if self._ws is None:
            raise RuntimeError("cliente Deriv não conectado")
        self._req_id += 1
        req_id = self._req_id
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._sub_queues[req_id] = queue
        gen, epoch = self._conn_gen, self._epoch
        self._sub_gen[req_id] = gen
        try:
            await self._ws.send(json.dumps({**request, "req_id": req_id}))
            if gen != self._conn_gen or epoch != self._epoch:
                raise DerivError("Disconnect", "conexao trocada durante subscribe")   # nao devolve canal de conexao antiga
        except BaseException:                   # inclui CancelledError: limpa e RE-LEVANTA (sem retry, sem lifecycle)
            self._sub_queues.pop(req_id, None)  # envio falhou/cancelado: canal não fica órfão
            self._sub_gen.pop(req_id, None)
            raise
        return req_id, queue

    async def forget_once(self, subscription_id) -> None:
        """forget UMA vez; ACK/erro é contabilizado pelo chamador, sem retry."""
        await self.call({"forget": subscription_id})

    def drop_channel(self, req_id: int) -> None:
        self._sub_queues.pop(req_id, None)
        self._sub_gen.pop(req_id, None)

    async def ping(self) -> dict[str, Any]:
        return await self.call({"ping": 1})

    async def authorize(self) -> dict[str, Any]:
        self._require_clean()
        gen, epoch = self._conn_gen, self._epoch
        self._auth = None                       # nova tentativa nunca herda prova anterior (nem em caso de falha)
        response = await self.call({"authorize": self.token})
        auth = response.get("authorize") if isinstance(response, dict) else None
        # ESTRITO: is_virtual tem de ser o inteiro 1 (True, 1.0, "1", ausente ou qualquer outra coisa => recusa) e a
        # resposta precisa trazer loginid e currency string nao vazios. Nao e prova de DEMO alem do que o broker declara.
        if not (isinstance(auth, dict) and type(auth.get("is_virtual")) is int and auth["is_virtual"] == 1
                and isinstance(auth.get("loginid"), str) and auth["loginid"]
                and isinstance(auth.get("currency"), str) and auth["currency"]):
            raise DerivError("RealAccountForbidden", "conta real proibida: use apenas o token da demo")
        if gen != self._conn_gen or epoch != self._epoch or gen not in self._conns:
            raise DerivError("Disconnect", "conexao trocada durante authorize")     # resposta de outra conexao: nao vale
        self._auth = {"gen": gen, "epoch": epoch, "loginid": auth["loginid"], "currency": auth["currency"],
                      "is_virtual": auth["is_virtual"]}      # evidencia estrita do broker (int 1), preservada
        return response

    def _require_clean(self) -> None:
        if self._closing:
            raise RuntimeError("cliente Deriv em close(): aguarde o fim do close antes de usar")
        if self._dirty or self._cleanup_pending:
            raise RuntimeError("cliente Deriv com cleanup pendente: chame close() ate concluir antes de usar")

    def auth_state(self):
        """Authorize valido SO para a conexao atual (geracao + socket vivo). conn_gen NAO e sessao autorizada nem prova
        de DEMO: reflete apenas o que o broker declarou nesta conexao."""
        a = self._auth
        if self._dirty or a is None or a.get("epoch") != self._epoch or a["gen"] != self._conn_gen or a["gen"] not in self._conns:
            return None
        if type(a.get("is_virtual")) is not int or a["is_virtual"] != 1:
            return None                         # revalida a evidencia estrita (ausente/bool/float/str/0 => sem prova)
        ws, reader = self._conns[a["gen"]]
        if reader.done() or getattr(getattr(ws, "state", None), "name", "") != "OPEN":
            return None                         # registry nao e prova de vivacidade
        return dict(a)

    async def get_candles(
        self, symbol: str, granularity_s: int, count: int
    ) -> list[Candle]:
        """Baixa candles em páginas limitadas a 5000 registros pela API."""
        if count <= 0:
            return []

        candles_by_epoch: dict[int, Candle] = {}
        remaining = count
        end: str | int = "latest"
        while remaining > 0:
            page_count = min(remaining, 5000)
            response = await self.call({
                "ticks_history": symbol,
                "adjust_start_time": 1,
                "count": page_count,
                "end": end,
                "granularity": granularity_s,
                "style": "candles",
            })
            page = response.get("candles", [])
            if not page:
                break
            for item in page:
                epoch = int(item["epoch"])
                candles_by_epoch[epoch] = Candle(
                    symbol=symbol,
                    granularity_s=granularity_s,
                    epoch=epoch,
                    open=float(item["open"]),
                    high=float(item["high"]),
                    low=float(item["low"]),
                    close=float(item["close"]),
                )
            remaining = count - len(candles_by_epoch)
            oldest_epoch = min(int(item["epoch"]) for item in page)
            end = oldest_epoch - 1
            if len(page) < page_count:
                break
        return [candles_by_epoch[epoch] for epoch in sorted(candles_by_epoch)]

    async def subscribe_ticks(self, symbol: str):
        self._require_clean()
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        replaced = self._tick_queues.get(symbol)
        if replaced is not None:
            self._notify_eof(replaced)         # consumidor da fila substituida termina, nao fica pendurado
        self._tick_queues[symbol] = queue
        self._tick_gen[symbol] = self._conn_gen
        try:
            await self.call({"ticks": symbol, "subscribe": 1})
            while True:
                tick = await queue.get()
                if "error" in tick:  # EOF/erro do socket: o iterador TERMINA
                    return
                yield Tick(
                    symbol=tick["symbol"], epoch=tick["epoch"], quote=tick["quote"],
                    pip_size=tick["pip_size"], received_ms=time.time_ns() // 1_000_000,
                )
        finally:
            # saida do consumidor (break/cancel/aclose/EOF): a fila sai do
            # registro; sem isto ela acumulava ticks sem teto para sempre
            if self._tick_queues.get(symbol) is queue:
                self._tick_queues.pop(symbol, None)
                self._tick_gen.pop(symbol, None)

    async def close(self) -> None:
        async with self._lock():
            await self._close_locked()

    async def _close_locked(self) -> None:
        self._closing = True
        try:
            await self._close_body()
        finally:
            self._closing = False

    async def _close_body(self) -> None:
        self._epoch += 1
        for queue in self._sub_queues.values():
            self._notify_eof(queue)
        self._sub_queues.clear()
        self._sub_gen.clear()
        for queue in self._tick_queues.values():
            self._notify_eof(queue)
        self._tick_queues.clear()
        self._tick_gen.clear()
        self._auth = None
        failed = None
        for g in list(self._conns):             # drena TODAS as geracoes (nao so a ultima); falha nao pula as demais
            try:
                await self._retire(g)
            except asyncio.CancelledError:
                self._dirty = True             # close interrompido: inutilizavel ate close() concluir
                raise
            except Exception as exc:
                failed = failed or exc
        if failed is not None:
            self._dirty = True                 # geracao nao confirmada: inutilizavel ate close() concluir
            raise failed                        # as nao confirmadas seguem no registry (cleanup_pending)
        # reader/ws correntes SEMPRE estao registrados e ja foram aposentados acima (um unico close por socket):
        self._reader = None
        self._ws = None
        self._dirty = False                     # tudo registrado foi fechado com confirmacao


PUBLIC_OPTIONS_WS = 'wss://api.derivws.com/trading/v1/options/ws/public'


class PublicEndpointBlocked(DerivError):
    """Terminal public transport block. Never authorize or retry this session."""
    def __init__(self, status):
        self.status = status
        super().__init__("PublicEndpointBlocked", f"HTTP {status}")


class PublicDerivClient(DerivClient):
    """Public Deriv API client (no auth) for ticks, history, symbols, trading_times.

    Single shared websocket, one subscription per symbol, ping 30s.
    History rate limited to 1 req/2s.
    f9q (decisão registrada): ping_interval=30/ping_timeout=20 de
    fato (o docstring ja dizia 30s; estava None) - keepalive detecta
    socket ocioso morto e a reconexao EXISTENTE entra. Nada em ordens.
    """
    def __init__(self, log=None):
        super().__init__(PUBLIC_OPTIONS_WS, 0, "", log=log)
        self._terminal_block = None
        self._public_requests = {}  # gen -> {req_id: (expected, subscription)}
        self._history_last_call = 0.0
        self._history_min_interval = 2.0  # 1 req/2s

    async def _connect_locked(self):
        if self._terminal_block is not None:
            raise self._terminal_block
        try:
            ws = await websockets.connect(
                PUBLIC_OPTIONS_WS, proxy=None, open_timeout=15,
                close_timeout=2, ping_interval=30, ping_timeout=20,
                compression=None, max_size=65536, max_queue=4)
        except Exception as exc:
            self._folha("ws_queda")
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if type(status) is int and status in (403, 429, 520):
                self._terminal_block = PublicEndpointBlocked(status)
                raise self._terminal_block from exc
            raise
        old = list(self._conns)
        self._auth = None
        self._epoch += 1
        self._conn_gen += 1
        gen = self._conn_gen
        self._ws = ws
        self._reader = asyncio.create_task(self._read_loop(ws, gen))
        self._conns[gen] = (ws, self._reader)
        for previous in old:
            try:
                await self._retire(previous)
            except BaseException:
                self._dirty = True
                raise

    def _validate_public_tick(self, message, gen):
        """Only validate tick messages; allow other message types through."""
        if not isinstance(message, dict):
            raise DerivError("InvalidPublicTick", "shape")
        if message.get("error") is not None:
            raise DerivError("PublicApiError", "error_envelope")
        # Only validate tick messages; other types (active_symbols, trading_times, candles, ping) pass through
        if message.get("msg_type") != "tick":
            return
        gen_requests = self._public_requests.get(gen)
        if not gen_requests:
            raise DerivError("InvalidPublicTick", "unexpected_subscription")
        req_id = message.get("req_id")
        if not isinstance(req_id, int):
            raise DerivError("InvalidPublicTick", "correlation")
        request = gen_requests.get(req_id)
        if request is None:
            raise DerivError("InvalidPublicTick", "unexpected_subscription")
        expected, subscription = request
        if (type(message.get("req_id")) is not int
                or message["req_id"] != expected["req_id"]
                or message.get("echo_req") != expected):
            raise DerivError("InvalidPublicTick", "correlation")
        sub = message.get("subscription")
        sid = sub.get("id") if isinstance(sub, dict) else None
        if not isinstance(sid, str) or not sid or (subscription is not None and sid != subscription):
            raise DerivError("InvalidPublicTick", "subscription")
        tick = message.get("tick")
        if not isinstance(tick, dict):
            raise DerivError("InvalidPublicTick", "symbol")
        # Validar symbol do tick: deve ser str, estar em PUBLIC_APPROVED_SYMBOLS e igual ao expected['ticks']
        tick_symbol = tick.get("symbol")
        if type(tick_symbol) is not str or tick_symbol not in PUBLIC_APPROVED_SYMBOLS:
            raise DerivError("InvalidPublicTick", "symbol")
        if expected.get("ticks") != tick_symbol:
            raise DerivError("InvalidPublicTick", "symbol")
        if type(tick.get("epoch")) is not int or tick["epoch"] <= 0:
            raise DerivError("InvalidPublicTick", "epoch")
        for name in ("quote", "pip_size"):
            number = tick.get(name)
            if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
                raise DerivError("InvalidPublicTick", name)
        if tick["quote"] <= 0:
            raise DerivError("InvalidPublicTick", "quote")
        gen_requests[req_id] = (expected, sid)

    async def _read_loop(self, ws=None, gen=None):
        # Validate before any tick reaches the inherited queues or SQLite.
        original = self._ws if ws is None else ws
        generation = self._conn_gen if gen is None else gen
        client = self
        class CheckedFrames:
            async def __aiter__(self):
                async for raw in original:
                    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 65536:
                        raise DerivError("InvalidPublicTick", "frame")
                    message = json.loads(raw)
                    client._validate_public_tick(message, generation)
                    yield raw
        try:
            await super()._read_loop(CheckedFrames(), generation)
        finally:
            self._public_requests.pop(generation, None)

    async def call(self, request):
        raise RuntimeError("raw RPC unavailable on public collector")

    async def subscribe_channel(self, request):
        raise RuntimeError("raw channels unavailable on public collector")

    async def authorize(self):
        raise RuntimeError("authorization unavailable on public collector")

    async def _public_call(self, request: dict[str, Any]) -> dict[str, Any]:
        """Internal call for public API methods (active_symbols, trading_times, ticks_history)."""
        self._require_clean()
        if self._ws is None:
            raise RuntimeError("public client not connected")
        self._req_id += 1
        req_id = self._req_id
        request = {**request, "req_id": req_id}
        future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = future
        gen, epoch = self._conn_gen, self._epoch
        self._pending_gen[req_id] = gen
        try:
            await self._ws.send(json.dumps(request))
            response = await asyncio.wait_for(future, timeout=30)
        finally:
            self._pending.pop(req_id, None)
            self._pending_gen.pop(req_id, None)
        if gen != self._conn_gen or epoch != self._epoch:
            raise DerivError("Disconnect", "conexao trocada durante call")
        if "error" in response:
            error = response["error"]
            raise DerivError(error["code"], error["message"])
        return response

    async def get_active_symbols(self) -> list[dict[str, Any]]:
        """Get active symbols from Deriv. Confirms frxEURUSD is present."""
        response = await self._public_call({
            "active_symbols": "brief",
            "product_type": "basic"
        })
        symbols = response.get("active_symbols", [])
        # Confirm frxEURUSD is present
        has_eurusd = any(s.get("symbol") == "frxEURUSD" for s in symbols)
        if not has_eurusd:
            raise DerivError("MissingSymbol", "frxEURUSD not found in active_symbols")
        return symbols

    async def get_trading_times(self) -> dict[str, Any]:
        """Get trading times from Deriv."""
        response = await self._public_call({"trading_times": 1})
        return response.get("trading_times", {"markets": []})

    async def get_ticks_history(self, symbol: str, granularity_s: int, count: int) -> list[Candle]:
        """Get historical candles with rate limiting (1 req/2s)."""
        if count <= 0:
            return []

        candles_by_epoch: dict[int, Candle] = {}
        remaining = count
        end: str | int = "latest"
        while remaining > 0:
            page_count = min(remaining, 5000)
            # Rate limiting 1 req/intervalo com reserva ATOMICA do slot:
            # ler-e-dormir sem reservar deixava chamadas concorrentes (e
            # paginas seguintes) partirem juntas no mesmo instante
            now = time.monotonic()
            slot = max(now, self._history_last_call + self._history_min_interval)
            self._history_last_call = slot
            if slot > now:
                await asyncio.sleep(slot - now)
            response = await self._public_call({
                "ticks_history": symbol,
                "adjust_start_time": 1,
                "count": page_count,
                "end": end,
                "granularity": granularity_s,
                "style": "candles",
            })
            page = response.get("candles", [])
            if not page:
                break
            for item in page:
                epoch = int(item["epoch"])
                candles_by_epoch[epoch] = Candle(
                    symbol=symbol,
                    granularity_s=granularity_s,
                    epoch=epoch,
                    open=float(item["open"]),
                    high=float(item["high"]),
                    low=float(item["low"]),
                    close=float(item["close"]),
                )
            remaining = count - len(candles_by_epoch)
            oldest_epoch = min(int(item["epoch"]) for item in page)
            end = oldest_epoch - 1
            if len(page) < page_count:
                break
        return [candles_by_epoch[epoch] for epoch in sorted(candles_by_epoch)]

    async def ping(self) -> dict[str, Any]:
        return await self._public_call({"ping": 1})

    async def subscribe_ticks(self, symbol: str):
        self._require_clean()
        # Rejeita não-str e símbolo fora de PUBLIC_APPROVED_SYMBOLS ANTES de qualquer log/send
        if type(symbol) is not str or symbol not in PUBLIC_APPROVED_SYMBOLS:
            raise ValueError("symbol not approved")
        queue = asyncio.Queue(maxsize=256)
        previous = self._tick_queues.get(symbol)
        if previous is not None:
            self._notify_eof(previous)
        self._tick_queues[symbol] = queue
        self._tick_gen[symbol] = self._conn_gen
        try:
            gen_requests = self._public_requests.setdefault(self._conn_gen, {})
            gen_requests[self._req_id + 1] = (
                {"ticks": symbol, "subscribe": 1, "req_id": self._req_id + 1}, None)
            await DerivClient.call(self, {"ticks": symbol, "subscribe": 1})
            while True:
                tick = await queue.get()
                if "error" in tick:
                    return
                yield Tick(
                    symbol=tick["symbol"], epoch=tick["epoch"], quote=tick["quote"],
                    pip_size=tick["pip_size"], received_ms=time.time_ns() // 1_000_000,
                )
        finally:
            if self._tick_queues.get(symbol) is queue:
                self._tick_queues.pop(symbol, None)
                self._tick_gen.pop(symbol, None)

