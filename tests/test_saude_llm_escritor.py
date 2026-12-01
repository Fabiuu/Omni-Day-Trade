"""Saude da fonte llm: marca em memoria dentro do cliente, sem disco, e a falha
da chamada aparece no painel apos a descarga periodica."""
import asyncio

import pytest

from engine.agents.llm import HttpLlmClient
from engine.data import saude_fontes as sf


class _C:
    modo = 'ok'

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, *a, **k):
        class _R:
            status_code = 200

            def raise_for_status(s):
                if _C.modo == 'erro':
                    raise RuntimeError('http 500')

            def json(s):
                return {'model': 'm', 'choices': [{'message': {'content': '{"a":1}'}}]}
        return _R()


@pytest.fixture(autouse=True)
def _limpa(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, 'AsyncClient', _C)
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()
    yield
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()
    _C.modo = 'ok'


def _cli():
    return HttpLlmClient(provider='groq', api_key='k', base_url='http://x/y')


def test_chamada_ok_marca_em_memoria_sem_disco(tmp_path):
    assert asyncio.run(_cli().complete('s', 'u', 'm')) == '{"a":1}'
    m = sf._MARCAS['llm']
    assert m['n_ok'] == 1 and 'lat_s' in m
    assert not (tmp_path / 'saude-fontes').exists()


def test_falha_da_chamada_aparece_no_painel(tmp_path):
    _C.modo = 'erro'
    with pytest.raises(RuntimeError):
        asyncio.run(_cli().complete('s', 'u2', 'm'))
    sf.descarrega(tmp_path, mono=0.0)
    p = sf.painel_saude(tmp_path)
    assert p['fontes']['llm']['estado'] == 'FALHA'
    assert p['fontes']['llm']['erro'] == 'RuntimeError'


def test_escritor_quebrado_nao_muda_o_resultado(monkeypatch):
    monkeypatch.setattr(sf, 'marca', lambda *a, **k: 1 / 0)
    assert asyncio.run(_cli().complete('s', 'u3', 'm')) == '{"a":1}'
