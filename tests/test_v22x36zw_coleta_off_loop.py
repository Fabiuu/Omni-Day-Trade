"""v22x36zw (decisão registrada): trabalho de CPU/IO sincrono da fase de
coleta FORA do event loop (to_thread). No dry 621f9384 o loop travou
~7,6s na abertura da borda (CPU 32,8%) com os caches frios do
work_root novo: recalculo diario do estudo de base (pandas_ta sobre
5000 velas M15 + loop por linha) e leituras JSON de ~1-2MB por par.

Criterio do dono: o event loop segue batendo durante a coleta (o
trabalho bloqueante roda fora do loop)."""
import asyncio
import json
import math
import time
from types import SimpleNamespace

import pytest

import scripts.aceite_1_live_demo as a1
from scripts.aceite_1_live_demo import (
    _azathoth_hist_atualiza,
    _estudo_base_atualiza,
    _injeta_memoria_off_thread,
    _mapas_contexto_off_thread,
    _resumo_aprendizado_off_thread,
)

@pytest.fixture(autouse=True)
def _executor_default(monkeypatch):
    """v22x36zy: compute via executor default (threads, mesmo
    processo) para enxergar o compute mockado. O caminho de processo
    real e coberto em test_v22x36zy_prep_deadline.py."""
    monkeypatch.setattr(a1, '_executor_compute', lambda: None)


async def _conta_batidas(coro):
    """Conta quantas batidas de 10ms o loop executou enquanto `coro`
    roda. Medida LOGICA (sem limite de wall-clock, mesmo padrao do
    primeiro teste deste arquivo): se o trabalho bloqueante rodasse
    NO loop, o loop nao bateria (n ~= 0).
    T6 (#174): o lag maximo entre batidas (`_mede_lag`, limite 0,75s
    no CI) flakou (0,786s) por contencao de CPU no runner
    compartilhado — um unico beat atrasado reprova. A contagem de
    batidas e robusta a isso: o loop precisa ter batido varias vezes
    durante o trabalho, nao importa um atraso isolado."""
    batidas = {'n': 0}
    parado = asyncio.Event()

    async def beat():
        while not parado.is_set():
            await asyncio.sleep(0.01)
            batidas['n'] += 1

    task = asyncio.create_task(beat())
    try:
        resultado = await coro
    finally:
        parado.set()
        await task
    return batidas['n'], resultado


def _velas_m15(n=5000):
    return [SimpleNamespace(epoch=1700000000 + i * 900,
                            open=1.10 + math.sin(i / 50.0) * 0.002,
                            high=1.11 + math.sin(i / 50.0) * 0.002,
                            low=1.09 + math.sin(i / 50.0) * 0.002,
                            close=1.10 + math.sin(i / 50.0) * 0.002)
            for i in range(n)]


@pytest.mark.asyncio
async def test_estudo_base_recalculo_bloqueante_fora_do_loop(
        tmp_path, monkeypatch):
    """Cache frio + compute de 1,5s (simulando pandas_ta) NAO pode
    travar o loop; cache gravado e slot atualizado ao final."""
    monkeypatch.setenv('ODT_GRAFICO', '1')

    async def fake_m15(connect_fn, symbol):
        await asyncio.sleep(0)
        return _velas_m15(50)

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    import engine.data.base_study as bs
    chamadas = {'n': 0}
    # Medida LOGICA (sem limite de wall-clock): o compute bloqueante so e
    # liberado depois que o loop executou N batidas. Se o compute rodasse
    # NO loop, o loop nao bateria e o compute expiraria sem batidas.
    import threading
    batidas = {'n': 0, 'no_compute': None}
    liberado = threading.Event()
    BATIDAS_ALVO = 5

    def compute_lento(velas):
        chamadas['n'] += 1
        chamadas['thread'] = threading.current_thread()
        liberado.wait(timeout=30)  # bloco sincrono; loop precisa estar livre
        batidas['no_compute'] = batidas['n']
        return {(3, 'rsi_extreme'): {'rate': 0.6, 'n': 40}}

    monkeypatch.setattr(bs, 'compute_base_study', compute_lento)
    slot = {}
    parado = asyncio.Event()

    async def beat():
        while not parado.is_set():
            await asyncio.sleep(0.01)
            batidas['n'] += 1
            if batidas['n'] >= BATIDAS_ALVO:
                liberado.set()

    task = asyncio.create_task(beat())
    try:
        await _estudo_base_atualiza(
            slot, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
            utc_fn=lambda: '2026-11-25T06:00:00')
    finally:
        parado.set()
        await task
    assert chamadas['n'] == 1
    assert chamadas['thread'] is not threading.main_thread()
    assert batidas['no_compute'] >= BATIDAS_ALVO
    assert slot.get('symbol') == 'frxEURUSD'
    doc = json.loads((tmp_path / 'base-study' / 'frxEURUSD.json')
                     .read_text(encoding='utf-8'))
    assert doc['date'] == '2026-11-25'
    assert doc['study']['3|rsi_extreme']['rate'] == 0.6


