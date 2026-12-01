"""v22x3 (decisão registrada): warmup incremental na reconexao e
reconnect que prova volta de tick apos queda de socket no meio."""
import asyncio
import json
from datetime import datetime, timezone

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.forex_public_feed import ForexPublicConfig


class _FeedWarm:
    def __init__(self, candles):
        self.config = ForexPublicConfig(symbol='frxEURUSD', count=100)
        self.batch = type('B', (), {})()
        self.batch.closed = candles
        self.stopped_reason = None
        self.ingest_calls = []

    def ingest_candles(self, resp, when):
        self.ingest_calls.append(resp)
        novos = [type('C', (), {'epoch': r['epoch']})()
                 for r in resp['candles']]
        self.batch.closed = list(self.batch.closed) + novos


class _Ws:
    """Socket fake: responde ticks_history com candles do 'start'."""

    def __init__(self, sent):
        self.sent = sent

    async def send(self, data):
        self.sent.append(json.loads(data))

    async def recv(self):
        req = self.sent[-1]
        start = req.get('start', 1000000)
        count = int(req.get('count', 3))
        gran = int(req.get('granularity', 60))
        return json.dumps({'candles': [
            dict(epoch=start + i * gran, open=1, high=1, low=1, close=1)
            for i in range(min(count, 3))]})


class _Conn:
    def __init__(self, ws):
        self.ws = ws

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


def _candles(n, base=1000000, gran=60):
    return [type('C', (), {'epoch': base + i * gran})() for i in range(n)]


@pytest.mark.asyncio
async def test_warmup_incremental_busca_so_o_buraco(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    sent = []
    ws = _Ws(sent)
    feed = _FeedWarm(_candles(5, base=1000000))  # ultimo = 1000240
    agora = 1000240 + 180  # buraco de 3 candles
    out = await runner._aquece_feeds(
        {'frxEURUSD': feed}, utc=lambda: agora,
        connect_fn=lambda *a, **k: _Conn(ws))
    req = sent[0]
    assert req.get('start') == 1000240 + 60
    assert req['count'] == 3 + 3  # buraco/gran + margem 3
    assert out['frxEURUSD'] > 0


@pytest.mark.asyncio
async def test_warmup_buraco_grande_cai_no_completo(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    sent = []
    ws = _Ws(sent)
    feed = _FeedWarm(_candles(5, base=1000000))
    agora = 1000240 + 200 * 60  # buraco > janela inteira
    await runner._aquece_feeds({'frxEURUSD': feed}, utc=lambda: agora,
                               connect_fn=lambda *a, **k: _Conn(ws))
    assert 'start' not in sent[0]
    assert sent[0]['count'] == 100


@pytest.mark.asyncio
async def test_warmup_sem_estado_cai_no_completo(monkeypatch):
    monkeypatch.setenv('ODT_FEED_WARMUP', '1')
    sent = []
    ws = _Ws(sent)
    feed = _FeedWarm([])
    feed.batch = None
    await runner._aquece_feeds({'frxEURUSD': feed}, utc=lambda: 1000240,
                               connect_fn=lambda *a, **k: _Conn(ws))
    assert 'start' not in sent[0]


@pytest.mark.asyncio
async def test_socket_cai_no_meio_e_tick_volta():
    """Derruba o socket no meio: 1a tentativa ticka e morre; o
    supervisor limpa o estado do feed (reset_para_reconnect) e a 2a
    tentativa volta a tickar."""
    clock = {'t': 1000.0}
    resets = {'n': 0}

    class F:
        def __init__(self):
            self.last_mono = None

        def reset_para_reconnect(self):
            resets['n'] += 1
            self.last_mono = None

    feed = F()
    tentativa = {'n': 0}

    async def pump(feeds, stop_flag, diag=None, **kw):
        tentativa['n'] += 1
        if tentativa['n'] == 1:
            feeds['frxEURUSD'].last_mono = clock['t']
            clock['t'] += 5
            raise ConnectionError('socket caiu no meio')
        # 2a tentativa: ticks voltam
        feeds['frxEURUSD'].last_mono = clock['t']
        return None

    async def sleep(d):
        clock['t'] += d

    from engine.deriv.reconexao import ReconnectPolicy
    await runner._feed_pump_supervised(
        {'frxEURUSD': feed}, {'stop': False}, pump=pump,
        monotonic=lambda: clock['t'], sleep=sleep, diag={},
        max_total_s=None, dead_escalacao_s=600.0,
        policy=ReconnectPolicy(base_delay=1.0, max_delay=5.0,
                               max_attempts=0, max_total_s=None))
    assert tentativa['n'] == 2
    assert resets['n'] == 1  # estado de conexao limpo antes de religar
    assert feed.last_mono is not None  # tick voltou
