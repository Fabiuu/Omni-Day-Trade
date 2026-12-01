"""v22p (decisão registrada): aquecimento M1 no start via ticks_history
publico (somente leitura), gap de FDS tratado (so o ultimo trecho
contiguo). Offline: conexao ws falsa."""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.forex_public_feed import ForexPublicFeed

_BASE = (1_800_000_000 // 60) * 60
NOW = _BASE + 17  # 17s apos a borda: candle da borda ainda formando
FECHADO = _BASE - 60  # ultimo candle FECHADO (epoch alinhado, %60==0)


def _rows(last_closed, n, base=1.10):
    return [dict(epoch=last_closed - 60 * (n - 1 - i),
                 open=base, high=base + 0.001, low=base - 0.001,
                 close=base) for i in range(n)]


class FakeWs:
    def __init__(self, rows_por_simbolo):
        self.rows_por_simbolo = rows_por_simbolo
        self.enviados = []

    async def send(self, raw):
        self.enviados.append(json.loads(raw))

    async def recv(self):
        req = self.enviados[-1]
        rows = self.rows_por_simbolo[req['ticks_history']]
        if isinstance(rows, Exception):
            raise rows
        if isinstance(rows, dict):
            return json.dumps(rows)  # resposta crua custom (erro etc.)
        return json.dumps(dict(msg_type='candles', req_id=req['req_id'],
                               echo_req=dict(req), candles=rows))


class FakeConnect:
    def __init__(self, rows_por_simbolo):
        self.ws = FakeWs(rows_por_simbolo)
        self.chamadas = 0

    def __call__(self, url, **kwargs):
        self.chamadas += 1
        return self

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


def _feed(symbol='frxEURUSD'):
    return ForexPublicFeed(symbol, duration_s=2100, history_count=100)


def test_env_off_nada_ingerido(monkeypatch):
    monkeypatch.delenv('ODT_FEED_WARMUP', raising=False)
    feed = _feed()
    conn = FakeConnect({'frxEURUSD': _rows(FECHADO, 100)})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {} and feed.batch is None and conn.chamadas == 0


def test_historico_ingerido_antes_do_pump(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    feed = _feed()
    rows = _rows(FECHADO, 99) + _rows(_BASE, 1)  # 99 fechados + 1 formando
    conn = FakeConnect({'frxEURUSD': rows})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {'frxEURUSD': 99}
    assert len(feed.batch.closed) == 99
    assert feed.batch.closed[-1].epoch == FECHADO
    req = conn.ws.enviados[0]
    assert req['style'] == 'candles' and req['granularity'] == 60
    assert req['count'] == 100 and req['end'] == 'latest'


def test_gap_fds_corta_para_trecho_final(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    feed = _feed()
    fim_sexta = FECHADO - 70 * 60  # 70 minutos de salto (FDS simulado)
    rows = _rows(fim_sexta, 40) + _rows(FECHADO, 60)
    conn = FakeConnect({'frxEURUSD': rows})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {'frxEURUSD': 60}
    assert feed.batch.closed[0].epoch == FECHADO - 59 * 60
    assert feed.batch.closed[-1].epoch == FECHADO


def test_erro_ws_feed_frio_sem_levantar(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    feed = _feed()
    conn = FakeConnect({'frxEURUSD': RuntimeError('ws caiu')})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {} and feed.batch is None


def test_resposta_erro_feed_frio(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    feed = _feed()
    conn = FakeConnect({'frxEURUSD': dict(msg_type='candles', req_id=1,
                                          error={'code': 'x',
                                                 'message': 'bad'})})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {} and feed.batch is None


def test_trecho_curto_demais_ingere_mesmo_assim(monkeypatch):
    # mercado recem-aberto (domingo): so 12 candles contiguos — ingere
    # (returns parciais valem); indicadores seguem fail-closed ate 50.
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    feed = _feed()
    conn = FakeConnect({'frxEURUSD': _rows(FECHADO, 12)})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: NOW, connect_fn=conn))
    assert out == {'frxEURUSD': 12}
    assert len(feed.batch.closed) == 12


def test_linha_invalida_nao_derruba_outros(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    bom, ruim = _feed('frxEURUSD'), _feed('frxGBPUSD')
    conn = FakeConnect({'frxEURUSD': _rows(FECHADO, 60),
                        'frxGBPUSD': dict(msg_type='candles', req_id=1,
                                          error={'code': 'x',
                                                 'message': 'bad'})})
    out = asyncio.run(runner._aquece_feeds(
        {'frxEURUSD': bom, 'frxGBPUSD': ruim}, utc=lambda: NOW,
        connect_fn=conn))
    assert out == {'frxEURUSD': 60}
    assert len(bom.batch.closed) == 60 and ruim.batch is None
