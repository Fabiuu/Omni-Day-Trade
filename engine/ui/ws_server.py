"""Servidor WebSocket local (somente 127.0.0.1). Sem Deriv, sem rede externa.

Defesas: Origin em allowlist (ausente = recusado), capability efemera por processo
(token de leitura e token de escrita separados, 1a mensagem 'auth'), SQL fora do
event loop, leitura em conexao mode=ro, escrita em transacao isolada.
"""
from __future__ import annotations
import asyncio
import hmac
import json
import logging
import secrets
import sqlite3
from engine.ui import protocol as p

log = logging.getLogger("omni.ui")
AUTH_TIMEOUT_S = 5.0


class _SafeLibFilter(logging.Filter):
    """Logs da biblioteca websockets: nunca traceback, mensagem, path nem headers.
    Abaixo de WARNING some; de WARNING para cima vira so a classe da excecao."""
    def filter(self, record):
        if record.levelno < logging.WARNING:
            return False
        cls = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else "evento"
        record.msg, record.args = f"ws lib: classe={cls}", ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


def _lib_logger():
    lg = logging.getLogger("omni.ws.lib")
    if not any(isinstance(f, _SafeLibFilter) for f in lg.filters):
        lg.addFilter(_SafeLibFilter())
    lg.propagate = True
    return lg


class Capabilities:
    def __init__(self):
        self.read = secrets.token_urlsafe(32)
        self.write = secrets.token_urlsafe(32)

    def role(self, token):
        if not isinstance(token, str):
            return None
        if hmac.compare_digest(token, self.write):
            return "write"
        if hmac.compare_digest(token, self.read):
            return "read"
        return None


def _ro(db_path):
    c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    return c


def _snapshot_sync(db_path, motor=None, live=frozenset()):
    c = _ro(db_path)
    try:
        return p.snapshot(c, motor=motor, live=live)
    finally:
        c.close()


