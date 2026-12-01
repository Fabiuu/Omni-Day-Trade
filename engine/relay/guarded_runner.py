"""Trabalho async com latch síncrono e cancelamento limitado; sem processos filhos."""
from __future__ import annotations
import asyncio
import math
import time
from dataclasses import dataclass
from engine.relay.resource_guard import ResourceGuard

@dataclass(frozen=True)
class GuardedRunnerConfig:
    poll_interval_s: float = 1.
    shutdown_timeout_s: float = 5.

class GuardedRunnerError(RuntimeError):
    pass

class GuardedRunner:
    """on_block é síncrono e deve impedir novas ordens sem rede nem espera.

    Trabalho precisa cooperar com cancelamento. Python não pode terminar uma
    coroutine que ignora cancelamento; timeout é erro explícito, não sucesso.
    """
    def __init__(self,work,on_block,*,config=None,backend=None,clock=time.monotonic,
                 sleep=asyncio.sleep):
        self.work=work;self.on_block=on_block;self.config=config or GuardedRunnerConfig()
        if (not math.isfinite(self.config.poll_interval_s) or self.config.poll_interval_s<1
            or not math.isfinite(self.config.shutdown_timeout_s) or self.config.shutdown_timeout_s<=0):
            raise ValueError('Intervalos inválidos')
        self.sleep=sleep;self.tripped=False;self.trip_reason=None;self.started=False
        self.closed=False;self.block_error=None;self.work_task=None;self.poll_task=None
        self.guard=ResourceGuard(self._trip,backend=backend,clock=clock)
    def _trip(self,reason):
        if self.tripped:return
        self.tripped=True;self.trip_reason=reason
        # Latch e bloqueio ocorrem no mesmo giro, antes de qualquer await.
        try:self.on_block(reason)
        except Exception as exc:self.block_error=exc
    async def _poll(self):
        try:
            while not self.tripped:
                await self.sleep(self.config.poll_interval_s)
                if not self.guard.check_once():break
        except asyncio.CancelledError:
            raise
        except Exception:
            self._trip("falha_do_monitor")
            raise
    async def start(self):
        if self.closed or self.tripped:return False
        if self.started:return True
        if not self.guard.start():return False
        self.started=True
        self.work_task=asyncio.create_task(self.work())
        self.poll_task=asyncio.create_task(self._poll())
        return True
    async def stop(self):
        self.closed=True;self.started=False;self.guard.stop()
        tasks=[t for t in (self.work_task,self.poll_task) if t is not None]
        for task in tasks:
            if not task.done():task.cancel()
        if tasks:
            _,pending=await asyncio.wait(tasks,timeout=self.config.shutdown_timeout_s)
            for task in tasks:
                if task.done() and not task.cancelled():task.exception()
            if pending:
                self._trip('cancelamento_nao_cooperativo')
                raise GuardedRunnerError('Trabalho não encerrou no prazo; processo deve ser fechado')
    async def wait(self):
        if self.work_task is None:raise GuardedRunnerError('Runner não iniciado')
        try:
            done,_=await asyncio.wait([self.work_task,self.poll_task],return_when=asyncio.FIRST_COMPLETED)
            if self.block_error is not None:raise self.block_error
            if self.tripped:raise GuardedRunnerError(self.trip_reason)
            for task in done:task.result()
        finally:
            await self.stop()
