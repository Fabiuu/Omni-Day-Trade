# v22w (Driver 23:42, repro 3a04d5df): endurecimento do
# _classifica_ausencia_news e alinhamento do check_news_fresh ao
# contrato de abstencao aprovado (o dono/assistente; decisão registrada
# pre-aprova mudanca que acompanha a regra abstain).
# Caso 1: fetched_at FUTURO nao e coleta viva -> news_stale.
# Caso 2: coleta viva sem materia <=6h -> runner abstem E o checker
#         devolve RC0 'no_fresh_news' (antes RC1 'news_stale').
# Caso 3: erro HTTP real apos fetch <1h tira o available (veto por
#         fonte via status JSON do NewsRuntime).
import json
import sqlite3

import scripts.aceite_1_live_demo as runner
from scripts import check_news_fresh

NOW = 1_800_000_000


def _db(tmp_path, rows):
    path = tmp_path / 'news.sqlite'
    c = sqlite3.connect(str(path))
    c.execute('CREATE TABLE source_items(source TEXT, link TEXT,'
              ' title TEXT, published_epoch INTEGER, fetched_at INTEGER,'
              ' attribution TEXT)')
    c.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)', rows)
    c.commit()
    c.close()
    return path


def _status(tmp_path, sources):
    path = tmp_path / 'news_runtime_status.json'
    path.write_text(json.dumps({'sources': sources}), encoding='utf-8')
    return path


def _row(src, fetched, published=None):
    return (src, 'https://x/1', 't',
            fetched - 7200 if published is None else published, fetched,
            'attr')


def test_caso1_fetch_futuro_e_falha_real(tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW + 999999)])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert runner._classifica_ausencia_news('frxEURUSD', NOW) == 'news_stale'


def test_caso3_erro_http_depois_de_fetch_recente_tira_available(
        tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60)])
    _status(tmp_path, {'federal_reserve': {'http_status': 500,
                                           'status': 'latched_HttpError'}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert runner._classifica_ausencia_news('frxEURUSD', NOW) == 'news_stale'


def test_coleta_viva_200_abstem(tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60)])
    _status(tmp_path, {'federal_reserve': {'http_status': 200,
                                           'status': 'ok'}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert (runner._classifica_ausencia_news('frxEURUSD', NOW)
            == 'no_fresh_news')


def test_coleta_viva_304_abstem(tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('ecb', NOW - 60)])
    _status(tmp_path, {'ecb': {'http_status': 304, 'status': 'ok'}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert (runner._classifica_ausencia_news('frxEURUSD', NOW)
            == 'no_fresh_news')


def test_status_ausente_preserva_comportamento_anterior(
        tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60)])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert (runner._classifica_ausencia_news('frxEURUSD', NOW)
            == 'no_fresh_news')


def test_fonte_viva_compensa_irma_com_erro_http(tmp_path, monkeypatch):
    # Veto POR FONTE: ecb vivo (200) com fed em 500 -> abstencao vale.
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60),
                          _row('ecb', NOW - 60)])
    _status(tmp_path, {'federal_reserve': {'http_status': 500},
                       'ecb': {'http_status': 200}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    assert (runner._classifica_ausencia_news('frxEURUSD', NOW)
            == 'no_fresh_news')


def test_status_override_env(tmp_path, monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60)])
    (tmp_path / 'sub').mkdir(exist_ok=True)
    outro = _status(tmp_path / 'sub', {'federal_reserve':
                                       {'http_status': 503}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    monkeypatch.setenv('ODT_FOREX_NEWS_STATUS', str(outro))
    assert runner._classifica_ausencia_news('frxEURUSD', NOW) == 'news_stale'


def test_caso2_checker_alinhado_a_abstencao(tmp_path, capsys):
    # fetch recente + publicacao antiga: RC0 no_fresh_news (era RC1).
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 7 * 3600)])
    rc = check_news_fresh.main(['--db', str(path)], now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['status'] == 'no_fresh_news'


def test_checker_falha_real_segue_rc1(tmp_path, capsys):
    # fetch velho (>1h) e publicacao antiga: falha real -> RC1.
    path = _db(tmp_path, [_row('federal_reserve', NOW - 7200,
                               published=NOW - 8 * 3600)])
    rc = check_news_fresh.main(['--db', str(path)], now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['reason'] == 'news_stale'


def test_checker_fetch_futuro_nao_e_vivo(tmp_path, capsys):
    path = _db(tmp_path, [_row('federal_reserve', NOW + 999999,
                               published=NOW - 7200)])
    rc = check_news_fresh.main(['--db', str(path)], now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['reason'] == 'news_stale'


def test_checker_erro_http_depois_de_fetch_recente_e_rc1(tmp_path, capsys):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 7 * 3600)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 500}})
    rc = check_news_fresh.main(['--db', str(path), '--status', str(st)],
                               now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['reason'] == 'news_stale'


# v22w2 (Driver 00:07 item 2): falha real de coleta da indisponivel
# MESMO com cache fresco - o veto HTTP vale tambem no caminho fresco
# do checker (_fresh) e na injecao do runner (_injeta_noticias_forex).

def test_checker_publicacao_fresca_com_http_500_e_rc1(tmp_path, capsys):
    # Repro do Driver: publicacao fresca + status 500 da fonte que a
    # forneceu - ANTES _fresh devolvia 'fresh' RC0; agora RC1.
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 60)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 500}})
    rc = check_news_fresh.main(['--db', str(path), '--status', str(st)],
                               now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out['reason'] == 'news_stale'


def test_checker_publicacao_fresca_com_http_200_segue_rc0(tmp_path, capsys):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 60)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 200}})
    rc = check_news_fresh.main(['--db', str(path), '--status', str(st)],
                               now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['status'] == 'fresh'


def test_checker_fonte_irma_viva_compensa_500(tmp_path, capsys):
    # Veto POR FONTE: ecb fresca e viva abre o check mesmo com
    # federal_reserve em 500.
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 60),
                          _row('ecb', NOW - 60, published=NOW - 60)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 500},
                            'ecb': {'http_status': 200}})
    rc = check_news_fresh.main(['--db', str(path), '--status', str(st)],
                               now=lambda: NOW)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['status'] == 'fresh'


def test_runner_nao_injeta_cache_fresco_com_falha_real(tmp_path,
                                                       monkeypatch):
    # Runner: pacote fresco no DB + ultima coleta 500 = NUNCA injeta;
    # o Fumi fica unavailable com o motivo exato no classificador.
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 60)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 500}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    monkeypatch.setenv('ODT_FOREX_NEWS_STATUS', str(st))
    contexts = {}
    assert runner._injeta_noticias_forex(contexts, 'frxEURUSD',
                                         NOW) is None
    assert contexts == {}
    assert runner._classifica_ausencia_news('frxEURUSD',
                                            NOW) == 'news_stale'


def test_runner_injeta_cache_fresco_com_coleta_viva(tmp_path,
                                                    monkeypatch):
    path = _db(tmp_path, [_row('federal_reserve', NOW - 60,
                               published=NOW - 60)])
    st = _status(tmp_path, {'federal_reserve': {'http_status': 200}})
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    monkeypatch.setenv('ODT_FOREX_NEWS_STATUS', str(st))
    contexts = {}
    pkt = runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW)
    assert pkt is not None
    assert (contexts['analyst_news']['forex_news_packet']
            ['status'] == 'available')
