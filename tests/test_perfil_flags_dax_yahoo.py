"""Perfil de fabrica tudo ON (5 flags) e DAX via chart publico.

Stooq (^dax) responde desafio JS; o fallback gratuito sem chave do
DAX e o chart publico do Yahoo (^GDAXI, mesmo indice). Sem dado de
nenhuma fonte o DAX fica fora e a saude mostra FALHA (fail-closed).
"""
import datetime as dt
import json
import pathlib
import time

import engine.data.stooq_fng as sf

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FLAGS = ('ODT_SELETOR_SOMBRA', 'ODT_GATE_SOMBRA', 'ODT_WARMING_UP_ESTADO',
         'ODT_BACKUP_LOGS', 'ODT_NEWS_BOOT_DIAG')


def test_cinco_flags_ligadas_no_perfil_de_fabrica():
    src = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
        encoding='utf-8')
    bloco = src[src.index('_PERFIL_ENV_FIXA = {'):]
    bloco = bloco[:bloco.index('\n}\n')]
    for flag in FLAGS:
        assert "'%s': '1'" % flag in bloco, flag


def _yahoo_json(vals):
    hoje = dt.datetime.now(dt.timezone.utc).replace(
        hour=12, minute=0, second=0, microsecond=0)
    stamps = [int((hoje - dt.timedelta(days=len(vals) - 1 - i)).timestamp())
              for i in range(len(vals))]
    return json.dumps({'chart': {'result': [{
        'timestamp': stamps,
        'indicators': {'quote': [{'close': vals}]}}]}}).encode()


def test_dax_cai_para_yahoo_quando_stooq_falha(tmp_path):
    urls = []

    def fetch(url):
        urls.append(url)
        from urllib.parse import urlparse
        if urlparse(url).hostname == 'query1.finance.yahoo.com':
            return _yahoo_json([24000, 24100, 24200, 24300, 24400, 25000])
        return None

    rows = sf.serie_diaria(tmp_path, 'DAX', agora=time.time(),
                           fetch_fn=fetch)
    assert rows and rows[-1][1] == 25000
    assert any('%5EGDAXI' in u for u in urls)
    vies = sf.stooq_indices_vies(tmp_path, agora=time.time(),
                                 fetch_fn=fetch)
    assert vies.get('DAX') == 1


def test_dax_sem_nenhuma_fonte_fica_fora(tmp_path):
    vies = sf.stooq_indices_vies(tmp_path, agora=time.time(),
                                 fetch_fn=lambda url: None)
    assert 'DAX' not in vies
