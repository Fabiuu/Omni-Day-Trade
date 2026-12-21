"""Frente 1: os 11 agentes votam de verdade (CALL/PUT/ESPERAR).

News/volatilidade/contexto/entry_timer deixam de ser filtro ou
abstencao permanente: com dados emitem voto auditavel; ESPERAR e
voto deliberado sem vantagem direcional (presenca no quorum, nunca
direcional); abstencao so sem dados, com motivo registrado.
"""
import asyncio
import json

import pytest

from engine.agents.analysts import (forex_context_vote,
                                    forex_entry_timer_vote,
                                    forex_volatility_vote)
from engine.agents.directional_contract import ABSTAIN_CODES, AGENT_IDS
from engine.agents.llm import parse_directional_json
from engine.agents.team import build_team
from engine.data.auditoria_decisao import resumo_votos_direcao
from engine.orchestrator import Orchestrator

IND_ALTA = dict(ema_20=1.0900, ema_50=1.0850, macd_hist=0.0005,
                adx_14=30.0, rsi_14=55.0, atr_14=0.0002)
IND_BAIXA = dict(ema_20=1.0800, ema_50=1.0850, macd_hist=-0.0005,
                 adx_14=30.0, rsi_14=45.0, atr_14=0.0002)
SCOPE = dict(broker='deriv', asset_class='forex', product='options',
             contract_family='rise_fall', environment='demo',
             symbol='frxEURUSD', duration_s=900, decision_id='d1',
             signal_id='s1', horizon_id='h0',
             evidence_asof_ms=1700000000000, weight_version='w1',
             config_version='c1', memory_version='m1')


class _FakeLlm:
    def __init__(self, direction='CALL'):
        self.direction = direction

    async def complete(self, system, user, model, agent=None):
        return json.dumps({'direction': self.direction,
                           'confidence': 0.7,
                           'rationale': 'evidencia do snapshot'})


def _team(direction='CALL'):
    return build_team(_FakeLlm(direction), 'm', profile='forex_v1',
                      directional_enabled=True,
                      numeric_directional_enabled=True,
                      azathoth_directional_enabled=True,
                      memory_enabled=False)


def _contexts(team, indicators=IND_ALTA, regime='trend', close=1.0920):
    return {a.name: dict(indicators=dict(indicators), close=close,
                         regime=regime, returns=[0.001] * 60,
                         duration_s=900, granularity_s=60,
                         gross_payout=1.85,
                         forex_news_packet={'items': [1]})
            for a in team}


def _coleta(team, contexts):
    cand = type('C', (), dict(
        signal=type('S', (), dict(symbol='frxEURUSD'))(),
        duration_s=900))()
    orch = Orchestrator(conn=None, agents=team)
    col = asyncio.run(orch.collect_forex_votes(
        cand, trusted_scope=dict(SCOPE),
        eligible_symbols=frozenset({'frxEURUSD'}), contexts=contexts,
        parallel_specialists=True, parallel_favor_contra=True))
    return orch, col


def test_time_tem_os_11_com_wrapper_direcional():
    team = _team()
    assert [a.name for a in team] and len(team) == 11
    assert {a.name for a in team} == set(AGENT_IDS)
    for a in team:
        assert hasattr(a, 'analyze_direction'), a.name
        assert getattr(a, 'source_keys', None), a.name


def test_11_votos_disponiveis_com_dados_completos():
    team = _team()
    orch, col = _coleta(team, _contexts(team))
    votos = {e.id: e for e in col['envelope'].agents}
    assert len(votos) == 11
    for papel in AGENT_IDS:
        e = votos[papel]
        assert e.status == 'available', (papel, e.reason_code)
        assert e.action == 'CALL', papel
        assert col['rationales'][papel], papel
    sel = orch.select_forex_votes(
        col, trusted_scope=dict(SCOPE),
        eligible_symbols=frozenset({'frxEURUSD'}),
        now_mono=col['envelope'].checked_mono)
    assert sel.result == 'CALL'
    assert sel.quorum_count == 11
    assert set(sel.effective_policy) == set(AGENT_IDS)


def test_esperar_llm_e_presenca_sem_voto_direcional():
    team = _team(direction='ESPERAR')
    orch, col = _coleta(team, _contexts(team))
    votos = {e.id: e for e in col['envelope'].agents}
    for papel in ('favor', 'contra', 'analyst_news', 'synthesis',
                  'multiround_debate', 'risk_debate'):
        e = votos[papel]
        assert e.status == 'unavailable' and e.action is None
        assert e.reason_code == 'esperar', papel
        assert col['rationales'][papel], papel
    assert 'esperar' in ABSTAIN_CODES
    sel = orch.select_forex_votes(
        col, trusted_scope=dict(SCOPE),
        eligible_symbols=frozenset({'frxEURUSD'}),
        now_mono=col['envelope'].checked_mono)
    # 5 numericos direcionais + 6 ESPERAR de presenca
    assert sel.quorum_count == 11
    assert dict(sel.scores) == {'CALL': '5', 'PUT': '0'}


