"""v22x36zi (decisão registrada): excecao inesperada de UM agente na
coleta vira abstencao registrada (reason_code 'agent_error', nome +
classe do erro em agent_errors) e NUNCA derruba o ciclo - os demais
agentes votam e a decisao segue. Guarda de timeout intacto. Sanitizacao:
so a CLASSE do erro, nunca str(exc) (pode carregar dado do provedor).
"""
import asyncio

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


def _orch():
    team = build_team(FakeLlmClient(
        '{"direction":"CALL","confidence":0.7,"rationale":"fixture"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True)
    return Orchestrator(agents=team)


def _coleta(orch, **kw):
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, **kw)
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(go())


def _explode(orch, nome, classe=RuntimeError):
    async def _boom(candidate, ctx):
        raise classe('fixture-private-detalhe')
    alvo = [a for a in orch.agents if a.name == nome][0]
    alvo.analyze_direction = _boom


def test_um_agente_explodindo_vira_abstencao_e_ciclo_segue():
    orch = _orch()
    _explode(orch, 'analyst_technical')
    col = _coleta(orch, agent_timeout_s=5.0)
    rec = col['records']['analyst_technical']
    assert rec['status'] == 'unavailable'
    assert rec['reason_code'] == 'agent_error'
    assert rec['action'] is None and rec['confidence'] is None
    # nome + classe registrados, sem texto livre
    assert col['agent_errors'] == {'analyst_technical': 'RuntimeError'}
    assert 'private' not in repr(col)
    # os demais agentes rodaram normalmente (ciclo NAO caiu);
    # nenhum outro marcou erro proprio (abstencoes por memoria/
    # dependencia sao regras pre-existentes)
    assert 'synthesis' in col['records']
    assert all(r['reason_code'] != 'agent_error'
               for n, r in col['records'].items()
               if n != 'analyst_technical')
    env = col['envelope']
    alvo = [a for a in env.agents if a.id == 'analyst_technical'][0]
    assert alvo.status == 'unavailable'


def test_erro_sem_timeout_tambem_isolado():
    orch = _orch()
    _explode(orch, 'analyst_volatility')
    col = _coleta(orch)
    assert col['records']['analyst_volatility']['reason_code'] == 'agent_error'
    assert col['agent_errors'] == {'analyst_volatility': 'RuntimeError'}


class _Mem:
    def package(self, **kw):
        return {}


def test_maioria_falhando_coleta_completa_com_todos_registrados():
    # TODOS os 8 agentes que invocam o LLM explodindo (maioria
    # folgada): a coleta retorna com todos registrados e NUNCA
    # excecao. memory_context fake: sem ele os agentes LLM abstem por
    # 'model_unavailable' ANTES de chamar o modelo (gate pre-existente
    # de memoria) e o cenario nao exercita o erro.
    orch = _orch()
    orch.memory_context = _Mem()
    orch._memory_blocked = False
    nomes = ('analyst_technical', 'analyst_volatility', 'analyst_news',
             'multiround_debate', 'risk_debate', 'synthesis',
             'favor', 'contra')
    for n in nomes:
        _explode(orch, n)
    col = _coleta(orch, agent_timeout_s=5.0)
    assert set(col['agent_errors']) == set(nomes)
    assert all(col['records'][n]['reason_code'] == 'agent_error'
               for n in nomes)
    assert len(col['records']) == 10  # frente 1: +entry/contexto


def test_classe_do_erro_preservada_por_tipo():
    orch = _orch()
    _explode(orch, 'analyst_technical', classe=KeyError)
    col = _coleta(orch, agent_timeout_s=5.0)
    assert col['agent_errors'] == {'analyst_technical': 'KeyError'}
