"""Passo do GDELT Doc no servico de noticias (opt-in, um limitador, saude)."""
import asyncio
import logging

import pytest

from engine.data import saude_fontes
from scripts import news_runtime_service as svc

LOG = logging.getLogger('teste_gdelt_doc_passo')


async def _sem_espera(_s):
    return None


def _roda(tmp_path, monkeypatch, fake, *, ligado=True, work_root=True):
    if ligado:
        monkeypatch.setenv('ODT_GDELT_DOC_FETCH', '1')
    else:
        monkeypatch.delenv('ODT_GDELT_DOC_FETCH', raising=False)
    monkeypatch.setenv('ODT_GDELT_DOC_DB', str(tmp_path / 'g.sqlite'))
    import engine.data.gdelt_doc as gd
    monkeypatch.setattr(gd, 'run_doc_cycle', fake)
    wr = tmp_path if work_root else None
    return asyncio.run(svc._gdelt_doc_passo(
        tmp_path / 'news', LOG, lambda: 1_800_000_000.0,
        sleep=_sem_espera, work_root=wr))


def _estado(tmp_path):
    return saude_fontes.avalia(tmp_path, ('gdelt_doc',),
                               agora=1_800_000_010.0)['gdelt_doc']['estado']


def test_desligado_por_padrao_nao_chama_nada(tmp_path, monkeypatch):
    chamou = []

    async def fake(*a, **k):
        chamou.append(1)
    assert _roda(tmp_path, monkeypatch, fake, ligado=False) == 'desligado'
    assert chamou == []
    assert _estado(tmp_path) == 'SEM_REGISTRO'


def test_ok_registra_saude_ok(tmp_path, monkeypatch):
    async def fake(db, **k):
        return {'results': [{'status': 'ok'}]}
    assert _roda(tmp_path, monkeypatch, fake) == 'ok'
    assert _estado(tmp_path) == 'OK'


def test_status_vazio_ou_falho_vira_atencao(tmp_path, monkeypatch):
    async def fake(db, **k):
        return {'results': [{'status': 'timeout'}]}
    assert _roda(tmp_path, monkeypatch, fake) == 'falha'
    av = saude_fontes.avalia(tmp_path, ('gdelt_doc',), agora=1_800_000_010.0)
    assert av['gdelt_doc']['estado'] == 'FALHA'
    assert av['gdelt_doc']['erro'] == 'status_timeout'


def test_excecao_nunca_levanta(tmp_path, monkeypatch):
    async def fake(db, **k):
        raise RuntimeError('boom')
    assert _roda(tmp_path, monkeypatch, fake) == 'erro'


def test_sem_work_root_nao_grava_saude(tmp_path, monkeypatch):
    async def fake(db, **k):
        return {'results': [{'status': 'ok'}]}
    assert _roda(tmp_path, monkeypatch, fake, work_root=False) == 'ok'
    assert not (tmp_path / 'saude-fontes').exists()


def test_fxnewsbias_saude_vai_para_o_work_root_que_o_painel_le(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_FXNEWSBIAS_FETCH', '1')
    from engine.data import fxnewsbias_fetch
    visto = {}

    def fake_ciclo(pasta, work_root, **k):
        visto['pasta'], visto['work_root'] = pasta, work_root
        return 'ok'
    monkeypatch.setattr(fxnewsbias_fetch, 'ciclo', fake_ciclo)
    asyncio.run(svc._fxnewsbias_passo(
        tmp_path / 'news', LOG, lambda: 1.0, work_root=tmp_path))
    assert visto['work_root'] == tmp_path and visto['pasta'] == tmp_path / 'news'
    visto.clear()
    asyncio.run(svc._fxnewsbias_passo(tmp_path / 'news', LOG, lambda: 1.0))
    assert visto['work_root'] == visto['pasta']  # legado sem work_root


def test_serve_passa_work_root_pai_de_news_runtime():
    import inspect
    src = inspect.getsource(svc._serve)
    assert "_raiz.name == 'news-runtime'" in src and 'work_root=_wr' in src
