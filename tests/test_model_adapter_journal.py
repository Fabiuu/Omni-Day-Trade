"""Testes offline da frente D, patch 3: proveniência de IA no journal.

drain_summary() entrega os metadados das chamadas de IA de uma decisão
(provider/model/outcome/latência, sem prompts nem segredos) e limpa o
buffer por decisão; stats() continua cumulativo. Sem rede.
"""
import asyncio

import pytest

from engine.agents.llm import FakeLlmClient
from engine.agents.model_adapter import ModelAdapter


class _FailClient:
    async def complete(self, system: str, user: str, model: str) -> str:
        raise RuntimeError("500 com api_key=SEGREDO-JOURNAL")


@pytest.mark.asyncio
async def test_drain_summary_entrega_metadados_e_limpa():
    adapter = ModelAdapter(FakeLlmClient(), "fake", deadline_s=5)
    await adapter.complete("prompt sistema", "prompt usuario", "m1")
    await adapter.complete("prompt sistema", "outro usuario", "m1")

    summary = adapter.drain_summary()
    assert summary["provider"] == "fake"
    assert summary["total"] == 2
    assert summary["by_outcome"] == {"ok": 2}
    assert len(summary["calls"]) == 2
    for call in summary["calls"]:
        assert set(call) == {"provider", "model", "outcome", "latency_s"}
        assert call["model"] == "m1"
        # Nunca conteúdo de prompt no payload do journal.
        assert "prompt" not in str(call)

    # Segundo drain não repete registros: buffer por decisão.
    empty = adapter.drain_summary()
    assert empty["total"] == 0 and empty["calls"] == []


@pytest.mark.asyncio
async def test_drain_registra_falhas_sanitizadas():
    adapter = ModelAdapter(_FailClient(), "fake", deadline_s=5)
    with pytest.raises(Exception):
        await adapter.complete("s", "u", "m1")
    summary = adapter.drain_summary()
    assert summary["by_outcome"] == {"unavailable": 1}
    assert "SEGREDO-JOURNAL" not in str(summary)


@pytest.mark.asyncio
async def test_stats_continua_cumulativo_apos_drain():
    adapter = ModelAdapter(FakeLlmClient(), "fake", deadline_s=5)
    await adapter.complete("s", "u", "m1")
    adapter.drain_summary()
    await adapter.complete("s", "u2", "m1")
    stats = adapter.stats()
    assert stats["outcomes"] == {"ok": 2}  # cumulativo, não por decisão
    assert len(stats["recent"]) == 1  # recent é desde o último drain


@pytest.mark.asyncio
async def test_dedup_aparece_no_resumo_da_decisao():
    class _Slow:
        def __init__(self) -> None:
            self.calls = 0

        async def complete(self, system: str, user: str, model: str) -> str:
            self.calls += 1
            await asyncio.sleep(0.1)
            return "R"

    inner = _Slow()
    adapter = ModelAdapter(inner, "fake", deadline_s=5)
    await asyncio.gather(adapter.complete("s", "u", "m1"), adapter.complete("s", "u", "m1"))
    summary = adapter.drain_summary()
    assert inner.calls == 1
    assert summary["by_outcome"] == {"ok": 1, "dedup": 1}
