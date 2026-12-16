"""Coleta paralela top-N da borda (item 1): simultaneidade, 1 por par,
par ocupado pulado, erro isolado, ordem do ranking preservada."""
import asyncio
import time

from engine.application.coleta_paralela_borda import coletar_top_n


def test_coleta_paralela_cabe_na_janela_da_borda():
    async def coletar(sym):
        await asyncio.sleep(0.2)
        return sym.upper()

    t0 = time.monotonic()
    out = asyncio.run(coletar_top_n(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'], coletar))
    dt = time.monotonic() - t0
    # sequencial levaria >= 0.6s; paralelo cabe bem abaixo
    assert dt < 0.45
    assert list(out) == ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']
    assert out['frxGBPUSD'] == ('ok', 'FRXGBPUSD')


def test_um_por_par_e_ocupado_pulado():
    vistos = []

    async def coletar(sym):
        vistos.append(sym)
        return 1

    out = asyncio.run(coletar_top_n(
        ['frxEURUSD', 'frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'],
        coletar, ocupados={'frxGBPUSD'}))
    assert sorted(vistos) == ['frxEURUSD', 'frxUSDJPY']
    assert list(out) == ['frxEURUSD', 'frxUSDJPY']


def test_erro_e_timeout_isolados_por_par():
    async def coletar(sym):
        if sym == 'frxEURUSD':
            raise RuntimeError('falha')
        if sym == 'frxGBPUSD':
            raise asyncio.TimeoutError()
        return 'ok'

    out = asyncio.run(coletar_top_n(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'], coletar))
    assert out['frxEURUSD'][0] == 'erro'
    assert out['frxGBPUSD'] == ('timeout', None)
    assert out['frxUSDJPY'] == ('ok', 'ok')


def test_limite_e_teto_de_concorrencia_nao_de_posicoes():
    ativos = 0
    pico = 0

    async def coletar(sym):
        nonlocal ativos, pico
        ativos += 1
        pico = max(pico, ativos)
        await asyncio.sleep(0.05)
        ativos -= 1
        return sym

    fila = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxAUDUSD',
            'frxUSDCAD', 'frxUSDCHF']
    out = asyncio.run(coletar_top_n(fila, coletar, max_concorrencia=2))
    assert len(out) == 6  # sem teto global: fila inteira coletada
    assert pico <= 2
    out2 = asyncio.run(coletar_top_n(fila, coletar, limite=3))
    assert list(out2) == fila[:3]
