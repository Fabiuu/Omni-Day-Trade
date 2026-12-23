"""Ciclo 40s: deadline duro do fechamento do candle, agentes em
paralelo, ABSTAIN no estouro, quorum dos disponiveis, modelos free
rapidos com chaves existentes e replay p50/p95/max pre-instalador.

Fixtures locais; nada toca rede, keyring, Deriv ou conta REAL.
"""
import asyncio
import json
import time

import pytest

import scripts.aceite_1_live_demo as runner
import scripts.launcher_demo_continuo as launcher
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.orchestrator import Orchestrator
from scripts.replay_ciclo40s import main as replay_main, resumo


def _scope():
    return dict(broker='deriv', asset_class='forex', product='options',
                contract_family='rise_fall', environment='demo',
                symbol='frxEURUSD', duration_s=900, decision_id='d1',
                signal_id='s1', horizon_id='h0',
                evidence_asof_ms=1795400000000, weight_version='fixed1',
                config_version='c1', memory_version='off')


def _orch(velocidade):
    team = build_team(FakeLlmClient(
        '{"direction":"CALL","confidence":0.7,"rationale":"fixture"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True)
    for agente in team:
        agente.memory_enabled = False
        if velocidade == 'pendurado':
            async def _pendura(candidate, ctx):
                await asyncio.sleep(30)
            agente.analyze_direction = _pendura
        else:
            async def _rapido(candidate, ctx):
                return dict(status='available', direction='CALL',
                            confidence=0.7, rationale='fixture',
                            reason_code='call')
            agente.analyze_direction = _rapido
    return Orchestrator(agents=team)


def _coleta(orch, **kw):
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, parallel_specialists=True,
            parallel_concurrency=8, parallel_favor_contra=True, **kw)

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(go())
    finally:
        loop.close()


def test_ciclo40s_constantes_fecham_40():
    assert runner.DEADLINE_CICLO_S == 40.0
    assert runner.TIMEOUT_AGENTE_CURTO_S == 8.0
    assert sum(runner.ORCAMENTO_FASES_VOTACAO_S.values()) == 32
    assert runner.TETO_COLETA_VOTACAO_S == 32.0
    assert runner.TETO_COLETA_VOTACAO_S + runner.RESERVA_DECISAO_S \
        == runner.DEADLINE_CICLO_S
    assert runner._mapa_timeout_coleta({}) == 8.0


def test_ciclo40s_pior_caso_coleta_dentro_do_teto_com_abstain():
    # Todos pendurados: coleta fecha na soma dos budgets (escala
    # 0,14+0,09+0,09) com ABSTAIN, nunca no timeout cheio do agente.
    orch = _orch('pendurado')
    t0 = time.monotonic()
    col = _coleta(
        orch, agent_timeout_s=5.0, phase_deadline_mono=t0 + 0.32,
        phase_budget_s={'especialistas': 0.14, 'sintese': 0.09,
                        'favor_contra': 0.09},
        phase_gate_disponivel=True)
    assert time.monotonic() - t0 < 1.0
    assert col['records']
    assert all(r['reason_code'] == 'collect_timeout'
               for r in col['records'].values())


def test_ciclo40s_gate_disponivel_comeca_com_fatia_menor_que_budget():
    # Janela restante (0,2) menor que o budget dos especialistas
    # (14): sem gate disponivel a coleta esvaziava (missing); com
    # gate, os disponiveis votam e o quorum decide com quem chegou.
    orch = _orch('rapido')
    t0 = time.monotonic()
    col = _coleta(
        orch, agent_timeout_s=runner.TIMEOUT_AGENTE_CURTO_S,
        phase_deadline_mono=t0 + 5.0,
        phase_budget_s=dict(runner.ORCAMENTO_FASES_VOTACAO_S),
        phase_gate_disponivel=True)
    disponiveis = [e for e in col['envelope'].agents
                   if e.status == 'available']
    assert len(disponiveis) >= 5


def test_bug25_quorum_disponiveis_ligado_nos_callers():
    # Bug 25: o gate existia no orquestrador e no teste, mas nenhum
    # caller de producao passava phase_gate_disponivel=True - o gate
    # legado exigia o budget inteiro da fase caber ate o deadline e,
    # em ciclo lento/onda (prep comendo a janela), sintese e
    # favor/contra nem comecavam (missing, sem presenca no quorum).
    fonte = open(runner.__file__, encoding='utf-8').read()
    assert fonte.count('phase_gate_disponivel=True') == 2
    # Funcional: com a fatia restante menor que o budget, as fases
    # dependentes registram presenca (voto ou ABSTAIN), nunca missing.
    orch = _orch('pendurado')
    t0 = time.monotonic()
    col = _coleta(
        orch, agent_timeout_s=5.0, phase_deadline_mono=t0 + 0.32,
        phase_budget_s={'especialistas': 0.14, 'sintese': 0.09,
                        'favor_contra': 0.09},
        phase_gate_disponivel=True)
    for nome in ('synthesis', 'favor', 'contra'):
        assert col['records'][nome]['reason_code'] == 'collect_timeout'


def test_ciclo40s_gate_disponivel_invalido_falha_fechado():
    orch = _orch('rapido')
    with pytest.raises(ValueError):
        _coleta(orch, phase_gate_disponivel='sim')


def test_ciclo40s_news_na_cadeia_rapida_existente():
    fonte = open(launcher.__file__, encoding='utf-8').read()
    assert "env['ODT_NEWS_CADEIA'] = '1'" in fonte
    # Cadeia padrao ja existente: free rapida, nvidia fora.
    assert runner._CADEIA_NEWS_PADRAO[0] == ('groq', 'openai/gpt-oss-20b')
    assert all(p != 'nvidia' for p, _m in runner._CADEIA_NEWS_PADRAO)


def test_replay_ciclo40s_p50_p95_max_e_acima():
    linhas = [
        {'timing_etapas_s': {'coleta_s': 10.0, 'ciclo_total_s': 12.0},
         'llm_routes': [{'provider': 'groq', 'model': 'm1',
                         'latency_s': 1.0}]},
        {'timing_etapas_s': {'coleta_s': 20.0, 'ciclo_total_s': 22.0}},
        {'timing_etapas_s': {'coleta_s': 30.0, 'ciclo_total_s': 45.0}},
    ]
    out = resumo(linhas)
    assert out['metrica'] == 'ciclo_total_s'
    assert out['ciclo']['n'] == 3
    assert out['ciclo']['p50_s'] == 22.0
    assert out['ciclo']['max_s'] == 45.0
    assert out['ciclo']['acima_limite'] == 1
    assert out['aprovado'] is False
    assert out['rotas']['groq/m1']['p95_s'] == 1.0


def test_replay_ciclo40s_sem_dado_real_nao_aprova(tmp_path, capsys):
    log = tmp_path / 'cycle-log.jsonl'
    log.write_text(json.dumps({'gate_reason': 'x'}) + '\n',
                   encoding='utf-8')
    assert replay_main([str(log)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out['ciclo']['n'] == 0 and out['aprovado'] is False


def test_replay_ciclo40s_aprovado_rc0(tmp_path, capsys):
    log = tmp_path / 'cycle-log.jsonl'
    log.write_text('\n'.join(json.dumps(
        {'coleta_span_s': v}) for v in (5.0, 9.0, 15.0)) + '\n',
        encoding='utf-8')
    assert replay_main([str(log)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['metrica'] == 'coleta_s'
    assert out['ciclo']['p95_s'] == 15.0
    assert out['ciclo']['acima_limite'] == 0
