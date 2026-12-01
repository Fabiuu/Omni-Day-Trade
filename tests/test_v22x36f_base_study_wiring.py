# -*- coding: utf-8 -*-
"""v22x36f estudo de base 2/2 (decisão registrada, aprovados 12:52).

Cobre: fetch M15 com cache diario (recalculo so 1x/dia, falha =
cache anterior), priors do estudo no Beta dos pesos (redutor-only,
limitado a PRIOR_OPS), resumo injetado nas 5 LLMs de direcao so sob
ODT_GRAFICO=1 (fora das source_keys: ausente = byte-identico).
"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import aceite_1_live_demo as a1  # noqa: E402
from engine.data.agent_learning import PRIOR_OPS, beta_weight  # noqa: E402
from engine.data.base_study import compute_base_study  # noqa: E402
from engine.data.numeric_learning import pesos_features_tecnicas  # noqa: E402
from engine.models import Candle  # noqa: E402


def _velas(n=1200, epoch0=1_700_000_000, passo=900):
    """Tendencia persistente (mesmo gerador do test_v22x36f_base_study):
    garante celulas de estudo com sinais de tendencia."""
    out = []
    preco = 1.10
    for i in range(n):
        out.append(Candle(symbol='frxEURUSD', granularity_s=900,
                          epoch=epoch0 + i * passo, open=preco,
                          high=preco + 0.0008,
                          low=preco - 0.0008 * 0.2,
                          close=preco + 0.0008))
        preco += 0.0008
    return out


def _estudo_dict():
    return compute_base_study(_velas())


class _RespWS:
    def __init__(self, resp):
        self._resp = resp

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, _msg):
        return None

    async def recv(self):
        return json.dumps(self._resp)


def _resp_candles(velas):
    return {'msg_type': 'candles', 'candles': [
        {'epoch': v.epoch, 'open': v.open, 'high': v.high,
         'low': v.low, 'close': v.close} for v in velas]}


def test_beta_weight_prior_rate_aditivo_default_byte_identico():
    assert beta_weight(3, 2) == beta_weight(3, 2, prior_rate=0.5)
    assert beta_weight(0, 0) == 1.0
    assert beta_weight(0, 0, prior_rate=0.7) == pytest.approx(1.4)
    # piso 0.5: prior baixo encolhe, mas nunca abaixo do piso
    assert beta_weight(0, 0, prior_rate=0.2) == 0.5
    # prior invalido = neutro 0.5
    assert beta_weight(3, 2, prior_rate='x') == beta_weight(3, 2)
    assert beta_weight(3, 2, prior_rate=0.0) == beta_weight(3, 2)
    assert beta_weight(3, 2, prior_rate=1.0) == beta_weight(3, 2)
    assert beta_weight(3, 2, prior_rate=1.5) == beta_weight(3, 2)
    assert beta_weight(3, 2, prior_rate=float('nan')) == beta_weight(3, 2)


def test_pesos_features_priors_aditivo(tmp_path):
    sem = pesos_features_tecnicas(tmp_path)
    com = pesos_features_tecnicas(tmp_path, priors={'rsi_extreme': 0.7})
    assert sem == pesos_features_tecnicas(tmp_path, priors=None)
    assert sem == pesos_features_tecnicas(tmp_path, priors='lixo')
    assert com['rsi_extreme']['weight'] == pytest.approx(1.4)
    assert com['adx_trend']['weight'] == 1.0
    # prior limitado a PRIOR_OPS: muitas operacoes reais vencem o prior
    import engine.data.numeric_learning as nl
    orig = nl.feature_hit_stats
    nl.feature_hit_stats = lambda *a, **k: {
        f: (0, 100) if f == 'rsi_extreme' else (0, 0)
        for f in nl.FEATURES_TECNICAS + nl.FEATURES_GRAFICO}
    try:
        w = pesos_features_tecnicas(tmp_path, priors={'rsi_extreme': 0.9})
    finally:
        nl.feature_hit_stats = orig
    esperado = beta_weight(0, 100, prior_rate=0.9)
    assert w['rsi_extreme']['weight'] == esperado
    # prior de 30 ops NAO domina 100 reais: peso < 1.0 (redutor)
    assert esperado < 1.0
    assert PRIOR_OPS == 30


@pytest.mark.asyncio
async def test_estudo_base_atualiza_cache_diario(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_GRAFICO', '1')
    velas = _velas()
    chamadas = []

    def connect(_url, **_kw):
        chamadas.append(1)
        return _RespWS(_resp_candles(velas))

    slot = {'mono': None, 'symbol': None}
    mono = [0.0]
    await a1._estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: mono[0],
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert len(chamadas) == 1
    doc = json.loads(
        (tmp_path / 'base-study' / 'frxEURUSD.json').read_text())
    assert doc['date'] == '2026-11-24'
    assert type(doc['study']) is dict and doc['study']
    # mesmo dia = sem novo fetch
    await a1._estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: mono[0] + 7200,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert len(chamadas) == 1
    # dia seguinte = recalculo
    await a1._estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: mono[0] + 90000,
        utc_fn=lambda: '2026-11-25', connect_fn=connect)
    assert len(chamadas) == 2
    doc2 = json.loads(
        (tmp_path / 'base-study' / 'frxEURUSD.json').read_text())
    assert doc2['date'] == '2026-11-25'


@pytest.mark.asyncio
async def test_estudo_base_atualiza_flag_off_e_falha(tmp_path,
                                                     monkeypatch):
    monkeypatch.delenv('ODT_GRAFICO', raising=False)
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    chamadas = []

    def connect(_url, **_kw):
        chamadas.append(1)
        raise RuntimeError('rede')

    slot = {'mono': None, 'symbol': None}
    await a1._estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 0.0,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert chamadas == []  # flags OFF = nunca busca
    assert not (tmp_path / 'base-study').exists()
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    await a1._estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 0.0,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert chamadas == [] or chamadas == [1]  # falha = fail-closed
    assert a1._carrega_base_study(tmp_path, 'frxEURUSD') is None


def test_carrega_base_study_e_priors(tmp_path):
    # doc sintetico com taxas intermediarias (priors_da_base exige
    # 0.0 < rate < 1.0: taxa extrema 0/1 nao vira prior)
    doc = {'date': '2026-11-24',
           'study': {'12|rsi_extreme': {'rate': 0.7, 'n': 40,
                                        'n_valid': 15},
                     '12|adx_trend': {'rate': 0.3, 'n': 35,
                                      'n_valid': 12},
                     '13|plus_di_cross': {'rate': 0.8, 'n': 31,
                                          'n_valid': 11}}}
    pasta = tmp_path / 'base-study'
    pasta.mkdir()
    (pasta / 'frxEURUSD.json').write_text(json.dumps(doc),
                                          encoding='utf-8')
    lido = a1._carrega_base_study(tmp_path, 'frxEURUSD')
    assert type(lido) is dict and len(lido) == 3
    import time as _t
    orig = _t.time
    _t.time = lambda: 12 * 3600 + 100
    try:
        priors = a1._priors_base(tmp_path, 'frxEURUSD')
    finally:
        _t.time = orig
    assert priors == {'rsi_extreme': 0.7, 'adx_trend': 0.3}
    assert a1._priors_base(tmp_path / 'nada', 'frxEURUSD') is None
    assert a1._carrega_base_study(tmp_path, 'frxGBPUSD') is None
    # cache corrompido = None
    (pasta / 'frxGBPUSD.json').write_text('{lixo', encoding='utf-8')
    assert a1._carrega_base_study(tmp_path, 'frxGBPUSD') is None


class _AgenteFake:
    def __init__(self, name, keys):
        self.name = name
        self.source_keys = keys

    async def analyze(self, candidate, context):
        return None


def _feeds_fake():
    closed = _velas(120, passo=60)
    batch = type('B', (), {'closed': closed})()
    view = {'status': 'ok', 'candle_batch': batch,
            'price': closed[-1].close}
    feed = type('F', (), {
        'snapshot': lambda self, *a: view})()
    return {'frxEURUSD': feed}


def test_feed_contexts_resumo_base_nas_llms(monkeypatch):
    agentes = [_AgenteFake(n, ('indicators',))
               for n in ('favor', 'contra', 'multiround_debate',
                         'risk_debate', 'synthesis')]
    agentes.append(_AgenteFake('analyst_news', ('indicators',)))
    estudo = _estudo_dict()
    monkeypatch.setenv('ODT_GRAFICO', '1')
    ctx = a1._feed_contexts(agentes, _feeds_fake(),
                            base_study_map={'frxEURUSD': estudo})
    for nome in ('favor', 'contra', 'multiround_debate',
                 'risk_debate', 'synthesis'):
        resumo = ctx[nome].get('base_study_summary')
        assert type(resumo) is str and 'NAO' in resumo.upper()
    # Fumi NAO recebe
    assert 'base_study_summary' not in ctx['analyst_news']
    # flag OFF = byte-identico (sem chave)
    monkeypatch.delenv('ODT_GRAFICO')
    ctx2 = a1._feed_contexts(agentes, _feeds_fake(),
                             base_study_map={'frxEURUSD': estudo})
    assert all('base_study_summary' not in c for c in ctx2.values())
    # sem mapa = sem chave mesmo com flag ON
    monkeypatch.setenv('ODT_GRAFICO', '1')
    ctx3 = a1._feed_contexts(agentes, _feeds_fake())
    assert all('base_study_summary' not in c for c in ctx3.values())
    ctx4 = a1._feed_contexts(
        agentes, _feeds_fake(), base_study_map={'frxEURUSD': None})
    assert all('base_study_summary' not in c for c in ctx4.values())


def test_analyze_direction_projeta_resumo(monkeypatch):
    from engine.agents.base import DirectionalAgent

    capturado = {}

    class _Client:
        async def complete(self, system, user, model):
            capturado['user'] = user
            return '{"direction":"CALL","confidence":0.7,' \
                '"rationale":"ok"}'

    inner = type('I', (), {'name': 'favor',
                           'source_keys': ('indicators',)})()
    ag = DirectionalAgent(inner, _Client(), 'm', system_prompt='sys',
                          source_keys=('indicators',))
    import asyncio
    ctx = {'indicators': {'rsi_14': 55.0}, 'symbol': 'frxEURUSD',
           'duration_s': 300,
           'base_study_summary': 'Estudo de base: rsi_extreme 12h 60%.'}
    out = asyncio.get_event_loop().run_until_complete(
        ag.analyze_direction(object(), ctx))
    assert out.get('direction') == 'CALL'
    assert 'base_study_summary' in capturado['user']
    # sem a chave = payload sem o campo
    out2 = asyncio.get_event_loop().run_until_complete(
        ag.analyze_direction(object(), {'indicators': {'rsi_14': 55.0},
                                        'symbol': 'frxEURUSD',
                                        'duration_s': 300}))
    assert 'base_study_summary' not in capturado['user']
