"""Testes da frente D, patch 5 (D5): vazamento de ai_calls entre decisões.

Usa o Orchestrator REAL (mesmo padrão de test_10/test_107). A decisão A
morre com exceção inesperada DEPOIS da fase sombra (chamada de IA já
feita) e ANTES do drain do estágio "debate". Sem correção, o registro
dessa chamada aparece no ai_calls da decisão seguinte (atribuição errada).
Com a correção, vira entrada própria 'ai_calls_interrompidos' no journal.
"""
import json

import pytest

from engine.agents.llm import FakeLlmClient
from engine.agents.model_adapter import ModelAdapter
from engine.models import Mode, Vote
from engine.orchestrator import Orchestrator
from test_10_orquestrador import CANDLE_NOW, setup_db


class _ShadowAi:
    """Agente sombra que faz uma chamada de IA real pelo adaptador."""

    name = "shadow_ai"
    shadow = True

    def __init__(self, adapter: ModelAdapter) -> None:
        self.adapter = adapter

    async def analyze(self, candidate, context):
        await self.adapter.complete("s", "u", "m1")
        return Vote(self.name, True, 0.5, "sombra ok")


class _Crash:
    """Agente ativo que morre com erro inesperado (não QuotaExceeded)."""

    name = "crash"

    async def analyze(self, candidate, context):
        raise RuntimeError("falha inesperada no debate")


class _Quiet:
    name = "quiet"

    async def analyze(self, candidate, context):
        return Vote(self.name, True, 0.9, "ciclo limpo")


@pytest.mark.asyncio
async def test_chamadas_de_decisao_interrompida_nao_vazam_para_a_proxima(tmp_path):
    conn = setup_db(tmp_path / "leak.sqlite")
    adapter = ModelAdapter(FakeLlmClient(), "fake", deadline_s=5)

    first = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                         agents=[_ShadowAi(adapter), _Crash()],
                         payout_provider=lambda s: 0.9, clock=CANDLE_NOW,
                         model_adapter=adapter)
    with pytest.raises(RuntimeError):
        await first.run_cycle()

    second = Orchestrator(Mode.OBSERVE, conn=conn, symbols=["R_100"],
                          agents=[_Quiet()],
                          payout_provider=lambda s: 0.9, clock=CANDLE_NOW,
                          model_adapter=adapter)
    await second.run_cycle()

    debates = conn.execute(
        "SELECT payload FROM journal WHERE kind='dl_stage' "
        "AND json_extract(payload,'$.stage')='debate'").fetchall()
    assert len(debates) == 1  # a decisão A morreu antes do estágio debate
    ai = json.loads(debates[0][0])["details"].get("ai_calls", {})
    assert ai.get("total", 0) == 0, f"vazou da decisão interrompida: {ai}"

    orphans = conn.execute(
        "SELECT payload FROM journal WHERE kind='ai_calls_interrompidos'").fetchall()
    assert len(orphans) == 1
    assert json.loads(orphans[0][0])["ai_calls"]["total"] == 1
