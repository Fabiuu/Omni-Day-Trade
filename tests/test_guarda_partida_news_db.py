"""Guarda de partida das noticias: ERRO alto e duravel se o banco de
noticias falta ou o arquivo nao existe; nunca derruba o spawn."""
import logging
import sqlite3
import subprocess
from pathlib import Path

from scripts.launcher_demo_continuo import guarda_news_db, _spawn_default
from tests.test_launcher_demo_continuo import _cfg


def test_env_ausente_e_arquivo_inexistente_dao_erro(tmp_path):
    assert 'ausente' in guarda_news_db({})
    assert 'nao existe' in guarda_news_db(
        {'ODT_FOREX_NEWS_DB': str(tmp_path / 'x.sqlite')})


def test_arquivo_existente_passa(tmp_path):
    f = tmp_path / 'n.sqlite'
    sqlite3.connect(str(f)).close()
    assert guarda_news_db({'ODT_FOREX_NEWS_DB': str(f)}) is None


def test_spawn_loga_erro_grava_arquivo_e_segue(tmp_path, caplog):
    cfg = _cfg(tmp_path)
    chamou = []

    def run_falso(argv, **kw):
        chamou.append(1)
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)
    with caplog.at_level(logging.ERROR, logger='launcher'):
        _spawn_default(cfg, 900031, run=run_falso)
    assert chamou == [1]
    assert any('ERRO news' in r.getMessage() for r in caplog.records)
    arqs = list((Path(cfg.work_root) / 'episodios').glob('*.alerta-news.txt'))
    assert arqs and 'ERRO news' in arqs[0].read_text(encoding='utf-8')