def test_parser_aceita_esperar_e_rejeita_wait():
    ok = parse_directional_json(
        '{"direction": "ESPERAR", "confidence": 0.5,'
        ' "rationale": "sem vantagem"}')
    assert ok['direction'] == 'ESPERAR'
    with pytest.raises(ValueError):
        parse_directional_json(
            '{"direction": "WAIT", "confidence": 0.5,'
            ' "rationale": "wait"}')


def test_volatilidade_vota_put_e_esperar_extrema():
    ctx = dict(indicators=dict(IND_BAIXA), close=1.0780, regime='trend')
    assert forex_volatility_vote(None, ctx)['direction'] == 'PUT'
    ctx['indicators']['atr_14'] = 0.01
    diag = {}
    out = forex_volatility_vote(None, ctx, diag=diag)
    assert out['direction'] == 'ESPERAR'
    assert diag['reason_detail'] == 'volatilidade_extrema'
    # momentum conflitante tambem e ESPERAR, nunca direcao inventada
    ctx2 = dict(indicators=dict(IND_ALTA, macd_hist=-0.0005),
                close=1.0920, regime='trend')
    assert forex_volatility_vote(None, ctx2)['direction'] == 'ESPERAR'
    # sem dados: abstencao com motivo
    diag = {}
    assert forex_volatility_vote(None, {'indicators': {}}, diag=diag) is None
    assert diag['reason_detail'] and 'esperar' not in diag


def test_entry_timer_vota_dois_lados_e_esperar():
    alta = dict(indicators=dict(IND_ALTA), close=1.0920)
    assert forex_entry_timer_vote(None, alta)['direction'] == 'CALL'
    baixa = dict(indicators=dict(IND_BAIXA), close=1.0780)
    assert forex_entry_timer_vote(None, baixa)['direction'] == 'PUT'
    neutro = dict(indicators=dict(IND_ALTA, rsi_14=80.0), close=1.0920)
    diag = {}
    out = forex_entry_timer_vote(None, neutro, diag=diag)
    assert out['direction'] == 'ESPERAR'
    assert diag['reason_detail'] == 'fechamento_nao_confirmou'
    diag = {}
    assert forex_entry_timer_vote(None, {}, diag=diag) is None
    assert diag['reason_detail'] == 'indicators_invalid'


def test_contexto_vota_tendencia_esperar_e_usd_conflitante():
    alta = dict(indicators=dict(IND_ALTA), close=1.0920, regime='trend',
                symbol='frxEURUSD')
    assert forex_context_vote(None, alta)['direction'] == 'CALL'
    lateral = dict(alta, regime='sideways')
    assert forex_context_vote(None, lateral)['direction'] == 'ESPERAR'
    # USD forte (retorno positivo, USD na ponta) = lado PUT, contra a
    # tendencia de alta do par: contexto conflitante = ESPERAR.
    conflito = dict(alta, role_readings={'analyst_context_score': {
        'available': True, 'usd_return': 0.002}})
    diag = {}
    out = forex_context_vote(None, conflito, diag=diag)
    assert out['direction'] == 'ESPERAR'
    assert diag['reason_detail'] == 'contexto_usd_conflitante'
    # USD fraco alinha com CALL e sobe a confianca
    alinhado = dict(alta, role_readings={'analyst_context_score': {
        'available': True, 'usd_return': -0.002}})
    out = forex_context_vote(None, alinhado)
    assert out['direction'] == 'CALL'
    assert out['confidence'] > forex_context_vote(None, alta)['confidence']
    diag = {}
    assert forex_context_vote(None, {}, diag=diag) is None
    assert diag['reason_detail'] == 'context_inputs_invalid'


def test_sem_dados_abstem_com_motivo_na_coleta():
    team = _team()
    contexts = _contexts(team)
    for papel in ('analyst_volatility', 'entry_timer',
                  'analyst_context_score'):
        contexts[papel] = {}
    _orch, col = _coleta(team, contexts)
    votos = {e.id: e for e in col['envelope'].agents}
    for papel in ('analyst_volatility', 'entry_timer',
                  'analyst_context_score'):
        e = votos[papel]
        assert e.status == 'unavailable' and e.action is None
        assert e.reason_code == 'missing', papel


def test_placar_auditoria_conta_esperar():
    records = {
        'favor': dict(status='available', action='CALL', confidence=0.7),
        'analyst_volatility': dict(status='unavailable', action=None,
                                   confidence=None, reason_code='esperar'),
        'entry_timer': dict(status='available', action='PUT',
                            confidence=0.6),
    }
    bloco = resumo_votos_direcao(records, 'CALL')
    assert bloco['n_call'] == 1 and bloco['n_put'] == 1
    assert bloco['n_esperar'] == 1


def test_launcher_cadeia_free_e_warmup_no_perfil():
    import scripts.launcher_demo_continuo as launcher
    pool = launcher._PERFIL_ENV_POOL_LLM
    assert pool['AI_PROVIDERS_CHAIN'] == 'nvidia,gemini,openrouter,groq'
    for prov in ('GEMINI', 'OPENROUTER', 'GROQ'):
        assert pool[f'AI_LLM_USERNAMES_{prov}']
        assert pool[f'AI_MODELS_{prov}']
    assert launcher._PERFIL_ENV_FIXA['ODT_FEED_WARMUP'] == '1'
    assert 'ODT_FOREX_SO_8_DIRECAO' not in launcher._PERFIL_ENV_FIXA