@pytest.mark.asyncio
async def test_estudo_base_compute_real_5000_velas_lag(
        tmp_path, monkeypatch):
    """Compute REAL (pandas_ta, 5000 velas M15) fora do loop: o loop
    segue batendo mesmo com o trabalho pesado."""
    pytest.importorskip('pandas_ta')
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')

    async def fake_m15(connect_fn, symbol):
        await asyncio.sleep(0)
        return _velas_m15(5000)

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    slot = {}
    n_batidas, _ = await _conta_batidas(_estudo_base_atualiza(
        slot, 'frxAUDCAD', tmp_path, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T06:00:00'))
    # O compute REAL (pandas_ta) segura o GIL em trechos de Python, entao
    # o loop bate poucas vezes durante ele (3 em CI) — o limiar aqui e
    # >= 2 (o loop bateu, nao morreu o compute inteiro). Nos mocks (sleep
    # libera o GIL) o limiar e >= 5.
    assert n_batidas >= 2, 'loop travou durante o compute: %d batidas' % n_batidas
    assert (tmp_path / 'base-study' / 'frxAUDCAD.json').exists()


@pytest.mark.asyncio
async def test_azathoth_hist_gravacao_fora_do_loop(tmp_path, monkeypatch):
    """Cache frio do azathoth longo: coleta async + dumps/write de
    ~20k velas M1 fora do loop; o loop segue batendo."""
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')

    async def fake_m1(connect_fn, symbol, **kw):
        await asyncio.sleep(0)
        return [[1700000000 + i * 60, 1.1 + i * 1e-6]
                for i in range(20160)]

    monkeypatch.setattr(a1, '_m1_longo_coleta', fake_m1)
    slot = {}
    n_batidas, _ = await _conta_batidas(_azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T06:00:00'))
    # A gravacao e rapida (~20ms): 1 batida ja prova que o loop nao
    # morreu durante ela; o criterio forte (contagem) vale para os
    # trabalhos longos (1,5s) dos outros testes.
    assert n_batidas >= 1, 'loop travou durante a gravacao: %d batidas' % n_batidas
    doc = json.loads((tmp_path / 'azathoth-hist' / 'frxEURUSD.json')
                     .read_text(encoding='utf-8'))
    assert doc['date'] == '2026-11-25'
    assert len(doc['candles']) == 20160


@pytest.mark.asyncio
async def test_mapas_contexto_flags_off_nao_toca_disco(
        tmp_path, monkeypatch):
    """Flags OFF = {} sem chamar nenhuma leitura (legado
    byte-identico)."""
    def proibido(*a, **kw):
        raise AssertionError('leitura chamada com flags OFF')

    monkeypatch.setattr(a1, '_carrega_base_study', proibido)
    monkeypatch.setattr(a1, '_azathoth_returns_longo', proibido)
    out = await _mapas_contexto_off_thread(
        tmp_path, 'frxEURUSD', grafico_on=False, numerico_on=False)
    assert out == {}


@pytest.mark.asyncio
async def test_mapas_contexto_leitura_bloqueante_fora_do_loop(
        tmp_path, monkeypatch):
    """json.loads lento (1,5s) dos caches NAO trava o loop; mapas com
    o mesmo formato do caminho legado."""
    def carrega_lento(work_root, symbol):
        time.sleep(1.5)
        return {(3, 'adx_trend'): {'rate': 0.5}}

    def returns_lento(work_root, symbol):
        time.sleep(1.5)
        return [0.001] * 40

    monkeypatch.setattr(a1, '_carrega_base_study', carrega_lento)
    monkeypatch.setattr(a1, '_azathoth_returns_longo', returns_lento)
    n_batidas, out = await _conta_batidas(_mapas_contexto_off_thread(
        tmp_path, 'frxEURUSD', grafico_on=True, numerico_on=True))
    assert n_batidas >= 5, 'loop travou durante a leitura: %d batidas' % n_batidas
    assert out['base_study_map']['frxEURUSD'] == {
        (3, 'adx_trend'): {'rate': 0.5}}
    assert out['azathoth_returns_map']['frxEURUSD'] == [0.001] * 40


@pytest.mark.asyncio
async def test_injeta_memoria_off_thread_lag_e_contexto(
        tmp_path, monkeypatch):
    """Montagem da memoria (6 papeis, leituras JSON/DB) fora do loop;
    contexto mutado igual ao caminho legado."""
    def injeta_lento(contexts, work_root, symbol, *, extra_symbols=None):
        time.sleep(1.5)
        contexts.setdefault('kairo', {})['aprendizado_memoria'] = 'mem'

    monkeypatch.setattr(a1, '_injeta_memoria_aprendizado', injeta_lento)
    contexts = {}
    n_batidas, _ = await _conta_batidas(_injeta_memoria_off_thread(
        contexts, tmp_path, 'frxEURUSD', extra_symbols=['frxAUDCAD']))
    assert n_batidas >= 5, 'loop travou durante a injecao: %d batidas' % n_batidas
    assert contexts['kairo']['aprendizado_memoria'] == 'mem'


@pytest.mark.asyncio
async def test_resumo_aprendizado_off_thread_flag_e_lag(
        tmp_path, monkeypatch):
    """Flag OFF = None sem leitura; flag ON = resumo pre-computado
    fora do loop (leitura lenta nao trava)."""
    def proibido(*a, **kw):
        raise AssertionError('leitura chamada com flag OFF')

    monkeypatch.setattr(a1, '_resumo_resultados_memoria', proibido)
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    assert await _resumo_aprendizado_off_thread(
        tmp_path, 'frxEURUSD') is None

    def resumo_lento(work_root, symbol, *, extra_symbols=None):
        time.sleep(1.5)
        return {'symbol': symbol, 'agents': {}, 'similar': []}

    monkeypatch.setattr(a1, '_resumo_resultados_memoria', resumo_lento)
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    n_batidas, resumo = await _conta_batidas(_resumo_aprendizado_off_thread(
        tmp_path, 'frxEURUSD', extra_symbols=None))
    assert n_batidas >= 5, 'loop travou durante o resumo: %d batidas' % n_batidas
    assert resumo['symbol'] == 'frxEURUSD'


@pytest.mark.asyncio
async def test_estudo_base_cache_do_dia_nao_recalcula(
        tmp_path, monkeypatch):
    """Cache do dia presente: leitura fora do loop, SEM nova coleta
    nem compute (comportamento legado preservado)."""
    monkeypatch.setenv('ODT_GRAFICO', '1')
    pasta = tmp_path / 'base-study'
    pasta.mkdir()
    (pasta / 'frxEURUSD.json').write_text(json.dumps(
        {'date': '2026-11-25',
         'study': {'3|rsi_extreme': {'rate': 0.55}}}),
        encoding='utf-8')

    async def coleta_proibida(connect_fn, symbol):
        raise AssertionError('coleta chamada com cache do dia valido')

    monkeypatch.setattr(a1, '_m15_coleta', coleta_proibida)
    slot = {}
    await _estudo_base_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T06:00:00')
    assert slot.get('symbol') == 'frxEURUSD'
