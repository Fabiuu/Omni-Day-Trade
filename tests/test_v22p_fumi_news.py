"""v22p: injecao do pacote de noticias forex (NewsRuntime, so leitura) no
contexto do runner do aceite 1. Offline: SQLite de fixture, sem rede."""
import hashlib
import os
import sqlite3

import pytest

import scripts.aceite_1_live_demo as runner

NOW = 1_800_000_000


def _db(tmp_path, rows=()):
    path = tmp_path / 'news.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,'
                 'published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,'
                 'PRIMARY KEY(source,link))')
    conn.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)', rows)
    conn.commit()
    conn.close()
    return path


def _item(now=NOW):
    return ('federal_reserve', 'https://exemplo.test/fomc', 'FOMC mantém juros',
            now - 1200, now - 600, 'Federal Reserve')


def test_injeta_pacote_real(tmp_path, monkeypatch):
    path = _db(tmp_path, [_item()])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    contexts = {}
    pkt = runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW)
    assert pkt is not None
    assert pkt['status'] == 'available'
    assert pkt['news_items'], 'pacote sem itens'
    assert contexts['analyst_news']['forex_news_packet'] is pkt


def test_sem_env_legado_intocado(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_FOREX_NEWS_DB', raising=False)
    contexts = {'analyst_news': {'outro': 1}}
    assert runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW) is None
    assert contexts == {'analyst_news': {'outro': 1}}


def test_db_ausente_sem_injecao(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(tmp_path / 'nao-existe.db'))
    contexts = {}
    assert runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW) is None
    assert 'analyst_news' not in contexts


def test_db_sem_itens_sem_injecao(tmp_path, monkeypatch):
    path = _db(tmp_path)
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    contexts = {}
    assert runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW) is None
    assert 'analyst_news' not in contexts


def test_item_velho_sem_injecao(tmp_path, monkeypatch):
    velho = ('federal_reserve', 'https://exemplo.test/velho', 'antigo',
             NOW - 8 * 3600, NOW - 7 * 3600, 'Federal Reserve')
    path = _db(tmp_path, [velho])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    contexts = {}
    assert runner._injeta_noticias_forex(contexts, 'frxEURUSD', NOW) is None
    assert 'analyst_news' not in contexts


def test_db_aberto_somente_leitura(tmp_path, monkeypatch):
    path = _db(tmp_path, [_item()])
    antes = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    runner._injeta_noticias_forex({}, 'frxEURUSD', NOW)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == antes
    assert not (tmp_path / 'news.db-wal').exists()
    assert not (tmp_path / 'news.db-shm').exists()


def test_simbolo_sintetico_sem_injecao(tmp_path, monkeypatch):
    path = _db(tmp_path, [_item()])
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(path))
    contexts = {}
    assert runner._injeta_noticias_forex(contexts, 'R_100', NOW) is None
    assert 'analyst_news' not in contexts
