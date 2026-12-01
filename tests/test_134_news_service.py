# v22q (decisão registrada + 21:30:49): NewsRuntime 45min com ETag/
# If-Modified-Since, servico continuo (instancia unica) e check de
# frescor news_stale. Testes NOVOS; test_133 segue pinado.
import json
import os

import pytest

from engine.jobs.news_runtime import NewsRuntime
from scripts import check_news_fresh, news_runtime_service

RSS = b'<rss><channel><item><title>Official rate release</title><link>https://example.test/release</link><pubDate>Sat, 07 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>'
NOW = 1794082800


class Response:
    def __init__(self, code=200, body=RSS, headers=None):
        self.status_code = code
        self.body = body
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def aiter_bytes(self):
        yield self.body


class Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers_seen = []

    def stream(self, *a, **kw):
        self.headers_seen.append(dict(kw.get('headers') or {}))
        return self.responses[min(len(self.headers_seen) - 1,
                                  len(self.responses) - 1)]


@pytest.mark.asyncio
async def test_304_revalida_sem_duplicar_e_envia_validadores(tmp_path):
    clock = [NOW]
    r = NewsRuntime(tmp_path / 'rss.db', tmp_path / 'status.json',
                    clock=lambda: clock[0], exclusive=False)
    c = Client([Response(200, headers={'ETag': '"abc"', 'Last-Modified': 'Sat, 07 Nov 2026 12:00:00 GMT'}),
                Response(304)])
    src = r.sources[0]
    await r.collect(c, src)
    rows1 = r.conn.execute('SELECT * FROM source_items').fetchall()
    assert len(rows1) == 1 and rows1[0][4] == NOW
    clock[0] = NOW + 2700
    await r.collect(c, src)
    rows2 = r.conn.execute('SELECT * FROM source_items').fetchall()
    # 304: mesma linha (titulo/link/publicacao intactos), fetched_at novo.
    assert len(rows2) == 1 and rows2[0][4] == NOW + 2700
    assert rows2[0][:4] == rows1[0][:4]
    assert r.state[src.id]['status'] == 'ok'
    # 2a requisicao levou os validadores salvos do 200.
    assert c.headers_seen[1].get('If-None-Match') == '"abc"'
    assert c.headers_seen[1].get('If-Modified-Since', '').endswith('GMT')
    r.close()


@pytest.mark.asyncio
async def test_fumi_available_por_3h_simuladas_com_304(tmp_path):
    # Criterio ddecisão registrada: Fumi segue available por 3h simuladas
    # com cadencia 45 min (4 revalidacoes 304 dentro das janelas).
    from engine.data.local_source_context import LocalSourceContext
    from email.utils import formatdate
    fresh_rss = RSS.replace(b'Sat, 07 Nov 2026 12:00:00 GMT',
                            formatdate(NOW, usegmt=True).encode())
    clock = [NOW]
    r = NewsRuntime(tmp_path / 'rss.db', tmp_path / 'status.json',
                    clock=lambda: clock[0], exclusive=False)
    c = Client([Response(200, body=fresh_rss, headers={'ETag': '"x"'}),
                Response(304)])
    src = r.sources[0]
    await r.collect(c, src)
    for round_n in range(1, 5):
        clock[0] = NOW + round_n * 2700
        await r.collect(c, src)
        items = LocalSourceContext(r.db, asset_class='forex').recent_items(clock[0])
        assert len(items) == 1, f'Fumi unavailable na rodada {round_n}'
    assert clock[0] == NOW + 3 * 3600
    r.close()


def test_lock_instancia_unica(tmp_path):
    import logging
    log = logging.getLogger('t134')
    lock = tmp_path / 'svc.pid'
    fd = news_runtime_service._acquire_pid_lock(lock, log)
    assert fd is not None
    try:
        # Segunda aquisicao com o proprio PID vivo = recusada.
        assert news_runtime_service._acquire_pid_lock(lock, log) is None
    finally:
        os.close(fd)
    lock.unlink()
    # Lock obsoleto (PID inexistente) = assumido.
    lock.write_text('99999999')
    fd2 = news_runtime_service._acquire_pid_lock(lock, log)
    assert fd2 is not None
    os.close(fd2)


def test_pid_alive():
    assert news_runtime_service._pid_alive(os.getpid()) is True
    assert news_runtime_service._pid_alive(99999999) is False
    assert news_runtime_service._pid_alive(0) is False


def test_check_news_fresh_verde_e_news_stale(tmp_path, capsys):
    db = tmp_path / 'news.sqlite'
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,PRIMARY KEY(source,link))')
    conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
                 ('ecb', 'https://example.test/1', 't', NOW - 60, NOW, 'ECB'))
    conn.commit()
    conn.close()
    argv = ['--db', str(db)]
    assert check_news_fresh.main(argv, now=lambda: NOW) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'fresh'
    # fetched_at velho demais = news_stale claro, exit 1.
    assert check_news_fresh.main(argv, now=lambda: NOW + 3601) == 1
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'unavailable' and out['reason'] == 'news_stale'
    # v22w (Driver 23:42 repro caso 2; acompanha a regra abstain
    # aprovada por o dono/assistente, pre-aprovacao decisão registrada):
    # published velho demais com fetched RECENTE = coleta viva sem
    # materia fresca -> abstencao 'no_fresh_news', RC0 (antes RC1
    # news_stale, contrato desalinhado com o runner).
    conn = sqlite3.connect(db)
    conn.execute('UPDATE source_items SET fetched_at=?, published_epoch=?',
                 (NOW + 3601, NOW - 6 * 3600 - 1))
    conn.commit()
    conn.close()
    assert check_news_fresh.main(argv, now=lambda: NOW + 3601) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'no_fresh_news'


def test_check_news_fresh_refresh_sob_demanda(tmp_path, capsys):
    db = tmp_path / 'news.sqlite'
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,PRIMARY KEY(source,link))')
    conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
                 ('ecb', 'https://example.test/1', 't', NOW - 60, NOW - 4000, 'ECB'))
    conn.commit()
    conn.close()
    calls = []

    def refresh():
        calls.append(1)
        conn = sqlite3.connect(db)
        conn.execute('UPDATE source_items SET fetched_at=?', (NOW,))
        conn.commit()
        conn.close()

    rc = check_news_fresh.main(['--db', str(db), '--refresh-if-stale'],
                               now=lambda: NOW, refresh_fn=refresh)
    assert rc == 0 and calls == [1]
    out = json.loads(capsys.readouterr().out)
    assert out['status'] == 'fresh' and out['refreshed'] is True


def test_check_db_ausente_e_news_stale(tmp_path, capsys):
    rc = check_news_fresh.main(['--db', str(tmp_path / 'nada.sqlite')])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out['reason'] == 'news_stale'
