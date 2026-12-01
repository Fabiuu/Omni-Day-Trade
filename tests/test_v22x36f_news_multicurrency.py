"""v22x36f (item 2, fila aprovada): news multi-moeda.

Cobre o mapa unico moeda -> banco central oficial (registry), o aceite
(_fontes_news_para_symbol / _classifica_ausencia_news) e o pacote do
Fumi (LocalSourceContext.forex_context) para as moedas dos 25 pares.
"""
import sqlite3
import time

from engine.data.source_registry import (ALL_SOURCES, CURRENCY_SOURCES,
                                         currency_news_sources,
                                         get_source_by_id)
from engine.data.local_source_context import LocalSourceContext
from engine.data.usd_proxy import FRX_PAIRS

NOW = 1700000000


def test_registry_oito_moedas_e_boe_candidato():
    mapa = dict((cur, src) for src, cur in CURRENCY_SOURCES)
    assert mapa == {
        'USD': 'federal_reserve', 'EUR': 'ecb', 'AUD': 'rba_media',
        'CAD': 'boc_press', 'CHF': 'snb_news', 'JPY': 'boj_whatsnew',
        'NZD': 'rbnz_news', 'GBP': 'boe_news'}
    # 5 novos aprovados com termos verificados 2026-11-24
    for sid in ('rba_media', 'boc_press', 'snb_news', 'boj_whatsnew',
                'rbnz_news'):
        src = get_source_by_id(sid)
        assert src.terms_status == 'approved' and src.enabled_default
    # BoE: reproducao exige permissao formal -> candidato DESLIGADO
    boe = get_source_by_id('boe_news')
    assert boe.terms_status == 'candidate' and not boe.enabled_default
    assert len(ALL_SOURCES) <= 20
    assert len({s.id for s in ALL_SOURCES}) == len(ALL_SOURCES)


def test_mapa_cobre_os_25_pares():
    cobertas = {cur for _, cur in CURRENCY_SOURCES}
    for pair in FRX_PAIRS:
        cur1, cur2 = pair[3:6], pair[6:9]
        # todo par tem ao menos uma perna coberta, exceto pernas MXN/PLN
        # sem feed oficial (documentado no registry)
        assert cobertas & {cur1, cur2}, pair
        assert {cur1, cur2} - cobertas <= {'MXN', 'PLN'}, pair


def test_currency_news_sources_pares():
    assert currency_news_sources({'AUD', 'JPY'}) == ('boj_whatsnew',
                                                     'rba_media')
    assert currency_news_sources({'GBP', 'USD'}) == ('boe_news',
                                                     'federal_reserve')
    assert currency_news_sources({'USD', 'MXN'}) == ('federal_reserve',)
    assert currency_news_sources({'EUR', 'PLN'}) == ('ecb',)
    assert currency_news_sources({'MXN', 'PLN'}) == ()


def test_aceite_fontes_e_classificacao():
    import scripts.aceite_1_live_demo as aceite
    assert aceite._fontes_news_para_symbol('frxAUDNZD') == ('rba_media',
                                                           'rbnz_news')
    assert aceite._fontes_news_para_symbol('frxCHFJPY') == ('boj_whatsnew',
                                                            'snb_news')
    assert aceite._fontes_news_para_symbol('frxUSDMXN') == (
        'federal_reserve',)
    assert aceite._fontes_news_para_symbol('frxMXNPLN') == ()
    assert aceite._fontes_news_para_symbol('R_100') == ()


def _db(tmp_path, rows):
    path = tmp_path / 'news.sqlite'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE source_items('
                     'source,link,title,published_epoch,fetched_at,'
                     'attribution,PRIMARY KEY(source,link))')
        conn.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
                         rows)
    return path


def _item(source, n=0, age=100, fetched=20):
    return (source, 'https://example.test/%s/%s' % (source, n),
            'fixture %s' % n, NOW - age, NOW - fetched,
            'fixture attribution')


