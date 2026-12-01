"""Saude da fonte news a partir do estado da rodada do servico de noticias."""
import pytest

from engine.data import saude_fontes as sf
from scripts import news_runtime_service as svc


def test_alguma_fonte_ok_marca_ok(tmp_path):
    svc._news_saude_passo({'a': {'status': 'latched_http_500'},
                           'b': {'status': 'ok'}}, tmp_path, lambda: 1000.0)
    assert sf.avalia(tmp_path, ['news'], agora=1060.0)['news']['estado'] == 'OK'


def test_todas_falhando_aparece_como_falha(tmp_path):
    svc._news_saude_passo({'a': {'status': 'latched_http_500'}}, tmp_path,
                          lambda: 1000.0)
    r = sf.painel_saude(tmp_path, agora=1060.0)['fontes']['news']
    assert r['estado'] == 'FALHA' and 'latched_http_500' in r['erro']


def test_ok_antigo_depois_falha_vira_atencao(tmp_path):
    svc._news_saude_passo({'a': {'status': 'ok'}}, tmp_path, lambda: 1000.0)
    svc._news_saude_passo({'a': {'status': 'latched_x'}}, tmp_path,
                          lambda: 1100.0)
    assert sf.avalia(tmp_path, ['news'], agora=1200.0)['news']['estado'] == 'ATENCAO'


def test_sem_work_root_ou_estado_ruim_nao_levanta(tmp_path):
    svc._news_saude_passo({'a': {'status': 'ok'}}, None, lambda: 1.0)
    svc._news_saude_passo(None, tmp_path, lambda: 1.0)
    svc._news_saude_passo({'a': 5}, tmp_path, lambda: 1.0)
    svc._news_saude_passo({'a': {'status': 'ok'}}, tmp_path, None)
