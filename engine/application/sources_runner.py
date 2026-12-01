"""Runner READ-ONLY do fluxo de fontes pos-corte (ticks publicos -> writer -> velas locais). Sem Executor,
sem BUY, sem ordens. A fabrica do stack e INJETADA: este modulo nao abre rede; quem injeta um transporte real
precisa de liberacao do main (fora deste modulo).
Contrato com o Lifecycle: start/stop/stopped/alive/request_stop/generation/last_beat_pair.
- generation: ID novo POR start, somente leitura (property sobre atributo privado; nao ha setter publico).
- Ciclo unico: start() so uma vez, mesmo se a fabrica falhar antes de existir a task.
- 'live' do readiness() aqui, com transporte fake, NAO e fonte externa pos-corte.
- batida = passada real do laco do supervisor (on_iteration), nao timer. O par (geracao, epoch_ms, mono_s) e
  capturado numa unica atribuicao de tupla (atomico).
- alive() = a task existe e nao terminou. Fim por stop, latch ou erro fica em end_reason (so classe/codigo)."""
from __future__ import annotations

import asyncio
import math
import secrets
import time

from engine.data.stream.supervisor import LATCH_ERROR_CODES, StreamLatched

_LATCH_REASONS = frozenset({"rss_limit", "reconnect_budget_exhausted", "writer_failed"})


def safe_latch_reason(reason) -> str:
    """Allowlist: so razoes/codigos esperados saem em end_reason. Qualquer outra coisa (inclusive texto livre do
    provedor ou 'token=...') vira 'latched_unknown'. Nunca copia o valor recebido."""
    if type(reason) is not str:
        return "latched_unknown"
    if reason in _LATCH_REASONS:
        return "latched:" + reason
    if reason.startswith("provider_latch:"):
        code = reason[len("provider_latch:"):]
        if code in LATCH_ERROR_CODES or (code.isascii() and code.isdigit() and len(code) == 3):
            return "latched:provider_latch:" + code
        return "latched:provider_latch_unknown"
    return "latched_unknown"


class SourcesReadOnlyRunner:
    def __init__(self, stack_factory, *, clock=time.time, mono=time.monotonic, stop_timeout_s: float = 10.0,
                 simulated: bool = True):
        if (isinstance(stop_timeout_s, bool) or not isinstance(stop_timeout_s, (int, float))
                or not math.isfinite(stop_timeout_s) or stop_timeout_s <= 0):
            raise ValueError("stop_timeout_s finito e positivo")
        self._factory, self._clock, self._mono, self._stop_to = stack_factory, clock, mono, stop_timeout_s
        self._generation: str | None = None
        self._used = False
        self._simulated = simulated is not False      # fail-closed: so False explicito sai de 'simulado'
        self.stack = None
        self._task: asyncio.Task | None = None
        self._pair: tuple | None = None
        self._stop = False
        self.end_reason: str | None = None

    @property
    def generation(self) -> str | None:
        return self._generation

    def _on_iteration(self, gen: str) -> None:
        if gen == self._generation:        # iteracao de execucao anterior nunca bate nesta geracao
            self._pair = (gen, int(self._clock() * 1000), float(self._mono()))

    async def start(self) -> None:
        if self._used:
            raise RuntimeError("runner_already_started")    # ciclo unico, mesmo se a fabrica falhar
        self._used = True
        gen = secrets.token_hex(8)
        self._generation, self._pair, self._stop, self.end_reason = gen, None, False, None
        self.stack = self._factory()
        self.stack.iteration_hook = lambda: self._on_iteration(gen)
        self._task = asyncio.ensure_future(self._run(gen))

    async def _run(self, gen: str) -> None:
        try:
            reason = await self.stack.run(lambda: self._stop)
            self.end_reason = "stopped" if reason == "stopped" else "ended_unknown"
        except asyncio.CancelledError:
            self.end_reason = "cancelled"
            raise
        except StreamLatched as exc:
            self.end_reason = safe_latch_reason(getattr(exc, "reason", None))
        except Exception as exc:
            self.end_reason = "task_error:" + type(exc).__name__      # so a classe

    def live_evidence(self) -> dict:
        """Identidade da evidencia de coleta. simulated=True (padrao): fixture/transporte injetado sem liberacao; NUNCA
        conta como fonte externa. Um runner real so declara simulated=False apos transporte liberado e binding
        DB/simbolo/epoch do corte verificados (fora deste modulo)."""
        return {"source": "Deriv", "simulated": self._simulated}

    def alive(self) -> bool:
        return self._task is not None and not self._task.done()

    def last_beat_pair(self):
        return self._pair

    def request_stop(self) -> None:
        self._stop = True

    def readiness(self) -> str:
        """Saude das FONTES (separada do motor): offline se nao ha stack/task."""
        try:
            return self.stack.readiness if self.alive() else "offline"
        except Exception:
            return "offline"

    async def stop(self) -> None:
        """Seguro em init parcial. Pede parada, espera ate stop_timeout_s, cancela e espera mais stop_timeout_s.
        Se o stack ignorar o cancel, levanta RuntimeError('runner_stop_unconfirmed'): NUNCA declara parado so
        porque pediu. stopped()/alive() seguem refletindo a task real."""
        self._stop = True
        t = self._task
        if t is None or t.done():
            return
        done, _ = await asyncio.wait({t}, timeout=self._stop_to)
        if not done:
            t.cancel()
            done, _ = await asyncio.wait({t}, timeout=self._stop_to)
        if not done:
            raise RuntimeError("runner_stop_unconfirmed")
        if not t.cancelled():
            t.exception()          # consome (a task ja trata e registra end_reason)

    def stopped(self) -> bool:
        return self._task is None or self._task.done()