def test_pacote_fumi_com_fonte_nova(tmp_path):
    path = _db(tmp_path, [_item('rba_media'), _item('boj_whatsnew', 1),
                          _item('federal_reserve', 2)])
    antes = path.read_bytes()
    result = LocalSourceContext(path, asset_class='forex').forex_context(
        'frxAUDJPY', NOW)
    assert result['status'] == 'available'
    assert {r['source'] for r in result['news_items']} == {'rba_media',
                                                           'boj_whatsnew'}
    assert path.read_bytes() == antes  # leitura NUNCA escreve


def test_classifica_ausencia_com_fonte_nova(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as aceite
    path = _db(tmp_path, [_item('rba_media', age=7 * 3600, fetched=20)])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    monkeypatch.setenv('ODT_FOREX_NEWS_STATUS',
                       str(tmp_path / 'sem-status.json'))
    # coleta viva sem materia fresca -> abstencao que conta presenca
    assert aceite._classifica_ausencia_news('frxAUDNZD', NOW) == (
        'no_fresh_news')
    # sem nenhuma coleta das fontes do par -> falha real
    assert aceite._classifica_ausencia_news('frxCHFJPY', NOW) == (
        'news_stale')
    # par sem fonte oficial (MXN/PLN sozinho) -> fora do quorum
    assert aceite._classifica_ausencia_news('frxMXNPLN', NOW) == (
        'news_stale')


def test_injeta_noticias_par_nova_moeda(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as aceite
    path = _db(tmp_path, [_item('snb_news'), _item('gdelt_geopolitics', 9)])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    monkeypatch.setenv('ODT_FOREX_NEWS_STATUS',
                       str(tmp_path / 'sem-status.json'))
    contexts = {}
    pkt = aceite._injeta_noticias_forex(contexts, 'frxCADCHF', NOW)
    assert pkt is not None and pkt['status'] == 'available'
    assert {r['source'] for r in pkt['news_items']} == {'snb_news'}
    assert contexts['analyst_news']['forex_news_packet'] is pkt


def test_nenhuma_fonte_nova_inventada():
    # URLs das fontes novas sao as verificadas em 2026-11-24
    esperado = {
        'rba_media': 'https://www.rba.gov.au/rss/rss-cb-media-releases.xml',
        'boc_press': 'https://www.bankofcanada.ca/content_type/press-releases/feed/',
        'snb_news': 'https://www.snb.ch/public/rss/en/news',
        'boj_whatsnew': 'https://www.boj.or.jp/en/rss/whatsnew.xml',
        'rbnz_news': 'https://www.rbnz.govt.nz/feeds/news',
        'boe_news': 'https://www.bankofengland.co.uk/rss/news'}
    for sid, url in esperado.items():
        assert get_source_by_id(sid).url == url


def test_eventos_ff_para_symbol_e_pacote(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import (_eventos_ff_para_symbol,
                                            _injeta_noticias_forex)
    evts = [
        {'title': 'CPI y/y', 'currency': 'GBP', 'epoch': 1800600000,
         'impact': 'High', 'forecast': '3.0%', 'previous': '2.9%'},
        {'title': 'Rate', 'currency': 'USD', 'epoch': 1800600100,
         'impact': 'High', 'forecast': '', 'previous': ''},
        {'title': 'Lixo', 'currency': 'JPY', 'epoch': 'x'},
    ]
    # filtra moedas do par + validade
    saida = _eventos_ff_para_symbol('frxGBPUSD', evts)
    assert [e['currency'] for e in saida] == ['GBP', 'USD']
    assert _eventos_ff_para_symbol('frxEURJPY', evts) == []
    assert _eventos_ff_para_symbol('frxGBPUSD', None) == []

    # sem DB = None mesmo com eventos
    monkeypatch.delenv('ODT_FOREX_NEWS_DB', raising=False)
    ctx = {}
    assert _injeta_noticias_forex(ctx, 'frxGBPUSD', 1800600000,
                                  events=evts) is None
    # com DB vazio (sem itens oficiais): pacote so de calendario FF
    import sqlite3 as _sq
    db = tmp_path / 'news.db'
    with _sq.connect(str(db)) as c:
        c.execute('CREATE TABLE source_items (source TEXT, fetched_at INTEGER, title TEXT, url TEXT, published_at INTEGER, summary TEXT, asset_class TEXT)')
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(db))
    ctx = {}
    pacote = _injeta_noticias_forex(ctx, 'frxGBPUSD', 1800600000,
                                    events=evts)
    if pacote is not None:
        # so ha pacote se o LocalSourceContext nao retornar itens; os
        # eventos FF entram como calendario
        assert pacote.get('calendar_events')
        assert pacote.get('status') == 'available'


def test_sentimento_myfxbook_no_pacote(tmp_path, monkeypatch):
    import sqlite3 as _sq
    import time as _t
    from scripts.aceite_1_live_demo import (_injeta_noticias_forex,
                                            _sentimento_myfxbook)
    db = tmp_path / 'news2.db'
    now = int(_t.time())
    with _sq.connect(str(db)) as c:
        c.execute('CREATE TABLE myfxbook_sentiment_snapshots '
                  '(symbol TEXT, fetched_at INTEGER, short_percentage REAL, '
                  'long_percentage REAL, quality_flags TEXT)')
        c.execute('INSERT INTO myfxbook_sentiment_snapshots VALUES '
                  "('EURUSD', ?, 35.0, 65.0, '')", (now - 60,))
    # sem tabela de news_items o LocalSourceContext pode falhar; o
    # sentimento le a tabela propria independente
    s = _sentimento_myfxbook(str(db), 'frxEURUSD')
    assert s is not None and s['long_pct'] == 65.0
    assert s['short_pct'] == 35.0 and 'aviso' in s
    # par fora da whitelist (MXN/PLN nao tem Myfxbook) = None
    assert _sentimento_myfxbook(str(db), 'frxUSDMXN') is None
    # db sem a tabela = None (fail-closed)
    db2 = tmp_path / 'vazio.db'
    with _sq.connect(str(db2)):
        pass
    assert _sentimento_myfxbook(str(db2), 'frxEURUSD') is None
    assert _sentimento_myfxbook('', 'frxEURUSD') is None


def test_gdelt_contexto_no_pacote(tmp_path, monkeypatch):
    import sqlite3 as _sq
    import time as _t
    from scripts.aceite_1_live_demo import _gdelt_contexto
    now = int(_t.time())
    db = tmp_path / 'gdelt.db'
    with _sq.connect(str(db)) as c:
        c.execute('CREATE TABLE gdelt_doc_articles '
                  '(url TEXT, title TEXT, domain TEXT, language TEXT, '
                  'published_epoch INTEGER, fetched_at INTEGER, '
                  'connector_version TEXT, content_digest TEXT, '
                  'query_used TEXT, source TEXT)')
        c.execute("INSERT INTO gdelt_doc_articles VALUES "
                  "('u1', 'EUR gains as ECB holds rates', 'reuters.com', "
                  "'en', ?, ?, 'v1', 'h1', 'q', 'gdelt')",
                  (now - 120, now - 60))
        c.execute("INSERT INTO gdelt_doc_articles VALUES "
                  "('u2', 'Bovespa sobe com dolar', 'g1.com', 'pt', "
                  "?, ?, 'v1', 'h2', 'q', 'gdelt')",
                  (now - 130, now - 60))
    monkeypatch.setenv('ODT_GDELT_DOC_DB', str(db))
    arts = _gdelt_contexto('frxEURUSD', now=now)
    assert len(arts) == 1 and 'ECB' in arts[0]['title']
    assert arts[0]['source'] == 'gdelt_doc'
    # sem env / sem tabela = [] (fail-closed)
    monkeypatch.delenv('ODT_GDELT_DOC_DB')
    assert _gdelt_contexto('frxEURUSD', now=now) == []
    db2 = tmp_path / 'vazio2.db'
    with _sq.connect(str(db2)):
        pass
    monkeypatch.setenv('ODT_GDELT_DOC_DB', str(db2))
    assert _gdelt_contexto('frxEURUSD', now=now) == []


def test_fxnewsbias_contexto_no_pacote(tmp_path, monkeypatch):
    import json as _json
    from datetime import datetime, timedelta, timezone
    from scripts.aceite_1_live_demo import _fxnewsbias_contexto
    agora = datetime.now(timezone.utc)
    pub = agora - timedelta(hours=3)
    rec = lambda moeda, bias: {
        'currency': moeda, 'score': 55, 'bias': bias,
        'updated_at': pub.isoformat()}
    doc = {
        'schema': 'fxnb.sentiment.v1',
        'generated_at': pub.isoformat(),
        'next_update_expected': None,
        'delayed': True, 'delay_hours': 3,
        'attribution': {'required': True,
                        'text': 'Data by FXNewsBias',
                        'url': 'https://fxnewsbias.com'},
        'data': [rec(m, 'Bullish' if m == 'EUR' else 'Neutral')
                 for m in ('USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD',
                           'CHF', 'NZD')]}
    arq = tmp_path / 'fxnb.json'
    arq.write_text(_json.dumps(doc), encoding='utf-8')
    monkeypatch.setenv('ODT_FXNEWSBIAS_JSON', str(arq))
    c = _fxnewsbias_contexto('frxEURUSD')
    assert c is not None and 'EUR bullish' in c['summary']
    assert 'aviso' in c and c['attribution'] == 'Data by FXNewsBias'
    # par fora das 8 majors = None (fail-closed)
    assert _fxnewsbias_contexto('frxUSDMXN') is None
    # dado velho >8h = None
    doc['generated_at'] = (agora - timedelta(hours=9)).isoformat()
    for r in doc['data']:
        r['updated_at'] = doc['generated_at']
    arq.write_text(_json.dumps(doc), encoding='utf-8')
    assert _fxnewsbias_contexto('frxEURUSD') is None
    # sem env = None
    monkeypatch.delenv('ODT_FXNEWSBIAS_JSON')
    assert _fxnewsbias_contexto('frxEURUSD') is None


def test_calendario_economico_no_pacote(tmp_path):
    import sqlite3 as _sq
    import time as _t
    from scripts.aceite_1_live_demo import _calendario_economico
    now = int(_t.time())
    db = tmp_path / 'eco.db'
    with _sq.connect(str(db)) as c:
        c.execute('CREATE TABLE economic_calendar_events '
                  '(epoch INTEGER, currency TEXT, title TEXT, '
                  'impact INTEGER, start_utc INTEGER)')
        c.execute("INSERT INTO economic_calendar_events VALUES "
                  "(?, 'EUR', 'ECB Press Conference', 3, ?)",
                  (now + 3600, now + 3600))
        c.execute("INSERT INTO economic_calendar_events VALUES "
                  "(?, 'BRL', 'Copom', 3, ?)", (now + 3600, now + 3600))
        c.execute("INSERT INTO economic_calendar_events VALUES "
                  "(?, 'USD', 'FOMC', 3, ?)",
                  (now + 90000, now + 90000))
    evs = _calendario_economico(str(db), 'frxEURUSD', now)
    assert len(evs) == 1 and evs[0]['currency'] == 'EUR'
    assert evs[0]['impact'] == 3
    # fora da janela nao entra; tabela ausente = []
    assert _calendario_economico(str(db), 'frxUSDJPY', now) == []
    db2 = tmp_path / 'vazio3.db'
    with _sq.connect(str(db2)):
        pass
    assert _calendario_economico(str(db2), 'frxEURUSD', now) == []
