"""Saude do DXY ao vivo (pares do feed): so marca em memoria; o texto de
contexto devolvido nao muda."""
import types

import pytest

from engine.data import saude_fontes as sf
import scripts.aceite_1_live_demo as ac

PARES = ('frxEURUSD', 'frxUSDJPY', 'frxGBPUSD', 'frxUSDCAD', 'frxUSDCHF')


@pytest.fixture(autouse=True)
def _limpa():
    sf._MARCAS.clear()
    yield
    sf._MARCAS.clear()


def _feeds(t0, n=200, idade=1.0, so=None):
    out = {}
    for s in (so or PARES):
        out[s] = types.SimpleNamespace(
            ticks=[(t0 - n + i, 1.0 + i * 1e-6) for i in range(n)],
            server_offset_s=0.0)
    return out


def test_com_pares_frescos_marca_ok_e_texto_inalterado():
    t0 = 1_000_000.0
    r = ac._junta_dxy('base', _feeds(t0), t0 - 1)
    assert r.startswith('base | DXY aprox')
    assert sf._MARCAS['dxy']['n_ok'] == 1


def test_par_ausente_marca_erro_e_texto_inalterado():
    t0 = 1_000_000.0
    r = ac._junta_dxy('base', _feeds(t0, so=PARES[:4]), t0)
    assert r == 'base'
    assert sf._MARCAS['dxy']['erro'] == 'par_ausente'


def test_pares_velhos_marca_erro_e_texto_inalterado():
    t0 = 1_000_000.0
    r = ac._junta_dxy('base', _feeds(t0), t0 + 500)
    assert r == 'base'
    assert sf._MARCAS['dxy']['erro'] == 'sem_pares_frescos'


def test_escritor_quebrado_nao_muda_o_texto(monkeypatch):
    monkeypatch.setattr(sf, 'marca', lambda *a, **k: 1 / 0)
    t0 = 1_000_000.0
    assert ac._junta_dxy('base', _feeds(t0), t0 - 1).startswith('base | DXY')
