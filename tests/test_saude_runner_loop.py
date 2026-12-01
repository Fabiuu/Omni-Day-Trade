"""Tarefa periodica de saude do runner (feed derivado do ultimo tick, descarga
de payout/llm), fora do ciclo de decisao."""
import asyncio
import json
import types

import pytest

from engine.data import saude_fontes as sf
import scripts.aceite_1_live_demo as ac


@pytest.fixture(autouse=True)
def _limpa():
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()
    yield
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()


def _roda(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _loop_uma_volta(tmp_path, feeds, mono=1000.0):
    stop = {}

    async def sleep(_):
        stop['stop'] = True
    _roda(ac._saude_runner_loop(tmp_path, feeds, stop,
                                monotonic=lambda: mono, sleep=sleep))


def test_feed_com_tick_recente_vira_ok_no_arquivo(tmp_path):
    feeds = {'frxEURUSD': types.SimpleNamespace(last_mono=990.0)}
    _loop_uma_volta(tmp_path, feeds)
    doc = json.loads((tmp_path / 'saude-fontes' / 'saude_fontes.json').read_text())
    assert 'ultimo_ok' in doc['feed']


def test_feed_parado_nao_marca_ok(tmp_path):
    feeds = {'frxEURUSD': types.SimpleNamespace(last_mono=100.0)}
    _loop_uma_volta(tmp_path, feeds)
    assert not (tmp_path / 'saude-fontes' / 'saude_fontes.json').exists()


def test_descarrega_que_lanca_nao_derruba_a_tarefa(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('x')
    monkeypatch.setattr(sf, 'descarrega', boom)
    feeds = {'a': types.SimpleNamespace(last_mono=999.0)}
    _loop_uma_volta(tmp_path, feeds)  # nao levanta


def test_desligado_por_env(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SAUDE_RUNNER', '0')
    feeds = {'a': types.SimpleNamespace(last_mono=999.0)}
    stop = {}
    _roda(ac._saude_runner_loop(tmp_path, feeds, stop, monotonic=lambda: 1000.0))
    assert not (tmp_path / 'saude-fontes').exists()


def test_marca_payout_helper_nunca_levanta(monkeypatch):
    monkeypatch.setattr(sf, 'marca', lambda *a, **k: 1 / 0)
    ac._saude_marca('payout', True, None, 0.1)
