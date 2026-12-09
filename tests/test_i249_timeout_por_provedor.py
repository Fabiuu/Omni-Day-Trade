"""i249 (issue #249 parte 2, ordem 10:45:13): timeout POR PROVEDOR na
coleta de votos. O orquestrador aceita agent_timeout_s como DICT
{agente: segundos} - agente ausente do mapa fica SEM wait_for (legado
byte-identico). O runner monta o mapa com o default 25.0 para TODOS os
agentes elegiveis + o override da env ODT_TIMEOUT_AGENTE; sem a env o
mapa NAO e usado e o scalar 25.0 legado segue intacto.
"""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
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


def _collect(orch, timeout):
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, agent_timeout_s=timeout)
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(go())


def test_t1_dict_lento_vira_abstencao_e_demais_sem_wait_for():
    orch, _ = _orch()

    # analyst_technical nunca responde; analyst_volatility responde em
    # 0.5s. Dict so com analyst_technical=0.2: tecnico estoura
    # (collect_timeout) e volatilidade, AUSENTE do mapa, NAO recebe
    # wait_for - completa normal apesar de mais lenta que 0.2s.
    async def _pendurado(candidate, ctx):
        await asyncio.sleep(30)

    for a in orch.agents:
        if a.name == 'analyst_technical':
            a.analyze_direction = _pendurado
        elif a.name == 'analyst_volatility':
            _orig = a.analyze_direction

            async def _lerdo(candidate, ctx, _orig=_orig):
                await asyncio.sleep(0.5)
                return await _orig(candidate, ctx)
            a.analyze_direction = _lerdo

    col = _collect(orch, {'analyst_technical': 0.2})
    rec = col['records']['analyst_technical']
    assert rec['status'] == 'unavailable'
    assert rec['reason_code'] == 'collect_timeout'
    assert rec['action'] is None and rec['confidence'] is None
    # ausente do dict = sem wait_for: NAO pode ter virado collect_timeout
    assert col['records']['analyst_volatility']['reason_code'] != \
        'collect_timeout'


def test_t2_scalar_legado_intacto():
    orch, _ = _orch()

    async def _pendurado(candidate, ctx):
        await asyncio.sleep(30)
    tec = [a for a in orch.agents if a.name == 'analyst_technical'][0]
    tec.analyze_direction = _pendurado

    col = _collect(orch, 0.2)
    assert col['records']['analyst_technical']['reason_code'] == \
        'collect_timeout'


def test_t3_runner_monta_mapa_com_default_e_override():
    # sem env: scalar legado (o runner passa EXATAMENTE 25.0, como hoje)
    assert runner._mapa_timeout_coleta({}) == 25.0
    # com env: dict cobre TODOS os agentes da coleta (incl.
    # multiround_debate/risk_debate) com o default + o override
    d = runner._mapa_timeout_coleta({'ODT_TIMEOUT_AGENTE': 'favor=3'})
    assert d['favor'] == 3.0
    assert d['multiround_debate'] == 25.0
    assert d['risk_debate'] == 25.0
    assert len(d) == 11
    # env invalida: ValueError sobe (strict, nunca engolido)
    with pytest.raises(ValueError):
        runner._mapa_timeout_coleta({'ODT_TIMEOUT_AGENTE': 'bogus=3'})


@pytest.mark.parametrize('val', [
    {1: 5.0},                       # chave nao-str
    {'favor': 0},                   # zero
    {'favor': -2.0},                # negativo
    {'favor': float('nan')},        # NaN
    {'favor': float('inf')},        # infinito
    {'favor': True},                # bool
    {'favor': '25'},                # texto
])
def test_t4_dict_invalido_fail_closed(val):
    orch, _ = _orch()
    with pytest.raises(ValueError):
        _collect(orch, val)
