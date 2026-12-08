"""Item 8: borda de 1 contrato = caminho LEGADO (executar_em_fases nunca
chamado, aplicar sem o 2o argumento); N>1 com em_fases = caminho em fases;
sem em_fases = legado mesmo com N>1."""
import time

import pytest

import engine.application.borda_fases as bf
from engine.application.dispatch_multi_ciclo import executar_borda_async

A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}


def _cfg(fechadas):
    async def _sleep(d):
        import asyncio
        await asyncio.sleep(d)
    return dict(utc=time.time, sleep=_sleep, entry_s=time.time() + 0.05,
                fechar_pendentes=lambda f: fechadas.append(True))


@pytest.mark.asyncio
async def test_um_contrato_nao_chama_executar_em_fases(monkeypatch):
    async def proibido(*a, **k):
        raise AssertionError('executar_em_fases chamado com 1 contrato')
    monkeypatch.setattr(bf, 'executar_em_fases', proibido)
    aplicadas, fechadas = [], []

    async def aplicar(r):  # 1 argumento: se vier fase, TypeError
        aplicadas.append(r['proposal_id'])
    out = await executar_borda_async(
        [A], [], cycle_id='c1', calibrada=True, gate=lambda: None,
        aplicar=aplicar, em_fases=_cfg(fechadas))
    assert aplicadas == ['c1:frxEURUSD']
    assert fechadas == []
    assert len(out['execucao']['executadas']) == 1


@pytest.mark.asyncio
async def test_sem_em_fases_n3_segue_legado_serial(monkeypatch):
    async def proibido(*a, **k):
        raise AssertionError('executar_em_fases chamado sem em_fases')
    monkeypatch.setattr(bf, 'executar_em_fases', proibido)
    aplicadas = []

    async def aplicar(r):
        aplicadas.append(r['proposal_id'])
    out = await executar_borda_async(
        [A, B, T], [], cycle_id='c1', calibrada=True, gate=lambda: None,
        aplicar=aplicar)
    assert aplicadas == ['c1:frxEURUSD', 'c1:frxGBPUSD', 'c1:frxEURGBP']
    assert out['execucao']['bloqueadas'] == []


@pytest.mark.asyncio
async def test_n3_com_em_fases_passa_fase_e_fecha_pendentes():
    vistos, fechadas = [], []

    async def aplicar(r, fase):
        vistos.append((r['proposal_id'], fase['idx'], fase['fases'].n))
    out = await executar_borda_async(
        [A, B, T], [], cycle_id='c1', calibrada=True, gate=lambda: None,
        aplicar=aplicar, em_fases=_cfg(fechadas))
    assert sorted(vistos) == [('c1:frxEURGBP', 2, 3), ('c1:frxEURUSD', 0, 3),
                              ('c1:frxGBPUSD', 1, 3)]
    assert fechadas == [True]
    assert len(out['execucao']['executadas']) == 3
