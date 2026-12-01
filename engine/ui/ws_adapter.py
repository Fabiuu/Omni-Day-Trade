"""Adapter do servidor WS para o Lifecycle (somente 127.0.0.1, read-only de estado). Expoe start/stop/stopped.
Sem rede externa, sem Deriv. stopped() so e True depois de stop() concluir com o servidor fechado."""
from __future__ import annotations

from engine.ui import protocol as p
from engine.ui.ws_server import Capabilities, serve


class WsServerAdapter:
    def __init__(self, db_path, caps: Capabilities, *, origins, port: int = p.DEFAULT_PORT,
                 push_interval_s: float = 1.0, motor_provider=None, stop_handler=None, live_provider=None):
        self._kw = dict(origins=origins, port=port, push_interval_s=push_interval_s, motor_provider=motor_provider, stop_handler=stop_handler, live_provider=live_provider)
        self._db, self._caps = str(db_path), caps
        self.server = None
        self._stopped = False

    async def start(self) -> None:
        self.server = await serve(self._db, self._caps, **self._kw)

    async def stop(self) -> None:
        """Seguro em init parcial (server None => nada a fechar)."""
        srv = self.server
        if srv is not None:
            srv.close()
            await srv.wait_closed()
            if srv.is_serving():
                return                      # nao confirma
        self._stopped = True

    def stopped(self) -> bool:
        return self._stopped

    @property
    def port(self):
        try:
            return self.server.sockets[0].getsockname()[1]
        except Exception:
            return None
