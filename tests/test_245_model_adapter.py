"""Testes offline do adaptador único de modelos reais (frente D).

Sem rede: clientes internos falsos. T245 (número atribuído na integração).
"""
import asyncio

import pytest

from engine.agents.llm import BudgetExceeded, FakeLlmClient, QuotaExceeded
from engine.agents.model_adapter import (
    MAX_DEADLINE_S,
    ModelAdapter,
    ModelTimeout,
    ModelUnavailable,
)


class SlowClient:
    """Cliente falso que demora `delay` segundos por chamada."""

    def __init__(self, delay: float, response: str = '{"ok": true}') -> None:
        self.delay = delay
        self.response = response
        self.calls = 0

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls += 1
        await asyncio.sleep(self.delay)
        return self.response


class LeakyFailClient:
    """Falha vazando segredo/URL na mensagem — o adaptador deve conter isso."""

    def __init__(self, secret: str) -> None:
        self.secret = secret
        self.calls = 0

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls += 1
        raise RuntimeError(
            f"401 Unauthorized api_key={self.secret} url=https://provedor.exemplo/v1"
        )


class RaisingClient:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls += 1
        raise self.exc


@pytest.mark.asyncio
async def test_ok_passthrough_registra_metadados_sem_conteudo():
    adapter = ModelAdapter(FakeLlmClient(), "fake", deadline_s=5)
    out = await adapter.complete("system secreto S", "user secreto U", "m1")
    assert out == FakeLlmClient().response
    stats = adapter.stats()
    assert stats["outcomes"] == {"ok": 1}
    assert stats["recent"][0]["provider"] == "fake"
    assert stats["recent"][0]["model"] == "m1"
    # Nenhum campo do registro pode conter conteúdo de prompt.
    for value in stats["recent"][0].values():
        assert "secreto" not in str(value)


@pytest.mark.asyncio
async def test_deadline_estoura_sem_retry():
    client = SlowClient(delay=5.0)
    adapter = ModelAdapter(client, "fake", deadline_s=1.0)
    with pytest.raises(ModelTimeout) as excinfo:
        await adapter.complete("s", "u", "m1")
    assert client.calls == 1  # sem retry
    assert "sem retry" in str(excinfo.value)
    assert excinfo.value.provider == "fake" and excinfo.value.model == "m1"
    assert adapter.stats()["outcomes"]["timeout"] == 1


@pytest.mark.asyncio
async def test_erro_do_provedor_nao_vaza_segredo_nem_url_e_nao_retenta():
    client = LeakyFailClient(secret="CHAVE-SUPER-SECRETA-123")
    adapter = ModelAdapter(client, "nvidia", deadline_s=5)
    with pytest.raises(ModelUnavailable) as excinfo:
        await adapter.complete("s", "u", "m1")
    text = str(excinfo.value)
    assert "CHAVE-SUPER-SECRETA-123" not in text
    assert "https://provedor.exemplo" not in text
    assert "RuntimeError" in text  # tipo do erro interno, só isso
    assert client.calls == 1  # sem retry


@pytest.mark.asyncio
async def test_quota_e_orcamento_passam_intactos():
    quota = RaisingClient(QuotaExceeded("limite diário de chamadas à IA atingido"))
    adapter = ModelAdapter(quota, "fake", deadline_s=5)
    with pytest.raises(QuotaExceeded):
        await adapter.complete("s", "u", "m1")

    budget = RaisingClient(BudgetExceeded("orçamento esgotado"))
    adapter = ModelAdapter(budget, "fake", deadline_s=5)
    with pytest.raises(BudgetExceeded):
        await adapter.complete("s", "u", "m1")
    assert quota.calls == 1 and budget.calls == 1


@pytest.mark.asyncio
async def test_chamadas_identicas_em_voo_dividem_uma_tentativa():
    client = SlowClient(delay=0.2, response="R")
    adapter = ModelAdapter(client, "fake", deadline_s=5)
    r1, r2 = await asyncio.gather(
        adapter.complete("s", "u", "m1"), adapter.complete("s", "u", "m1")
    )
    assert (r1, r2) == ("R", "R")
    assert client.calls == 1
    assert adapter.stats()["outcomes"]["dedup"] == 1


@pytest.mark.asyncio
async def test_chamadas_diferentes_nao_deduplicam():
    client = SlowClient(delay=0.05, response="R")
    adapter = ModelAdapter(client, "fake", deadline_s=5)
    await asyncio.gather(
        adapter.complete("s", "u1", "m1"), adapter.complete("s", "u2", "m1")
    )
    assert client.calls == 2


@pytest.mark.asyncio
async def test_validacao_do_deadline():
    for bad in (0, -1, MAX_DEADLINE_S + 1, "30", None, True):
        with pytest.raises(ValueError):
            ModelAdapter(FakeLlmClient(), "fake", deadline_s=bad)
    ModelAdapter(FakeLlmClient(), "fake", deadline_s=MAX_DEADLINE_S)  # teto ok


@pytest.mark.asyncio
async def test_from_env_le_config_sem_imprimir_segredo(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "Groq")
    monkeypatch.setenv("AI_API_KEY", "nao-imprimir")
    monkeypatch.setenv("AI_CALL_DEADLINE_S", "10")
    adapter = ModelAdapter.from_env(FakeLlmClient())
    assert adapter.provider == "groq"
    assert adapter.deadline_s == 10.0
