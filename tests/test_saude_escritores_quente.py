"""Escritores de saude do caminho quente (feed, payout, llm): memoria + descarga
periodica. Prova: gravacao no maximo 1x/min, excecao do escritor nao muda o
resultado, fonte falhando aparece como ATENCAO/FALHA no painel."""
import json
import threading
import time

import pytest

from engine.data import saude_fontes as sf


@pytest.fixture(autouse=True)
def _limpa():
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()
    yield
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()


def _doc(wr):
    return json.loads((wr / 'saude-fontes' / 'saude_fontes.json').read_text())


def test_marca_nao_toca_disco(tmp_path):
    sf.marca('feed', True)
    assert not (tmp_path / 'saude-fontes').exists()


def test_descarrega_no_maximo_1x_por_minuto_por_fonte(tmp_path):
    sf.marca('feed', True, agora=1000.0)
    assert sf.descarrega(tmp_path, mono=0.0) == ['feed']
    sf.marca('feed', True, agora=1010.0)
    assert sf.descarrega(tmp_path, mono=30.0) == []
    assert _doc(tmp_path)['feed']['ultimo_ok'] == 1000.0
    assert sf.descarrega(tmp_path, mono=61.0) == ['feed']
    assert _doc(tmp_path)['feed']['ultimo_ok'] == 1010.0
    assert _doc(tmp_path)['feed']['n_ok'] == 2


def test_observa_mede_latencia_e_reLevanta(tmp_path):
    with sf.observa('llm'):
        pass
    assert sf._MARCAS['llm']['n_ok'] == 1
    with pytest.raises(ValueError):
        with sf.observa('llm'):
            raise ValueError('x')
    assert sf._MARCAS['llm']['erro'] == 'ValueError'


def test_cancelamento_nao_conta_como_erro():
    import asyncio
    with pytest.raises(asyncio.CancelledError):
        with sf.observa('llm'):
            raise asyncio.CancelledError()
    assert 'erro_t' not in sf._MARCAS.get('llm', {})


def test_escritor_que_lanca_nao_muda_resultado(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('disco cheio')
    monkeypatch.setattr(sf, '_atualiza', boom)
    class Quebrado(dict):
        def setdefault(self, *a):
            raise RuntimeError('memoria')
    monkeypatch.setattr(sf, '_MARCAS', Quebrado())  # marca() quebra por dentro
    def ciclo():
        sf.marca('feed', True)
        with sf.observa('payout'):
            return 42
    assert ciclo() == 42
    assert sf.registra(tmp_path, 'feed', True) is False
    assert sf.descarrega(tmp_path) == []


def test_fonte_falhando_aparece_no_painel(tmp_path):
    t0 = 1_000_000.0
    sf.registra(tmp_path, 'llm', True, agora=t0)
    p = sf.painel_saude(tmp_path, agora=t0 + 60)
    assert p['fontes']['llm']['estado'] == 'OK'
    sf.marca('llm', False, 'HTTPStatusError', agora=t0 + 120)
    sf.descarrega(tmp_path, mono=0.0)
    p = sf.painel_saude(tmp_path, agora=t0 + 130)
    assert p['fontes']['llm']['estado'] == 'ATENCAO'
    p = sf.painel_saude(tmp_path, agora=t0 + 2000)
    assert p['fontes']['llm']['estado'] == 'FALHA'
    assert any('llm' in a for a in p['alertas'])


def test_escrita_concorrente_nao_perde_fonte(tmp_path):
    def w(nome):
        for i in range(15):
            sf.registra(tmp_path, nome, True, agora=1000.0 + i)
    ts = [threading.Thread(target=w, args=(n,))
          for n in ('feed', 'payout', 'llm', 'news')]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(_doc(tmp_path)) >= {'feed', 'payout', 'llm', 'news'}
