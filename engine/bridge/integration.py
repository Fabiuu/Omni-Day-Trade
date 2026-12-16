"""Fiação da ponte ao motor (frente F, patch 2). Módulo PURO, sem rede e sem
processo. Faz três coisas:
1. GuardedExecutor: nenhuma ORDEM NOVA passa com PARAR TUDO ativo ou controle
   obsoleto (fail-closed). Contratos já abertos NÃO são cancelados: wait_result
   e recover_open_orders passam direto.
2. stop_ack: ACK local para o CommandGate, verdadeiro só se o latch travou a
   porta de entrada de ordens deste motor.
3. queue_batch: lote PC->nuvem entra na LocalQueue existente como envelope
   pc_cloud_bridge (HMAC próprio), offline-first e idempotente.
Não altera Executor nem demo_guard: REAL continua barrado por demo_guard."""
from __future__ import annotations

from engine.bridge import contract
from engine.bridge.pc_cloud_bridge import LocalQueue, make_envelope

REASON_STOPPED = "parada ativa"
REASON_STALE = "controle obsoleto"


class EntriesBlocked(RuntimeError):
    """Ordem nova bloqueada. Mensagem sempre fixa, sem payload."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class GuardedExecutor:
    def __init__(self, executor, latch: contract.StopLatch, link_provider,
                 log=None) -> None:
        """link_provider() -> dict de contract.link_state; qualquer erro ou
        resposta sem allow_new_entries=True bloqueia."""
        self._ex = executor
        self.latch = latch
        self._link = link_provider
        self._log = log or getattr(executor, "_log", None)

    def _block(self, reason: str) -> None:
        if self._log is not None:
            try:
                self._log("entry_blocked", {"reason": reason})
            except Exception:
                pass  # registrar não pode liberar a ordem
        raise EntriesBlocked(reason)

    def _check(self) -> None:
        if self.latch.stopped:
            self._block(REASON_STOPPED)
        try:
            link = self._link()
            ok = isinstance(link, dict) and link.get("allow_new_entries") is True
        except Exception:
            ok = False
        if not ok:
            self._block(REASON_STALE)

    async def execute(self, decision):
        self._check()
        if getattr(self._ex, "supports_pre_buy_guard", False):
            # STOP que vence durante o await da proposta ainda barra o buy:
            # o executor recheca sincrono imediatamente antes de enviar.
            return await self._ex.execute(decision, pre_buy_guard=self._check)
        return await self._ex.execute(decision)

    async def wait_result(self, order):
        return await self._ex.wait_result(order)

    async def recover_open_orders(self):
        return await self._ex.recover_open_orders()


def stop_ack(latch: contract.StopLatch):
    """Callback para CommandGate(stop_callback=...). True só se o latch já
    está travado: o GuardedExecutor consulta o mesmo latch antes de toda
    ordem nova. Não cancela contratos abertos."""
    def _ack() -> bool:
        return latch.stopped is True
    return _ack


def queue_batch(batch: dict, key: bytes, queue: LocalQueue, *, now: int,
                ttl_s: int = 3600) -> dict:
    """Enfileira lote assinado (contract.build_batch) para a nuvem. Reusa os
    comandos já permitidos: push_evidence se há eventos, senão health_ping."""
    if contract.find_forbidden(batch):
        raise ValueError("lote com conteúdo proibido")
    command = "push_evidence" if batch.get("events") else "health_ping"
    env = make_envelope(command, {"batch": batch}, key, now=now, ttl_s=ttl_s)
    size = queue.enqueue(env)
    return {"queued": True, "id": env["id"], "queue_size": size}
