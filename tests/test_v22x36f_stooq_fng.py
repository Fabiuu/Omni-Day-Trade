# -*- coding: utf-8 -*-
"""v22x36f Stooq/F&G (decisão registrada, fila; ordem assistente):
conector read-only com cache diario/12h, fail-closed; contexto
INFORMATIVO no pacote do Fumi so sob ODT_STOOQ_FNG=1 (nunca cria
pacote, nunca muda ausencia)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import aceite_1_live_demo as a1  # noqa: E402
from engine.data.stooq_fng import (contexto_stooq_fng,
                                   stooq_fechamentos, stooq_vies_diario)

CSV = ('Date,Open,High,Low,Close,Volume\n'
       '2026-11-16,1.10,1.11,1.09,1.100,0\n'
       '2026-11-17,1.10,1.11,1.09,1.101,0\n'
       '2026-11-18,1.10,1.11,1.09,1.102,0\n'
       '2026-11-19,1.10,1.11,1.09,1.103,0\n'
       '2026-11-20,1.10,1.11,1.09,1.104,0\n'
       '2026-11-21,1.10,1.11,1.09,1.110,0\n').encode()

FNG = json.dumps({'data': [{'value': '72',
                            'value_classification': 'Greed'}]}).encode()


def _fetch_ok(url):
    if 'stooq' in url:
        return CSV
    return FNG


def test_stooq_cache_e_vies(tmp_path):
    chamadas = []

    def fetch(url):
        chamadas.append(url)
        return _fetch_ok(url)

    closes = stooq_fechamentos(tmp_path, 'frxEURUSD', agora=1000.0,
                               fetch_fn=fetch)
    assert closes is not None and len(chamadas) == 1
    # cache fresco = sem novo fetch
    closes2 = stooq_fechamentos(tmp_path, 'frxEURUSD', agora=2000.0,
                                fetch_fn=fetch)
    assert closes == closes2 and len(chamadas) == 1
    # vies: ultimo 1.110 acima da media (1.102) = 1
    assert stooq_vies_diario(tmp_path, 'frxEURUSD', agora=2000.0,
                             fetch_fn=fetch) == 1
    # cache velho = novo fetch
    stooq_fechamentos(tmp_path, 'frxEURUSD', agora=2000.0 + 90000,
                      fetch_fn=fetch)
    assert len(chamadas) == 2


def test_stooq_fail_closed(tmp_path):
    def fetch_erro(url):
        return None

    assert stooq_fechamentos(tmp_path, 'frxEURUSD', agora=1.0,
                             fetch_fn=fetch_erro) is None
    assert stooq_vies_diario(tmp_path, 'frxEURUSD', agora=1.0,
                             fetch_fn=fetch_erro) is None
    assert stooq_fechamentos(tmp_path, 'XXX', agora=1.0,
                             fetch_fn=_fetch_ok) is None
    # CSV lixo = None
    assert stooq_fechamentos(tmp_path, 'frxEURUSD', agora=1.0,
                             fetch_fn=lambda u: b'lixo') is None
    # poucos candles = vies None
    csv2 = b'Date,Open,High,Low,Close,Volume\n2026-11-20,1,1,1,1.0,0\n'
    assert stooq_vies_diario(tmp_path, 'frxEURUSD', agora=1.0,
                             fetch_fn=lambda u: csv2) is None


def test_contexto_e_injecao_fumi(tmp_path, monkeypatch):
    import engine.data.stooq_fng as sf
    monkeypatch.setattr(sf, '_get', _fetch_ok)  # determinismo sem rede
    ctx = contexto_stooq_fng(tmp_path, 'frxEURUSD')
    assert ctx['stooq_vies_diario'] == 1
    assert 'fng_value' not in ctx
    contexts = {'analyst_news': {'forex_news_packet': {
        'news_items': [{'title': 'x'}], 'status': 'available'}}}
    # flag OFF = pacote inalterado
    monkeypatch.delenv('ODT_STOOQ_FNG', raising=False)
    assert a1._injeta_stooq_fng(contexts, 'frxEURUSD', tmp_path) is None
    assert 'stooq_fng' not in contexts['analyst_news'][
        'forex_news_packet']
    # flag ON = contexto no pacote
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    a1._injeta_stooq_fng(contexts, 'frxEURUSD', tmp_path)
    assert contexts['analyst_news']['forex_news_packet'][
        'stooq_fng']['stooq_vies_diario'] == 1
    # sem pacote = NUNCA cria
    contexts2 = {'analyst_news': {}}
    a1._injeta_stooq_fng(contexts2, 'frxEURUSD', tmp_path)
    assert 'forex_news_packet' not in contexts2['analyst_news']
    # symbol fora do padrao = so FNG
    ctx2 = contexto_stooq_fng(tmp_path, 'XXX')
    assert ctx2 is None or 'stooq_vies_diario' not in ctx2


def _csv_fechamentos(vals):
    linhas = ['Date,Open,High,Low,Close,Volume']
    for i, v in enumerate(vals):
        linhas.append('2026-11-%02d,1,1,%s,%s,0' % (10 + i, v, v))
    return ('\n'.join(linhas)).encode()


def _fred_csv(vals):
    # FRED DTWEXBGS: DATE,VALUE; datas recentes (a checagem de frescor do
    # DXY e < 3 dias com o relogio real).
    import datetime as _dt
    hoje = _dt.date.today()
    base = hoje - _dt.timedelta(days=len(vals) - 1)
    linhas = ['DATE,DTWEXBGS'] + [
        '%s,%s' % (base + _dt.timedelta(days=i), v)
        for i, v in enumerate(vals)]
    return ('\n'.join(linhas)).encode()


def _fetch_indices(url):
    if 's=^spx' in url or 's=^ndq' in url or 's=^dax' in url \
            or 's=^nkx' in url:
        return _csv_fechamentos([100, 101, 102, 103, 104, 110])
    if 's=dx.f' in url:
        return _csv_fechamentos([100, 101, 102, 103, 104, 90])
    if 'VIXCLS' in url:
        # VIX caindo = risk-on (vies -1, invertido no score)
        return _fred_csv([30, 29, 28, 27, 26, 20])
    if 'DTWEXBGS' in url:
        # fallback FRED do DXY (o Stooq dx.f foi removido): serie caindo
        return _fred_csv([100, 101, 102, 103, 104, 90])
    if 'alternative.me' in url:
        return FNG
    return None


def test_indices_vies_e_risk_score(tmp_path, monkeypatch):
    import engine.data.stooq_fng as sf
    monkeypatch.setattr(sf, '_get', _fetch_indices)  # sem rede
    # a serie diaria (fallback FRED do DXY) usa _get_diaria, nao _get:
    monkeypatch.setattr(sf, '_get_diaria', _fetch_indices)
    vies = sf.stooq_indices_vies(tmp_path, agora=1000.0)
    assert vies == {'SP500': 1, 'NASDAQ100': 1, 'DAX': 1,
                    'NIKKEI225': 1, 'DXY': -1, 'VIX': -1}
    # DXY/VIX invertidos: os seis contribuem +1 = score 1.0
    assert sf.risk_on_score(tmp_path, agora=1000.0) == 1.0
    # sem nenhum dado = None (fail-closed)
    assert sf.risk_on_score(tmp_path / 'vazio', agora=1000.0,
                            fetch_fn=lambda url: None) is None


def test_risk_context_texto_e_injetado_nas_5_llms(tmp_path, monkeypatch):
    import engine.data.stooq_fng as sf
    monkeypatch.setattr(sf, '_get', _fetch_indices)  # sem rede
    monkeypatch.setattr(sf, '_get_diaria', _fetch_indices)
    monkeypatch.delenv('ODT_STOOQ_FNG', raising=False)
    # flag OFF = sem texto
    assert a1._risk_context_texto(tmp_path) is None
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    txt = a1._risk_context_texto(tmp_path)
    assert 'SP500 +1' in txt and 'DXY -1' in txt
    assert 'risk-on score +1.00' in txt

    class _AgenteFake:
        def __init__(self, name):
            self.name = name
            self.source_keys = ('indicators',)

        async def analyze(self, candidate, context):
            return None

    closed = []
    preco = 1.0
    for i in range(120):
        abre = preco
        preco = preco * 1.0001
        closed.append(type('C', (), {'close': preco, 'open': abre,
                                     'high': preco * 1.0002,
                                     'low': abre * 0.9998,
                                     'epoch': 1700000000 + i * 300,
                                     'volume': 10})())
    batch = type('B', (), {'closed': closed})()
    view = {'status': 'ok', 'candle_batch': batch,
            'price': closed[-1].close}
    feed = type('F', (), {'snapshot': lambda self, *a: view})()
    agentes = [_AgenteFake(n)
               for n in ('favor', 'contra', 'multiround_debate',
                         'risk_debate', 'synthesis', 'analyst_news')]
    ctx = a1._feed_contexts(agentes, {'frxEURUSD': feed},
                            risk_text=txt)
    for nome in ('favor', 'contra', 'multiround_debate',
                 'risk_debate', 'synthesis'):
        assert ctx[nome].get('risk_context') == txt
    # Fumi NAO recebe o resumo global (recebe so o pacote dele)
    assert 'risk_context' not in ctx['analyst_news']
    # flag OFF = sem chave (byte-identico)
    monkeypatch.delenv('ODT_STOOQ_FNG', raising=False)
    ctx2 = a1._feed_contexts(agentes, {'frxEURUSD': feed},
                             risk_text=txt)
    assert all('risk_context' not in c for c in ctx2.values())
    # projecao no DirectionalAgent: entra no prompt do usuario;
    # sem a chave = payload sem o campo (byte-identico)
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    import asyncio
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
    loop = asyncio.get_event_loop()
    out = loop.run_until_complete(
        ag.analyze_direction(object(), {
            'indicators': {'rsi_14': 55.0}, 'symbol': 'frxEURUSD',
            'duration_s': 300, 'risk_context': txt}))
    assert out.get('direction') == 'CALL'
    assert 'risk_context' in capturado['user']
    loop.run_until_complete(
        ag.analyze_direction(object(), {
            'indicators': {'rsi_14': 55.0}, 'symbol': 'frxEURUSD',
            'duration_s': 300}))
    assert 'risk_context' not in capturado['user']


def test_atlas_ajuste_consolidado_indices_wiring(tmp_path, monkeypatch):
    import engine.data.stooq_fng as sf
    monkeypatch.setattr(sf, '_get', _fetch_indices)  # sem rede
    usd = {'available': True, 'label': 'PROXY', 'return': 0.0,
           'as_of_epoch': 1800300000, 'previous_epoch': 1800299940}
    records = {'favor': {'status': 'available', 'action': 'CALL',
                         'confidence': 0.6}}
    monkeypatch.delenv('ODT_STOOQ_FNG', raising=False)
    # flag OFF = sem indices (legado byte-identico)
    r0 = a1._atlas_ajuste_consolidado(records, 'CALL', usd,
                                      'frxEURUSD',
                                      utc=lambda: 1800300060,
                                      work_root=tmp_path)
    assert r0['reason'] == 'usd_flat'
    assert r0['requested_adjustment'] == 0.0
    # flag ON = indices somados com peso neutro 0.15, dentro do teto
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    # v22x37c (decisão registrada): a borda le SOMENTE o cache em disco do
    # stooq (zz); semeia o cache como a 1a rodada do boot faz.
    sf.stooq_indices_vies(tmp_path, fetch_fn=sf._get)
    r1 = a1._atlas_ajuste_consolidado(records, 'CALL', usd,
                                      'frxEURUSD',
                                      utc=lambda: 1800300060,
                                      work_root=tmp_path)
    assert r1['reason'] == 'indices_aligned'
    assert 0 < r1['requested_adjustment'] <= 0.05
