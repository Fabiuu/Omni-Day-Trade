"""pacote7: rationale 501..1000 (aceita pelo parser do runner) nao derruba
o pacote da sintese. Acima de 1000 segue falhando, com agente e tamanho."""
import asyncio

import pytest

from engine.agents.directional_contract import DirectionalContractError
from engine.agents.llm import FakeLlmClient
from engine.agents.synthesis import build_forex_specialist_packet as packet
from engine.agents.team import build_team
from engine.orchestrator import Orchestrator
from test_directional_contract import record
from test_forex_directional_contract import build

_SCOPE = dict(broker='deriv', asset_class='forex', product='options',
              contract_family='rise_fall', environment='demo',
              symbol='frxEURUSD', duration_s=900, decision_id='d1',
              signal_id='s1', horizon_id='h1', evidence_asof_ms=1000,
              weight_version='w1', config_version='c1',
              memory_version='demo_json_v1')


def test_pacote_direto_continua_rejeitando_acima_de_500_com_agente_e_tamanho():
    env = build({'analyst_news': record('CALL')})
    with pytest.raises(DirectionalContractError) as e:
        packet(env, {'analyst_news': 'x' * 600})
    assert 'invalid_rationale' in str(e.value)
    assert 'analyst_news' in str(e.value) and '600' in str(e.value)


def test_pacote_rejeita_acima_de_1000_com_agente_e_tamanho():
    env = build({'analyst_news': record('CALL')})
    with pytest.raises(DirectionalContractError) as e:
        packet(env, {'analyst_news': 'x' * 1001})
    assert 'analyst_news' in str(e.value) and '1001' in str(e.value)


def test_tipo_invalido_mostra_o_nome_do_tipo():
    env = build({'analyst_news': record('CALL')})
    with pytest.raises(DirectionalContractError) as e:
        packet(env, {'analyst_news': True})
    assert 'analyst_news' in str(e.value) and 'bool' in str(e.value)


def _coleta(n):
    import sqlite3
    from datetime import datetime, timezone
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,'
                           '"rationale":"%s"}' % ('x' * n))
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, memory_enabled=True,
                      rationale_max=1000)
    orch = Orchestrator(
        conn=sqlite3.connect(':memory:'), agents=list(reversed(team)),
        memory_account_ref='fixture-account',
        clock=lambda: datetime.fromtimestamp(300, timezone.utc))
    scope = dict(broker='deriv', product='options',
                 contract_family='rise_fall', asset_class='forex',
                 symbol='frxEURUSD', environment='demo', duration_s=900,
                 granularity_s=60, provenance_class='demo_analysis')
    orch.memory_ledger.clock = lambda: 100
    orch.memory_ledger.capture_decision(
        operation_id='eligible', scope=scope, snapshot={'direction': 'CALL'},
        votes=[], decided_ts=100)
    orch.memory_ledger.bind_operation_account(
        operation_id='eligible', account_ref='fixture-account',
        environment='demo')
    contexts = {a.name: {k: ({'rsi': 50} if k == 'indicators'
                             else ['fixture-source'])
                         for k in a.source_keys}
                for a in team if hasattr(a, 'source_keys')}
    return asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=dict(_SCOPE),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=contexts,
        monotonic=lambda: 100.))


def test_coleta_com_rationale_600_nao_derruba_a_sintese():
    out = _coleta(600)
    assert out['records']['synthesis']['status'] == 'available'


def test_coleta_com_rationale_300_segue_igual():
    out = _coleta(300)
    assert out['records']['synthesis']['status'] == 'available'


def test_texto_cortado_chega_a_sintese_com_reticencias_e_500_chars():
    # reconstroi a coleta e olha o que a sintese recebeu no prompt
    import sqlite3
    from datetime import datetime, timezone
    client = FakeLlmClient('{"direction":"CALL","confidence":0.5,'
                           '"rationale":"%s"}' % ('y' * 700))
    team = build_team(client, 'fake', profile='forex_v1',
                      directional_enabled=True, memory_enabled=True,
                      rationale_max=1000)
    orch = Orchestrator(
        conn=sqlite3.connect(':memory:'), agents=list(reversed(team)),
        memory_account_ref='fixture-account',
        clock=lambda: datetime.fromtimestamp(300, timezone.utc))
    scope = dict(broker='deriv', product='options',
                 contract_family='rise_fall', asset_class='forex',
                 symbol='frxEURUSD', environment='demo', duration_s=900,
                 granularity_s=60, provenance_class='demo_analysis')
    orch.memory_ledger.clock = lambda: 100
    orch.memory_ledger.capture_decision(
        operation_id='eligible', scope=scope, snapshot={'direction': 'CALL'},
        votes=[], decided_ts=100)
    orch.memory_ledger.bind_operation_account(
        operation_id='eligible', account_ref='fixture-account',
        environment='demo')
    contexts = {a.name: {k: ({'rsi': 50} if k == 'indicators'
                             else ['fixture-source'])
                         for k in a.source_keys}
                for a in team if hasattr(a, 'source_keys')}
    asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=dict(_SCOPE),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=contexts,
        monotonic=lambda: 100.))
    prompts = [u for (_s, u, _m) in client.calls if 'specialist_votes' in u]
    assert prompts
    assert all(('y' * 499 + '\u2026') in u for u in prompts)
    assert all(('y' * 500) not in u for u in prompts)
