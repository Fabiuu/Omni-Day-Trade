"""Testes offline da frente D, patch 2: agentes com ausência honesta de modelo.

Favor/Contra/Síntese atrás do ModelAdapter: provedor fora ou lento vira
voto "modelo indisponível", nunca exceção nem voto inventado. Sem rede.
"""
import asyncio

import pytest

from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.llm import FakeLlmClient
from engine.agents.model_adapter import ModelAdapter
from engine.agents.synthesis import SynthesisAgent
from engine.models import Candidate, Direction, SignalSet


class _FailClient:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls += 1
        raise RuntimeError("503 com api_key=SEGREDO e url=https://x.exemplo")


class _SlowClient:
    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.calls = 0

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls += 1
        await asyncio.sleep(self.delay)
        return "{}"


def _candidate() -> Candidate:
    return Candidate(SignalSet("R_100", 1), Direction.CALL, 0.9, 120)


def _context() -> dict:
    return {"symbol": "R_100", "direction": "CALL", "payout": 0.9,
            "duration_s": 120, "regime": "trend", "indicators": {}}


@pytest.mark.asyncio
@pytest.mark.parametrize("agent_cls", [FavorAgent, ContraAgent, SynthesisAgent])
async def test_provedor_fora_gera_voto_indisponivel_honesto(agent_cls):
    inner = _FailClient()
    adapter = ModelAdapter(inner, "fake", deadline_s=5)
    vote = await agent_cls(adapter, "m1").analyze(_candidate(), _context())
    assert vote.approve is False
    assert vote.confidence == 0.0
    assert "modelo indisponível" in vote.rationale
    assert "ModelUnavailable" in vote.rationale
    assert "SEGREDO" not in vote.rationale and "https://x.exemplo" not in vote.rationale
    assert inner.calls == 1  # sem retry


@pytest.mark.asyncio
async def test_prazo_estourado_gera_voto_indisponivel_sem_retry():
    inner = _SlowClient(delay=5.0)
    adapter = ModelAdapter(inner, "fake", deadline_s=1.0)
    vote = await FavorAgent(adapter, "m1").analyze(_candidate(), _context())
    assert vote.approve is False and vote.confidence == 0.0
    assert "modelo indisponível" in vote.rationale
    assert "ModelTimeout" in vote.rationale
    assert inner.calls == 1


@pytest.mark.asyncio
async def test_caminho_feliz_inalterado_com_modelo_ok():
    adapter = ModelAdapter(FakeLlmClient(), "fake", deadline_s=5)
    vote = await FavorAgent(adapter, "m1").analyze(_candidate(), _context())
    assert vote.approve is True and vote.confidence == 0.7
    assert vote.rationale == "dados favoráveis"
