"""Votacao LLM multi-par em paralelo (item 1): simultaneidade por
tempo, 1 por par, par ocupado pulado, erro/timeout isolados, ordem
do ranking preservada, teto de concorrencia (nao de posicoes) e
cancelamento propagando."""
import asyncio
import time

import pytest

from engine.application.votacao_paralela_borda import votar_top_n


def test_votacao_paralela_cabe_na_janela_da_borda():
    async def votar(sym):
        await asyncio.sleep(0.2)
        return {'symbol': sym, 'direction': 'CALL'}

    t0 = time.monotonic()
    out = asyncio.run(votar_top_n(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'], votar))
    dt = time.monotonic() - t0
    # sequencial levaria >= 0.6s; paralelo cabe bem abaixo
    assert dt < 0.45
    assert list(out) == ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']
    assert out['frxGBPUSD'] == (
        'ok', {'symbol': 'frxGBPUSD', 'direction': 'CALL'})


def test_ordem_do_ranking_preservada_com_fim_fora_de_ordem():
    atrasos = {'frxEURUSD': 0.15, 'frxGBPUSD': 0.05, 'frxUSDJPY': 0.0}

    async def votar(sym):
        await asyncio.sleep(atrasos[sym])
        return sym

    out = asyncio.run(votar_top_n(list(atrasos), votar))
    assert list(out) == ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']


def test_um_por_par_e_ocupado_pulado():
    vistos = []

    async def votar(sym):
        vistos.append(sym)
        return 1

    out = asyncio.run(votar_top_n(
        ['frxEURUSD', 'frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'],
        votar, ocupados={'frxGBPUSD'}))
    assert sorted(vistos) == ['frxEURUSD', 'frxUSDJPY']
    assert list(out) == ['frxEURUSD', 'frxUSDJPY']


def test_erro_isolado_por_par():
    async def votar(sym):
        if sym == 'frxEURUSD':
            raise RuntimeError('falha')
        return 'ok'

    out = asyncio.run(votar_top_n(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'], votar))
    assert out['frxEURUSD'][0] == 'erro'
    assert isinstance(out['frxEURUSD'][1], RuntimeError)
    assert out['frxGBPUSD'] == ('ok', 'ok')
    assert out['frxUSDJPY'] == ('ok', 'ok')


def test_timeout_por_par_isolado():
    async def votar(sym):
        if sym == 'frxEURUSD':
            await asyncio.sleep(1.0)
        return 'ok'

    t0 = time.monotonic()
    out = asyncio.run(votar_top_n(
        ['frxEURUSD', 'frxGBPUSD'], votar, timeout_s=0.1))
    dt = time.monotonic() - t0
    assert out['frxEURUSD'] == ('timeout', None)
    assert out['frxGBPUSD'] == ('ok', 'ok')
    assert dt < 0.5  # nao esperou o par pendurado


def test_limite_e_teto_de_concorrencia_nao_de_posicoes():
    ativos = 0
    pico = 0

    async def votar(sym):
        nonlocal ativos, pico
        ativos += 1
        pico = max(pico, ativos)
        await asyncio.sleep(0.05)
        ativos -= 1
        return sym

    fila = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxAUDUSD',
            'frxUSDCAD', 'frxUSDCHF']
    out = asyncio.run(votar_top_n(fila, votar, max_concorrencia=2))
    assert len(out) == 6  # sem teto global: fila inteira votada
    assert pico <= 2
    assert pico == 2  # concorrencia de fato, nao sequencial disfarcado
    out2 = asyncio.run(votar_top_n(fila, votar, limite=3))
    assert list(out2) == fila[:3]


def test_cancelamento_propaga_para_todas():
    cancelados = []

    async def votar(sym):
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelados.append(sym)
            raise
        return sym

    async def cenario():
        task = asyncio.ensure_future(votar_top_n(
            ['frxEURUSD', 'frxGBPUSD'], votar))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cenario())
    assert sorted(cancelados) == ['frxEURUSD', 'frxGBPUSD']
