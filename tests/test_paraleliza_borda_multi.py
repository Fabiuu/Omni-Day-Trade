"""Paralelizacao coleta/votacao multi-par da borda.

Campo: coleta sequencial 20-32s/par, so 3-5 de 25 votavam por borda
e 1 intent/borda. Causa: pre-coleta limitada a 3 pares (a onda de
votacao so cobre pre-coletados), concorrencia de votacao 3 e sonda
de payout com teto de 5/borda. Correcao sem afrouxar criterio de
entrada (quorum/confianca/gates intactos): pre-coleta da fila
inteira no multi, concorrencia 8 em coleta e votacao, sonda sem
teto de 5 no multi. Estes testes provam multiplos pares votando e
comprando na mesma borda.
"""
import asyncio
import pathlib

import pytest

from engine.application.coleta_paralela_borda import (
    CONCORRENCIA_COLETA_BORDA, CONCORRENCIA_VOTACAO_BORDA, coletar_top_n,
    limite_pre_coleta)
from engine.application.dispatch_multi_ciclo import executar_borda_async
from engine.application.votacao_paralela_borda import votar_top_n

PARES = ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxAUDUSD',
         'frxUSDCAD', 'frxUSDCHF', 'frxNZDUSD', 'frxEURGBP',
         'frxEURJPY', 'frxGBPJPY']


def test_limite_pre_coleta_multi_cobre_fila_inteira():
    assert limite_pre_coleta(True, 25) == 25
    assert limite_pre_coleta(True, 0) == 0
    assert limite_pre_coleta(False, 25) == 3
    assert limite_pre_coleta(False, 2) == 2


def test_concorrencias_da_borda_acima_do_legado():
    assert CONCORRENCIA_COLETA_BORDA >= 8
    # Bug 25: onda unica com concorrencia 6 + rate de arranque.
    assert CONCORRENCIA_VOTACAO_BORDA == 13


@pytest.mark.asyncio
async def test_coleta_paralela_pico_de_concorrencia():
    ativos = 0
    pico = 0

    async def coletar(sym):
        nonlocal ativos, pico
        ativos += 1
        pico = max(pico, ativos)
        await asyncio.sleep(0.02)
        ativos -= 1
        return sym

    r = await coletar_top_n(
        PARES, coletar, max_concorrencia=CONCORRENCIA_COLETA_BORDA)
    assert [s for s, (st, _v) in r.items() if st == 'ok'] == PARES
    assert pico >= 8


@pytest.mark.asyncio
async def test_votacao_paralela_dez_pares_mesma_onda():
    ativos = 0
    pico = 0

    async def votar(sym):
        nonlocal ativos, pico
        ativos += 1
        pico = max(pico, ativos)
        await asyncio.sleep(0.02)
        ativos -= 1
        return ('continue', sym)

    r = await votar_top_n(
        PARES, votar, max_concorrencia=CONCORRENCIA_VOTACAO_BORDA)
    assert [s for s, (st, _v) in r.items() if st == 'ok'] == PARES
    assert pico >= 4


@pytest.mark.asyncio
async def test_multiplos_pares_compram_mesma_borda_sem_afrouxar():
    # Candidatos ja votados/aprovados (quorum/confianca a montante
    # intactos): sem limite de entradas, os 7 compram na mesma borda,
    # inclusive direcao oposta no mesmo par e perna repetida.
    cands = [
        {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.80},
        {'symbol': 'frxUSDJPY', 'direction': 'CALL', 'confianca': 0.79},
        {'symbol': 'frxAUDCAD', 'direction': 'PUT', 'confianca': 0.78},
        {'symbol': 'frxGBPCHF', 'direction': 'CALL', 'confianca': 0.77},
        {'symbol': 'frxNZDJPY', 'direction': 'PUT', 'confianca': 0.76},
        {'symbol': 'frxEURCHF', 'direction': 'PUT', 'confianca': 0.75},
        {'symbol': 'frxEURUSD', 'direction': 'PUT', 'confianca': 0.74},
    ]
    aplicadas = []

    async def aplicar(r):
        aplicadas.append(r['symbol'])

    out = await executar_borda_async(
        cands, [], cycle_id='borda3b:1', calibrada=True,
        gate=lambda: None, aplicar=aplicar)
    assert len(aplicadas) == 7
    assert len(out['execucao']['executadas']) == len(aplicadas)
    assert 'frxEURUSD' in aplicadas
    assert aplicadas.count('frxEURUSD') == 2


def test_runner_sem_teto_de_tres_na_pre_coleta_multi():
    src = pathlib.Path('scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert 'len(_pre_syms) >= 3' not in src
    assert 'limite_pre_coleta(' in src
    assert 'CONCORRENCIA_COLETA_BORDA' in src
    assert 'CONCORRENCIA_VOTACAO_BORDA' in src
    assert "gate_reason='onda_votacao_paralela'" in src
    assert "gate_reason='pre_coleta_paralela'" in src


def test_onda_unica_sem_cap_de_tamanho():
    # Bug 25: onda UNICA (fila inteira), concorrencia+rate limitam a
    # simultaneidade e o deadline global cancela a cauda. Cap de
    # tamanho gerava ondas em serie somando tetos (ciclo de 105s).
    src = pathlib.Path('scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert '_teto_onda = min(_restam' not in src
    assert 'RATE_ARRANQUE_VOTACAO_S' in src
    assert 'deadline_mono=(' in src
