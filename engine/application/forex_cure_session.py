"""Sessao isolada e limitada para consultas de cura Forex."""
import asyncio


class CureSessaoIndisponivel(Exception):
    pass


class CureOrcamentoEsgotado(Exception):
    pass


class CureLeituraIndisponivel(Exception):
    sem_leitura = True

    def __init__(self, erro_tipo):
        self.erro_tipo = erro_tipo
        super().__init__(erro_tipo)


class CureSessionManager:
    def __init__(self, factory, *, monotonic, min_gap_s=60.0,
                 backoff_s=(60.0, 120.0, 300.0), connect_timeout_s=20.0,
                 poc_por_min=10, uso_compra_60s=None, teto_balde=80, log=None):
        self._factory = factory
        self._monotonic = monotonic
        self._min_gap_s = min_gap_s
        self._backoff_s = tuple(backoff_s)
        self._connect_timeout_s = connect_timeout_s
        self._poc_por_min = poc_por_min
        self._uso_compra_60s = uso_compra_60s or (lambda: 0)
        self._teto_balde = teto_balde
        self._log = log
        self.connects = 0
        self._connect_task = None
        self._session = None
        self._candidate = None
        self._closed = False
        self._proxima_permitida = 0.0
        self._backoff_level = 0
        self._poc_times = []
        self._close_tasks = set()

    async def _close_once(self, session):
        if session is None:
            return
        try:
            await asyncio.wait_for(session.close(), 5.0)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def _connect(self, session):
        try:
            await asyncio.wait_for(session.connect_and_verify(), self._connect_timeout_s)
            if self._closed:
                await self._close_once(session)
                return
            self._session = session
            self._candidate = None
            self._backoff_level = 0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            now = self._monotonic()
            delay = self._backoff_s[min(self._backoff_level, len(self._backoff_s)-1)]
            self._backoff_level += 1
            self._proxima_permitida = now + delay
            self._candidate = None
            await self._close_once(session)
            if self._log:
                try:
                    self._log(erro_tipo=type(exc).__name__, codigo='CURE_CONNECT', requisito='CURE_SESSION')
                except Exception:
                    pass

    async def _proposal_open_contract_message(self, cid):
        if self._closed:
            raise CureSessaoIndisponivel()
        session = self._session
        if session is not None:
            if session.socket_aberto():
                now = self._monotonic()
                self._poc_times = [t for t in self._poc_times if t > now - 60]
                try:
                    buyer_use = self._uso_compra_60s()
                except Exception:
                    raise CureOrcamentoEsgotado()
                if len(self._poc_times) >= self._poc_por_min or len(self._poc_times) + buyer_use >= self._teto_balde:
                    raise CureOrcamentoEsgotado()
                self._poc_times.append(now)
                return await session._proposal_open_contract_message(cid)
            self._session = None
            await self._close_once(session)
        if self._connect_task is not None and self._connect_task.done() and self._session is not None:
            self._connect_task = None
            return await self._proposal_open_contract_message(cid)
        if self._connect_task is not None and not self._connect_task.done():
            raise CureSessaoIndisponivel()
        now = self._monotonic()
        if now >= self._proxima_permitida:
            self.connects += 1
            candidate = self._factory()
            self._candidate = candidate
            self._proxima_permitida = now + self._min_gap_s
            self._connect_task = asyncio.ensure_future(self._connect(candidate))
        raise CureSessaoIndisponivel()

    async def aclose(self):
        if self._closed:
            return
        self._closed = True
        task = self._connect_task
        candidate = self._candidate
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        sessions = []
        if candidate is not None:
            sessions.append(candidate)
        if self._session is not None and self._session not in sessions:
            sessions.append(self._session)
        self._candidate = None
        self._session = None
        for session in sessions:
            await self._close_once(session)
