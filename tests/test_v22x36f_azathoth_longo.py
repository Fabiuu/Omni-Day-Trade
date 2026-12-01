# -*- coding: utf-8 -*-
"""v22x36f Azathoth longo (decisão registrada, fila 13:48).

Cobre: fetch M1 paginado (~2 semanas, 1 req/s, cache diario em disco,
fail-closed), returns longos substituindo SO o 'returns' do
timemachine sob ODT_APRENDIZADO_NUMERICO=1 (sem cache = legado
byte-identico), e o teto do MC elevado para 25000 (2 semanas de M1).
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import aceite_1_live_demo as a1  # noqa: E402
from engine.agents.timemachine import forex_monte_carlo_vote  # noqa: E402
from engine.models import Candle  # noqa: E402


def _pagina(epoch_fim, n=5000, passo=60, preco0=1.10):
    """Pagina de n candles M1 terminando em epoch_fim (crescente)."""
    return [{'epoch': epoch_fim - (n - 1 - i) * passo,
             'open': preco0, 'high': preco0 * 1.0005,
             'low': preco0 * 0.9995,
             'close': round(preco0 * (1 + 0.00001 * ((i % 7) - 3)), 6)}
            for i in range(n)]


class _RespWS:
    def __init__(self, resp):
        self._resp = resp

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, msg):
        self.req = json.loads(msg)

    async def recv(self):
        return json.dumps(self._resp)


def _connect_paginado(paginas, chamadas):
    def connect(_url, **_kw):
        i = len(chamadas)
        chamadas.append(1)
        return _RespWS({'msg_type': 'candles',
                        'candles': paginas[min(i, len(paginas) - 1)]})
    return connect


@pytest.mark.asyncio
async def test_m1_longo_pagina_e_ordena(monkeypatch):
    monkeypatch.setattr(a1.asyncio, 'sleep',
                        lambda *_a, **_k: _noop_async())
    p1 = _pagina(1_700_000_000)          # mais antiga
    p2 = _pagina(1_700_000_000 + 5000 * 60)  # mais recente
    chamadas = []
    candles = await a1._m1_longo_coleta(
        _connect_paginado([p2, p1], chamadas), 'frxEURUSD', alvo=6000)
    assert candles is not None
    assert len(candles) == 6000  # 5000 + 1000 mais antigas do alvo
    epochs = [c[0] for c in candles]
    assert epochs == sorted(epochs)
    assert candles[-1][0] == 1_700_000_000 + 5000 * 60 - 60  # fecha a
    # ultima vela (em aberto) e descartada na primeira pagina


async def _noop_async():
    return None


@pytest.mark.asyncio
async def test_azathoth_hist_cache_diario_e_flag(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    chamadas = []
    slot = {'mono': None, 'symbol': None}
    connect = _connect_paginado([_pagina(1_700_000_000, n=2000)], chamadas)
    monkeypatch.setattr(a1.asyncio, 'sleep',
                        lambda *_a, **_k: _noop_async())
    await a1._azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 0.0,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert chamadas == []  # flag OFF = nunca busca
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    await a1._azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 0.0,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert len(chamadas) == 1
    doc = json.loads(
        (tmp_path / 'azathoth-hist' / 'frxEURUSD.json').read_text())
    assert doc['date'] == '2026-11-24'
    # mesmo dia = sem novo fetch
    await a1._azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 7200.0,
        utc_fn=lambda: '2026-11-24', connect_fn=connect)
    assert len(chamadas) == 1
    # falha de rede = cache anterior preservado
    def connect_erro(_url, **_kw):
        chamadas.append(1)
        raise RuntimeError('rede')
    await a1._azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=lambda: 90000.0,
        utc_fn=lambda: '2026-11-25', connect_fn=connect_erro)
    doc2 = json.loads(
        (tmp_path / 'azathoth-hist' / 'frxEURUSD.json').read_text())
    assert doc2['date'] == '2026-11-24'


def test_azathoth_returns_longo_fail_closed(tmp_path):
    assert a1._azathoth_returns_longo(tmp_path, 'frxEURUSD') is None
    pasta = tmp_path / 'azathoth-hist'
    pasta.mkdir()
    (pasta / 'frxEURUSD.json').write_text('{lixo', encoding='utf-8')
    assert a1._azathoth_returns_longo(tmp_path, 'frxEURUSD') is None
    # poucos candles = None
    doc = {'date': '2026-11-24',
           'candles': [[1_700_000_000 + i * 60, 1.10 + i * 0.0001]
                       for i in range(10)]}
    (pasta / 'frxEURUSD.json').write_text(json.dumps(doc),
                                          encoding='utf-8')
    assert a1._azathoth_returns_longo(tmp_path, 'frxEURUSD') is None
    # 100 candles = 99 returns validos
    doc['candles'] = [[1_700_000_000 + i * 60, 1.10 + i * 0.0001]
                      for i in range(100)]
    (pasta / 'frxEURUSD.json').write_text(json.dumps(doc),
                                          encoding='utf-8')
    r = a1._azathoth_returns_longo(tmp_path, 'frxEURUSD')
    assert type(r) is list and len(r) == 99
    assert all(type(x) is float for x in r)


def test_mc_aceita_2_semanas_de_returns():
    # teto elevado para 25000 (Azathoth longo, decisão registrada)
    returns = [0.0002, -0.0001] * 10000  # 20000 returns (~2 semanas M1)
    diag = {}
    voto = forex_monte_carlo_vote(
        object(), {'returns': returns, 'duration_s': 900,
                   'granularity_s': 60, 'gross_payout': 1.9}, diag=diag)
    assert diag.get('reason_detail') != 'returns_too_long'
    # acima de 25000 segue fail-closed
    diag2 = {}
    voto2 = forex_monte_carlo_vote(
        object(), {'returns': [0.0001] * 25001, 'duration_s': 900,
                   'granularity_s': 60, 'gross_payout': 1.9}, diag=diag2)
    assert voto2 is None
    assert diag2.get('reason_detail') == 'returns_too_long'


class _AgenteFake:
    def __init__(self, name, keys):
        self.name = name
        self.source_keys = keys

    async def analyze(self, candidate, context):
        return None


def _feeds_fake():
    closed = [Candle(symbol='frxEURUSD', granularity_s=60,
                     epoch=1_700_000_000 + i * 60, open=1.10,
                     high=1.1005, low=1.0995, close=1.10 + i * 0.0001)
              for i in range(120)]
    batch = type('B', (), {'closed': closed})()
    view = {'candle_channel_age_s': 5, 'tick_age_s': 5,
            'candle_age_s': 5, 'candle_batch': batch,
            'price': closed[-1].close}
    feed = type('F', (), {'snapshot': lambda self, *a: view})()
    return {'frxEURUSD': feed}


def test_feed_contexts_returns_longo_so_timemachine(monkeypatch):
    agentes = [_AgenteFake('timemachine',
                           ('returns', 'duration_s', 'granularity_s',
                            'gross_payout')),
               _AgenteFake('analyst_technical', ('indicators',))]
    longos = [0.0001, -0.00005] * 100  # 200 returns
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    ctx = a1._feed_contexts(agentes, _feeds_fake(),
                            azathoth_returns_map={'frxEURUSD': longos})
    assert ctx['timemachine']['returns'] == longos
    assert 'returns' not in ctx['analyst_technical']
    # flag OFF = returns do feed (curto)
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO')
    ctx2 = a1._feed_contexts(agentes, _feeds_fake(),
                             azathoth_returns_map={'frxEURUSD': longos})
    assert ctx2['timemachine']['returns'] != longos
    assert len(ctx2['timemachine']['returns']) == 119
    # sem mapa = legado
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    ctx3 = a1._feed_contexts(agentes, _feeds_fake())
    assert len(ctx3['timemachine']['returns']) == 119
    # lista curta demais = legado
    ctx4 = a1._feed_contexts(
        agentes, _feeds_fake(),
        azathoth_returns_map={'frxEURUSD': [0.001] * 10})
    assert len(ctx4['timemachine']['returns']) == 119
