"""zz28d: no runner o agente usa BudgetedLlmClient(failover); o uso do
provedor tem de atravessar essa camada (bug do zz27/zz28b)."""
import asyncio
from engine.agents.base import DirectionalAgent
from engine.agents.llm import BudgetedLlmClient

VOTO = '{"direction":"CALL","confidence":0.7,"rationale":"x"}'
USO = dict(prompt_chars=3, completion_tokens=9, reasoning_chars=0)


class _Inner:
    last_uso = None

    async def complete(self, system, user, model, *, agent=None):
        self.last_uso = dict(USO)
        return VOTO


class _A:
    name = 'favor'


def test_uso_atravessa_o_budget():
    b = BudgetedLlmClient(_Inner(), 3)
    assert b.last_uso is None
    ag = DirectionalAgent(_A(), b, 'm', system_prompt='j',
                          source_keys=('fechamentos',))
    r = asyncio.run(ag.analyze_direction(
        'c', {'fechamentos': [1.1], 'symbol': 'E'}))
    assert r['status'] == 'available' and ag.last_uso_provedor == USO


def test_budget_sem_last_uso_no_interno_devolve_none():
    class _S:
        async def complete(self, s, u, m):
            return VOTO
    assert BudgetedLlmClient(_S(), 1).last_uso is None
