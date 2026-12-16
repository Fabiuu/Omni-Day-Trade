"""Etapa 3: rss_connector ligado no NewsRuntime e modulos de medicao
ligados na revisao semanal. Fontes aprovadas gratuitas, sem chave;
nada aqui abre ordem nem muda comportamento de decisao."""
import sqlite3

import pytest

from engine.data.revisao_semanal import secoes_medicao
from engine.data.rss_connector import parse_rss_xml
from engine.jobs.news_runtime import NewsRuntime

NOW = 1794082800
RDF = (b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
       b'xmlns="http://purl.org/rss/1.0/" '
       b'xmlns:dc="http://purl.org/dc/elements/1.1/">'
       b'<item rdf:about="https://example.test/a"><title>Release A</title>'
       b'<link>https://example.test/a</link>'
       b'<dc:date>2026-11-07T19:20:00Z</dc:date></item>'
       b'<item rdf:about="https://example.test/b"><title>Sem data</title>'
       b'<link>https://example.test/b</link></item></rdf:RDF>')
ATOM = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        b'<title>Atom release</title><link href="https://example.test/c"/>'
        b'<id>urn:ex:c</id><published>2026-11-07T19:50:00Z</published>'
        b'</entry></feed>')


class _Response:
    def __init__(self, body):
        self.status_code = 200
        self.body = body
        self.headers = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def aiter_bytes(self):
        yield self.body


class _Client:
    def __init__(self, body):
        self.body = body

    def stream(self, *a, **kw):
        return _Response(self.body)


def test_parse_rdf_dc_date_e_sem_data_nao_inventa_frescor():
    entries = parse_rss_xml(RDF, 'fonte', 'https://example.test/feed', NOW)
    assert [e.title for e in entries] == ['Release A', 'Sem data']
    assert entries[0].published_at == NOW - 3600
    assert entries[1].published_at == 0


@pytest.mark.asyncio
async def test_news_runtime_usa_rss_connector_rdf_e_atom(tmp_path):
    r = NewsRuntime(tmp_path / 'rss.db', tmp_path / 'status.json',
                    clock=lambda: NOW)
    src = r.sources[0]
    await r.collect(_Client(RDF), src)
    # item sem data nao entra (frescor nunca inventado)
    rows = r.conn.execute(
        'SELECT link,title,published_epoch,attribution FROM source_items'
    ).fetchall()
    assert rows == [('https://example.test/a', 'Release A', NOW - 3600,
                     src.attribution)]
    await r.collect(_Client(ATOM), r.sources[1])
    links = {row[0] for row in r.conn.execute(
        'SELECT link FROM source_items')}
    assert links == {'https://example.test/a', 'https://example.test/c'}
    r.conn.close()


def _conn_medicao():
    conn = sqlite3.connect(':memory:')
    conn.executescript(
        'CREATE TABLE signals(id INTEGER PRIMARY KEY, symbol TEXT);'
        'CREATE TABLE decisions(id INTEGER PRIMARY KEY, signal_id INTEGER,'
        ' payout REAL);'
        'CREATE TABLE order_intents(idempotency_key TEXT, decision_id INTEGER,'
        ' state TEXT, settle_profit REAL, settle_epoch INTEGER);'
        'CREATE TABLE episodio_flags(episodio_id TEXT, flag TEXT,'
        ' ativa INTEGER, ts_ms INTEGER);')
    conn.execute("INSERT INTO signals VALUES(1,'frxEURUSD')")
    for i in range(80):
        conn.execute('INSERT INTO decisions VALUES(?,1,1.82)', (i,))
        ligada = i < 40
        lucro = 0.82 if i % 4 == 0 else -1.0
        if not ligada:
            lucro = 0.82 if i % 4 != 0 else -1.0
        conn.execute('INSERT INTO order_intents VALUES(?,?,?, ?,?)',
                     ('op%d' % i, i, 'settled', lucro, NOW - i * 60))
        conn.execute('INSERT INTO episodio_flags VALUES(?,?,?,0)',
                     ('op%d' % i, 'ODT_FLAG_TESTE', int(ligada)))
    conn.commit()
    return conn


def test_secoes_medicao_liga_os_cinco_sem_identificadores():
    secoes = secoes_medicao(_conn_medicao(), {})
    assert secoes['breakeven']['global']['todas']['n'] == 80
    flag = secoes['medidor_flags']['ODT_FLAG_TESTE']
    assert flag['ligada']['n'] == 40 and flag['desligada']['n'] == 40
    # ligada pior que o baseline com amostra: criterio avisa, nao aplica
    criterio = secoes['criterio_desligar']['ODT_FLAG_TESTE']
    assert criterio['decisao'] == 'desligar' and criterio['aviso']
    assert isinstance(secoes['carimbo_flags'], dict)
    assert secoes['carimbo_flags']
    raiox = secoes['raiox']
    assert raiox['operacoes'] == 80 and raiox['duplicatas'] == 0
    assert len(raiox['hash_agregado']) == 64
    assert 'op0' not in repr(secoes)


def test_secoes_medicao_falha_isolada_por_secao():
    secoes = secoes_medicao(sqlite3.connect(':memory:'),
                            {'ODT_FLAG_INEXISTENTE_X': '1'})
    assert secoes['breakeven'] == {'erro': 'OperationalError'}
    # sem episodio_flags o medidor devolve vazio (contrato do modulo)
    assert secoes['medidor_flags'] == {}
    assert secoes['carimbo_flags'] == {'erro': 'ValueError'}
    assert secoes['raiox']['operacoes'] == 0
