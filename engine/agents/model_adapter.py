"""Adaptador único de modelos reais para os agentes (frente D).

Envolve um LlmClient (ex.: HttpLlmClient) com quatro garantias duras:

- **Deadline por chamada**: cada complete() tem prazo finito configurável
  (padrão 25 s, teto 60 s). Estourou, o chamador recebe ModelTimeout.
- **Sem retry**: uma chamada = uma tentativa no provedor. Timeout ou erro
  nunca dispara nova tentativa automática.
- **Sem segredos em erros/logs**: exceções levam só provedor, modelo e o
  tipo do erro interno — nunca chave, URL, cabeçalho ou conteúdo de prompt.
- **Trabalho duplicado não duplica**: chamadas idênticas em voo
  (mesmo modelo+system+user) compartilham uma única tarefa.

QuotaExceeded e BudgetExceeded do cliente interno passam intactos: já são
sanitizados e o orquestrador já degrada para análise numérica com eles.

O adaptador é agnóstico de provedor: não conhece nomes nem URLs; quem
resolve provedor/endpoint é o cliente interno (HttpLlmClient e suas
variáveis AI_*). Assim, trocar Nemotron/Groq/outro não mexe aqui.

Este módulo é offline por construção: não faz rede; rede fica no cliente
interno injetado. Metadados de chamada (stats) guardam provedor, modelo,
resultado e latência — nunca prompts nem segredos.
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from collections import deque
from dataclasses import dataclass

from engine.agents.llm import BudgetExceeded, LlmClient, QuotaExceeded

MAX_DEADLINE_S = 60.0


class ModelCallError(RuntimeError):
    """Falha sanitizada de chamada a modelo real (sem segredo nem prompt)."""

    def __init__(self, message: str, *, provider: str, model: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model


class ModelTimeout(ModelCallError):
    """A chamada excedeu o prazo configurado; nenhuma nova tentativa foi feita."""


class ModelUnavailable(ModelCallError):
    """O provedor falhou; o agente deve registrar indisponível, sem inventar voto."""


@dataclass(frozen=True)
class CallRecord:
    """Metadados de uma chamada para proveniência. Nunca contém prompt nem segredo."""

    provider: str
    model: str
    outcome: str  # "ok" | "timeout" | "unavailable" | "dedup"
    latency_s: float


class ModelAdapter:
    """Adaptador único compartilhável por todos os agentes do time."""

    def __init__(
        self,
        inner: LlmClient,
        provider: str = "",
        *,
        deadline_s: float = 25.0,
        max_records: int = 200,
        _clock=time.monotonic,
    ) -> None:
        if not isinstance(deadline_s, (int, float)) or isinstance(deadline_s, bool):
            raise ValueError("deadline_s deve ser número entre 1 e 60")
        if not 1.0 <= float(deadline_s) <= MAX_DEADLINE_S:
            raise ValueError("deadline_s deve estar entre 1 e 60 segundos")
        self.inner = inner
        self.provider = provider
        self.deadline_s = float(deadline_s)
        self._clock = _clock
        self._inflight: dict[str, asyncio.Task] = {}
        self._records: deque[CallRecord] = deque(maxlen=max(1, int(max_records)))
        self._totals: dict[str, int] = {}

    @staticmethod
    def _key(system: str, user: str, model: str) -> str:
        return hashlib.sha256(f"{model}\0{system}\0{user}".encode("utf-8")).hexdigest()

    def _record(self, model: str, outcome: str, started: float) -> None:
        self._records.append(
            CallRecord(self.provider, model, outcome, round(self._clock() - started, 6))
        )
        self._totals[outcome] = self._totals.get(outcome, 0) + 1

    async def _call_once(self, system: str, user: str, model: str, started: float) -> str:
        """Uma única tentativa no cliente interno; registra o desfecho."""
        try:
            result = await self.inner.complete(system, user, model)
        except (QuotaExceeded, BudgetExceeded):
            self._record(model, "quota", started)
            raise
        except Exception as exc:
            self._record(model, "unavailable", started)
            raise ModelUnavailable(
                f"provedor de IA indisponível (provider={self.provider or '?'}, "
                f"model={model}, erro_interno={type(exc).__name__})",
                provider=self.provider,
                model=model,
            ) from None
        self._record(model, "ok", started)
        return result

    async def complete(self, system: str, user: str, model: str) -> str:
        started = self._clock()
        key = self._key(system, user, model)
        task = self._inflight.get(key)
        if task is not None:
            self._record(model, "dedup", started)
        else:
            task = asyncio.create_task(self._call_once(system, user, model, started))
            self._inflight[key] = task
            task.add_done_callback(self._make_cleanup(key))
        try:
            # shield: o timeout do chamador não cancela a tentativa compartilhada
            # (ela é única e pode atender outro agente); nunca há retry.
            return await asyncio.wait_for(asyncio.shield(task), timeout=self.deadline_s)
        except asyncio.TimeoutError:
            self._record(model, "timeout", started)
            raise ModelTimeout(
                f"chamada ao modelo excedeu o prazo de {self.deadline_s:.0f}s "
                f"(provider={self.provider or '?'}, model={model}); sem retry",
                provider=self.provider,
                model=model,
            ) from None

    def _make_cleanup(self, key: str):
        def _cleanup(task: asyncio.Task) -> None:
            self._inflight.pop(key, None)
            if not task.cancelled():
                task.exception()  # consome exceção de tarefa sem awaiter

        return _cleanup

    def drain_summary(self) -> dict:
        """Despeja e limpa os registros desde o último drain, como dict simples.

        Para o journal de decisão: provider/model/outcome/latência por
        chamada de IA. Nunca prompts nem segredos. stats() continua
        cumulativo mesmo após o drain.
        """
        records = list(self._records)
        self._records.clear()
        counts: dict[str, int] = {}
        for rec in records:
            counts[rec.outcome] = counts.get(rec.outcome, 0) + 1
        return {
            "provider": self.provider,
            "total": len(records),
            "by_outcome": counts,
            "calls": [r.__dict__ for r in records],
        }

    def stats(self) -> dict:
        """Resumo cumulativo de metadados: contadores + últimos registros."""
        return {
            "provider": self.provider,
            "deadline_s": self.deadline_s,
            "outcomes": dict(self._totals),
            "recent": [r.__dict__ for r in list(self._records)[-20:]],
        }

    @classmethod
    def from_env(cls, inner: LlmClient | None = None, **kwargs) -> "ModelAdapter":
        """Monta o adaptador a partir das variáveis AI_* (sem imprimir valores).

        Com inner=None, constrói o HttpLlmClient padrão do projeto, que já
        aplica limite diário e RPM. Provedor/endpoint continuam configuráveis
        por ambiente — o adaptador não prende o projeto a um fornecedor.
        """
        import os

        if inner is None:
            from engine.agents.llm import HttpLlmClient

            inner = HttpLlmClient()
        provider = os.getenv("AI_PROVIDER", "").strip().lower()
        deadline_env = os.getenv("AI_CALL_DEADLINE_S")
        if deadline_env and "deadline_s" not in kwargs:
            kwargs["deadline_s"] = float(deadline_env)
        return cls(inner, provider, **kwargs)
