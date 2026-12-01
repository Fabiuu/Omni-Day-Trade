"""v22u (assistente item 1): timeout POR AGENTE na coleta — estouro
vira abstencao registrada ('collect_timeout'), conta presenca no
quorum, nunca trava a decisao. Default None = legado byte-identico.
"""
import asyncio

import pytest

from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.orchestrator import Orchestrator


def _scope():
    return dict(broker='deriv', asset_class='forex', product='options',
                contract_family='rise_fall', environment='demo',
                symbol='frxEURUSD', duration_s=900, decision_id='d1',
                signal_id='s1', horizon_id='h0',
                evidence_asof_ms=1795400000000, weight_version='fixed1',
                config_version='c1', memory_version='off')


def _orch(client=None):
    team = build_team(client or FakeLlmClient(
        '{"direction":"CALL","confidence":0.7,"rationale":"fixture"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True)
    return Orchestrator(agents=team), team


def test_timeout_por_agente_vira_abstencao():
    orch, team = _orch()

    # analyst_technical nunca responde (metodo trocado no MESMO objeto —
    # a coleta filtra por tipo DirectionalAgent/NumericDirectionalAgent)
    async def _lento(candidate, ctx):
        await asyncio.sleep(30)
    tec = [a for a in orch.agents if a.name == 'analyst_technical'][0]
    tec.analyze_direction = _lento
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, agent_timeout_s=0.2)

    col = asyncio.get_event_loop_policy().new_event_loop().run_until_complete(go())
    rec = col['records']['analyst_technical']
    assert rec['status'] == 'unavailable'
    assert rec['reason_code'] == 'collect_timeout'
    assert rec['action'] is None and rec['confidence'] is None
    # os demais agentes responderam normalmente (nao travou a coleta)
    assert 'synthesis' in col['records']
    # abstencao registrada entra no envelope (contrato aceita o codigo)
    env = col['envelope']
    tc = [a for a in env.agents if a.id == 'analyst_technical'][0]
    assert tc.status == 'unavailable'


def test_sem_timeout_legado_intacto():
    orch, team = _orch()
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts)

    col = asyncio.get_event_loop_policy().new_event_loop().run_until_complete(go())
    # sem o kwarg nenhum agente vira collect_timeout
    assert all(r['reason_code'] != 'collect_timeout'
               for r in col['records'].values())


def test_timeout_invalido_fail_closed():
    orch, team = _orch()
    contexts = {a.name: {} for a in orch.agents}

    async def go(val):
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, agent_timeout_s=val)

    loop = asyncio.get_event_loop_policy().new_event_loop()
    for val in (0, -1, float('nan'), float('inf'), '25', True):
        with pytest.raises(ValueError):
            loop.run_until_complete(go(val))