async def serve(db_path: str, caps: Capabilities, *, origins: list[str], port: int = p.DEFAULT_PORT,
                host: str = p.HOST, push_interval_s: float = 1.0, motor_provider=None, stop_handler=None, live_provider=None):
    from websockets.asyncio.server import serve as ws_serve
    if host != p.HOST:
        raise ValueError("apenas 127.0.0.1")
    from urllib.parse import urlsplit
    import math
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("porta invalida")
    if (isinstance(push_interval_s, bool) or not isinstance(push_interval_s, (int, float))
            or not math.isfinite(push_interval_s) or not 0.05 <= push_interval_s <= 3600):
        raise ValueError("push_interval invalido (0.05..3600 s, finito)")
    for o in origins or []:
        try:
            u = urlsplit(o) if isinstance(o, str) and o else None
            uport = u.port if u is not None else None  # ValueError se porta nao numerica/fora de faixa
        except ValueError:
            u = None
        if (u is None or u.scheme not in ("http", "https") or not u.hostname or u.path or u.query
                or u.fragment or u.username or o != f"{u.scheme}://{u.netloc}"
                or o.endswith(":") or (uport is not None and uport == 0)):
            raise ValueError("Origin invalida: exige scheme://host[:porta] exato")
    if not origins:
        raise ValueError("allowlist de Origin obrigatoria")

    def motor():
        # lido NO event loop (nunca em thread): provider e do Lifecycle, so le estado em memoria
        if motor_provider is None:
            return None
        try:
            v = motor_provider()
        except Exception:
            return None
        return v if isinstance(v, tuple) and len(v) == 2 else None

    def live():
        if live_provider is None:
            return frozenset()
        try:
            v = live_provider()
            return frozenset(x for x in v if isinstance(x, str)) if isinstance(v, (set, frozenset, list, tuple)) else frozenset()
        except Exception:
            return frozenset()

    def stamp(ws_state, env):
        ws_state["seq"] += 1
        env["session_id"] = ws_state["session_id"]
        env["seq"] = ws_state["seq"]
        return env

    async def pusher(ws, st):
        try:
            await _pusher(ws, st)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("pusher falhou: classe=%s", type(e).__name__)  # nunca mensagem/valores/stack
            try:  # estado stale nao pode parecer vivo: avisa e fecha
                await ws.send(json.dumps(stamp(st, p.envelope("state.unavailable", {"topics": list(p.TOPICS), "motivo": "fonte_indisponivel"}))))
            finally:
                await ws.close(1011, "fonte_indisponivel")

    async def _pusher(ws, st):
        last = None
        while True:
            await asyncio.sleep(push_interval_s)
            snap = await asyncio.to_thread(_snapshot_sync, db_path, motor(), live())
            # a observacao do motor faz parte do estado: batida nova (observed_at novo) gera patch de account
            body = json.dumps([snap["data"], (snap["meta"].get("account") or {}).get("observed_at")], sort_keys=True)
            if body != last:
                last = body
                for topic, data in snap["data"].items():
                    env = p.envelope("state.patch", {topic: data})
                    env["meta"] = {topic: snap["meta"][topic]}
                    await ws.send(json.dumps(stamp(st, env), ensure_ascii=False))
            # heartbeat independente: idade honesta por topico mesmo sem mudanca
            # topics = ULTIMA CHECAGEM de estado por topico (sampled_at). observed = proveniencia exata por CAMPO
            # (epoch ms da observacao do runner; None se desconhecido). Nao renova observed_at: so repete o ultimo.
            hb = p.envelope("state.heartbeat", {"topics": {n: m["sampled_at"] for n, m in snap["meta"].items()},
                                                "absent": snap["absent"],
                                                "observed": {"account.motor_ligado":
                                                             (snap["meta"].get("account") or {}).get("observed_at")}})
            await ws.send(json.dumps(stamp(st, hb)))

    async def handler(ws):
        try:
            await _handler(ws)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            from websockets.exceptions import ConnectionClosed
            if not isinstance(e, ConnectionClosed):  # fechamento esperado: sem log
                log.warning("handler falhou: classe=%s", type(e).__name__)
            try:
                await ws.close(1011, "erro_interno")
            except Exception:
                pass

    async def _handler(ws):
        if ws.request is not None and ws.request.path != p.PATH:
            await ws.close(1008, "path")
            return
        try:
            raw = await asyncio.wait_for(ws.recv(), AUTH_TIMEOUT_S)
            msg = json.loads(raw)
            role = caps.role(msg["data"]["token"]) if msg.get("topic") == "auth" else None
        except Exception:
            role = None
        if role is None:
            await ws.close(1008, "auth")
            return
        st = {"session_id": secrets.token_urlsafe(9), "seq": 0}
        await ws.send(json.dumps(stamp(st, await asyncio.to_thread(_snapshot_sync, db_path, motor(), live())), ensure_ascii=False))
        task = asyncio.create_task(pusher(ws, st))
        task.add_done_callback(lambda t: (not t.cancelled() and t.exception() is not None
                                          and log.warning("pusher falhou: %s", type(t.exception()).__name__)))
        try:
            async for raw in ws:
                if role != "write":
                    out = p.envelope("command.result", {"cmd": p.peek_cmd(raw), "ok": False, "erro": "sem_permissao_de_escrita",
                                                        "estado": None, "recebido": False})
                else:
                    out = await asyncio.to_thread(p.handle_message, db_path, raw)
                    d = out.get("data") if isinstance(out, dict) else None
                    if (stop_handler is not None and isinstance(d, dict) and d.get("cmd") == "parar_tudo"
                            and d.get("estado") == "pendente_nao_integrado"):
                        try:          # intencao ja gravada no DB; sinaliza o Lifecycle. NAO confirma parada.
                            stop_handler()
                        except Exception as e:
                            log.warning("stop_handler falhou: classe=%s", type(e).__name__)
                await ws.send(json.dumps(stamp(st, out), ensure_ascii=False))
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return await ws_serve(handler, host, port, max_size=p.MAX_MSG_BYTES, origins=list(origins),
                          logger=_lib_logger())
