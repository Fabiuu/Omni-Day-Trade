"""v22x37zz23 (decisão registrada): correcoes do coletor de noticias com XML
REAIS salvos (fixtures_news, coletados em 27/11/2026): RBA/BOC (RDF com
dc:date), BOJ (links http do proprio host), SNB (RSS 2.0) e GDELT
(429 -> 1 repeticao). Nenhuma fonte removida."""
from datetime import datetime, timezone
from pathlib import Path

import pytest

import engine.jobs.news_runtime as nr
from engine.jobs.news_runtime import NewsRuntime

FIX = Path(__file__).with_name('fixtures_news')
NOW = int(datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc).timestamp())


class Response:
    def __init__(self, code=200, body=b''):
        self.status_code = code
        self.body = body
        self.headers = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def aiter_bytes(self):
        yield self.body


class Client:
    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.calls = 0

    def stream(self, *a, **kw):
        self.calls += 1
        i = min(self.calls - 1, len(self.respostas) - 1)
        return self.respostas[i]


def _rt(tmp_path):
    return NewsRuntime(tmp_path / 'n.db', tmp_path / 's.json',
                       clock=lambda: NOW, include_batch_two=True,
                       include_geopolitics=True)


def _src(rt, sid):
    return next(s for s in rt.sources if s.id == sid)


def _itens(rt, sid):
    return rt.conn.execute(
        'SELECT link, published_epoch FROM source_items WHERE source=?',
        (sid,)).fetchall()


@pytest.mark.asyncio
@pytest.mark.parametrize('sid,arq', [
    ('rba_media', 'rba_rdf.xml'), ('boc_press', 'boc_rdf.xml'),
    ('snb_news', 'snb_rss.xml'), ('boj_whatsnew', 'boj_http.xml')])
async def test_feed_real_vira_itens_validos(tmp_path, sid, arq):
    rt = _rt(tmp_path)
    await rt.collect(Client(Response(body=(FIX / arq).read_bytes())),
                     _src(rt, sid))
    assert rt.state[sid]['status'] == 'ok', rt.state[sid]
    itens = _itens(rt, sid)
    assert itens
    assert all(l.startswith('https://') for l, _ in itens)
    rt.conn.close()


@pytest.mark.asyncio
async def test_boj_promove_http_so_no_mesmo_host(tmp_path):
    rt = _rt(tmp_path)
    await rt.collect(Client(Response(body=(FIX / 'boj_http.xml').read_bytes())),
                     _src(rt, 'boj_whatsnew'))
    assert all('://www.boj.or.jp/' in l for l, _ in _itens(rt, 'boj_whatsnew'))
    rt.conn.close()
    assert nr._link_https_mesmo_host(
        'http://outro.example/x', 'https://www.boj.or.jp/a') == \
        'http://outro.example/x'
    assert nr._link_https_mesmo_host(
        'http://www.boj.or.jp/x', 'https://www.boj.or.jp/a') == \
        'https://www.boj.or.jp/x'


@pytest.mark.asyncio
async def test_rba_usa_dc_date_como_data(tmp_path):
    rt = _rt(tmp_path)
    await rt.collect(Client(Response(body=(FIX / 'rba_rdf.xml').read_bytes())),
                     _src(rt, 'rba_media'))
    ep = [e for _, e in _itens(rt, 'rba_media')]
    esperado = int(datetime(2026, 11, 5, 23, 45,
                            tzinfo=timezone.utc).timestamp())
    assert esperado in ep
    rt.conn.close()


@pytest.mark.asyncio
async def test_gdelt_429_repete_uma_vez_e_depois_coleta(tmp_path, monkeypatch):
    monkeypatch.setattr(nr, '_ESPERA_429_GDELT_S', 0)
    rss = (FIX / 'snb_rss.xml').read_bytes()
    rt = _rt(tmp_path)
    c = Client(Response(429), Response(body=rss))
    await rt.collect(c, _src(rt, 'gdelt_geopolitics'))
    assert c.calls == 2
    assert rt.state['gdelt_geopolitics']['status'] == 'ok'
    rt.conn.close()


@pytest.mark.asyncio
async def test_gdelt_429_duas_vezes_trava_sem_novo_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(nr, '_ESPERA_429_GDELT_S', 0)
    rt = _rt(tmp_path)
    c = Client(Response(429))
    await rt.collect(c, _src(rt, 'gdelt_geopolitics'))
    assert c.calls == 2
    assert rt.state['gdelt_geopolitics']['status'] == 'latched_http_429'
    rt.conn.close()


@pytest.mark.asyncio
async def test_outra_fonte_429_continua_sem_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(nr, '_ESPERA_429_GDELT_S', 0)
    rt = _rt(tmp_path)
    c = Client(Response(429))
    await rt.collect(c, _src(rt, 'boc_press'))
    assert c.calls == 1
    rt.conn.close()
