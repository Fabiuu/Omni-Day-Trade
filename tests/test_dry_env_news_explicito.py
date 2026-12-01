"""Pacote 6: o wrapper do DRY aceita --news-db/--news-status e repassa ao cfg
do launcher; o work-root de teste fica separado do root de noticias."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import dry_env_efetivo as de  # noqa: E402

BASE = {'PATH': os.environ.get('PATH', ''), 'ODT_CFG_PIN': 'x'}


def test_sem_opcoes_o_launcher_deriva_de_work_root_como_antes(tmp_path):
    env = de.env_do_launcher(ROOT, tmp_path, dict(BASE))
    esperado = str(tmp_path / 'news-runtime' / 'news' / 'news.sqlite')
    assert env.get('ODT_FOREX_NEWS_DB') == esperado


def test_news_db_e_status_explicitos_vencem_a_derivacao(tmp_path):
    work = tmp_path / 'work-teste'
    news = tmp_path / 'news-real' / 'news'
    db = str(news / 'news.sqlite')
    st = str(news / 'news_runtime_status.json')
    env = de.env_do_launcher(ROOT, work, dict(BASE), news_db=db,
                             news_status=st)
    assert env['ODT_FOREX_NEWS_DB'] == db
    assert env['ODT_FOREX_NEWS_STATUS'] == st
    assert 'work-teste' not in env['ODT_FOREX_NEWS_DB']


def test_cli_expoe_as_duas_opcoes():
    src = (ROOT / 'scripts' / 'dry_env_efetivo.py').read_text(
        encoding='utf-8')
    assert "'--news-db'" in src and "'--news-status'" in src
    assert 'news_db=a.news_db, news_status=a.news_status' in src


def test_news_dentro_do_work_root_de_teste_e_recusado(tmp_path):
    work = tmp_path / 'w'
    with pytest.raises(SystemExit) as e:
        de.valida_news_fora_do_work_root(work, str(work / 'news.sqlite'), '')
    assert 'NEWS_DENTRO_DO_WORK_ROOT_DE_TESTE' in str(e.value)
    de.valida_news_fora_do_work_root(work, str(tmp_path / 'n' / 'n.sqlite'),
                                     str(tmp_path / 'n' / 's.json'))
    de.valida_news_fora_do_work_root(work, '', '')
