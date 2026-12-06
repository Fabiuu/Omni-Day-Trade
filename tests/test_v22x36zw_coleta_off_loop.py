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
import threading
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
    roda, e o maior gap entre batidas (incluindo do inicio ate a
    1a batida). Medida LOGICA (sem limite de wall-clock, mesmo padrao
    do primeiro teste deste arquivo): se o trabalho bloqueante rodasse
    NO loop, o loop nao bateria (n ~= 0) e o gap ate a 1a batida seria
    ~a duracao do bloco.
    T6 (#174): o lag maximo entre batidas (`_mede_lag`, limite 0,75s
    no CI) flakou (0,786s) por contencao de CPU no runner
    compartilhado — um unico beat atrasado reprova. A contagem de
    batidas e robusta a isso: o loop precisa ter batido varias vezes
    durante o trabalho, nao importa um atraso isolado. O gap maximo
    (limite folgado, menor que o bloco que protege) e a 2a prova
    contra o trabalho voltar para o loop: com o bloco de 1,5s no
    loop, o gap fica ~1,5s e falha.
    Retorna (n_batidas, gap_max_s, resultado)."""
    batidas = {'n': 0, 'tempos': [time.monotonic()]}
    parado = asyncio.Event()

    async def beat():
        while not parado.is_set():
            await asyncio.sleep(0.01)
            batidas['n'] += 1
            batidas['tempos'].append(time.monotonic())

    task = asyncio.create_task(beat())
    try:
        resultado = await coro
    finally:
        parado.set()
        await task
    tempos = batidas['tempos']
    gap_max = max((b - a for a, b in zip(tempos, tempos[1:])),
                  default=0.0)
    return batidas['n'], gap_max, resultado


# T6 (revisao do Quest na #192): gap maximo permitido nas provas de
# 1,5s — menor que o bloco que protege (se o trabalho rodar no loop,
# o gap fica ~1,5s e falha), folgado o bastante para nao flakar por
# contencao de CPU no runner compartilhado.
_GAP_MAX_S = 1.2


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
    segue batendo mesmo com o trabalho pesado. Prova DIRETA (revisao
    do Quest na #192): o wrapper registra a thread do compute real e
    o assert e que nao e a main thread — a contagem de batidas sozinha
    nao provava isso (algumas batidas antes do compute bastavam)."""
    pytest.importorskip('pandas_ta')
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')

    async def fake_m15(connect_fn, symbol):
        await asyncio.sleep(0)
        return _velas_m15(5000)

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    import engine.data.base_study as bs
    orig_compute = bs.compute_base_study
    threads_compute = []

    def compute_com_thread(velas):
        threads_compute.append(threading.current_thread())
        return orig_compute(velas)

    monkeypatch.setattr(bs, 'compute_base_study', compute_com_thread)
    slot = {}
    n_batidas, _, _ = await _conta_batidas(_estudo_base_atualiza(
        slot, 'frxAUDCAD', tmp_path, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T06:00:00'))
    # O compute REAL (pandas_ta) segura o GIL em trechos de Python, entao
    # o loop bate poucas vezes durante ele (3 em CI) — o limiar aqui e
    # >= 2 (o loop bateu, nao morreu o compute inteiro). Nos mocks (sleep
    # libera o GIL) o limiar e >= 5. A prova FORTE e a thread: o compute
    # rodou fora da main thread (no executor).
    assert threads_compute, 'compute real nao foi chamado'
    assert threads_compute[0] is not threading.main_thread(), (
        'compute real rodou NA main thread (no loop)')
    assert n_batidas >= 2, 'loop travou durante o compute: %d batidas' % n_batidas
    assert (tmp_path / 'base-study' / 'frxAUDCAD.json').exists()


@pytest.mark.asyncio
async def test_azathoth_hist_gravacao_fora_do_loop(tmp_path, monkeypatch):
    """Cache frio do azathoth longo: coleta async + dumps/write de
    ~20k velas M1 fora do loop; o loop segue batendo. Prova DIRETA
    (revisao do Quest na #192): o wrapper registra a thread da
    gravacao e o assert e que nao e a main thread — a contagem de
    batidas sozinha nao provava isso (a coleta fake e async, o loop
    bate durante ela mesmo com a gravacao no loop)."""
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')

    async def fake_m1(connect_fn, symbol, **kw):
        await asyncio.sleep(0)
        return [[1700000000 + i * 60, 1.1 + i * 1e-6]
                for i in range(20160)]

    monkeypatch.setattr(a1, '_m1_longo_coleta', fake_m1)
    orig_grava = a1._grava_azathoth_doc
    threads_grava = []

    def grava_com_thread(work_root, symbol, hoje, candles):
        threads_grava.append(threading.current_thread())
        return orig_grava(work_root, symbol, hoje, candles)

    monkeypatch.setattr(a1, '_grava_azathoth_doc', grava_com_thread)
    slot = {}
    n_batidas, _, _ = await _conta_batidas(_azathoth_hist_atualiza(
        slot, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T06:00:00'))
    # A gravacao e rapida (~20ms): 1 batida ja prova que o loop nao
    # morreu durante ela; o criterio forte (contagem) vale para os
    # trabalhos longos (1,5s) dos outros testes. A prova FORTE e a
    # thread: a gravacao rodou fora da main thread (no executor).
    assert threads_grava, 'gravacao do azathoth nao foi chamada'
    assert threads_grava[0] is not threading.main_thread(), (
        'gravacao do azathoth rodou NA main thread (no loop)')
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
    o mesmo formato do caminho legado. Prova DIRETA (revisao do Quest
    na #192): cada leitura lenta registra a thread e o assert e que
    nao e a main thread; o gap maximo (< 1,2s, menor que o bloco de
    1,5s) e a 2a prova contra o trabalho voltar para o loop."""
    threads_leitura = []

    def carrega_lento(work_root, symbol):
        threads_leitura.append(threading.current_thread())
        time.sleep(1.5)
        return {(3, 'adx_trend'): {'rate': 0.5}}

    def returns_lento(work_root, symbol):
        threads_leitura.append(threading.current_thread())
        time.sleep(1.5)
        return [0.001] * 40

    monkeypatch.setattr(a1, '_carrega_base_study', carrega_lento)
    monkeypatch.setattr(a1, '_azathoth_returns_longo', returns_lento)
    n_batidas, gap_max, out = await _conta_batidas(_mapas_contexto_off_thread(
        tmp_path, 'frxEURUSD', grafico_on=True, numerico_on=True))
    assert threads_leitura, 'nenhuma leitura lenta foi chamada'
    assert all(t is not threading.main_thread() for t in threads_leitura), (
        'leitura lenta rodou NA main thread (no loop)')
    assert gap_max < _GAP_MAX_S, 'loop travou na leitura: gap %.3fs' % gap_max
    assert n_batidas >= 5, 'loop travou durante a leitura: %d batidas' % n_batidas
    assert out['base_study_map']['frxEURUSD'] == {
        (3, 'adx_trend'): {'rate': 0.5}}
    assert out['azathoth_returns_map']['frxEURUSD'] == [0.001] * 40


@pytest.mark.asyncio
async def test_injeta_memoria_off_thread_lag_e_contexto(
        tmp_path, monkeypatch):
    """Montagem da memoria (6 papeis, leituras JSON/DB) fora do loop;
    contexto mutado igual ao caminho legado. Prova DIRETA (revisao do
    Quest na #192): a injecao lenta registra a thread e o assert e
    que nao e a main thread; o gap maximo (< 1,2s, menor que o bloco
    de 1,5s) e a 2a prova contra o trabalho voltar para o loop."""
    threads_injeta = []

    def injeta_lento(contexts, work_root, symbol, *, extra_symbols=None):
        threads_injeta.append(threading.current_thread())
        time.sleep(1.5)
        contexts.setdefault('kairo', {})['aprendizado_memoria'] = 'mem'

    monkeypatch.setattr(a1, '_injeta_memoria_aprendizado', injeta_lento)
    contexts = {}
    n_batidas, gap_max, _ = await _conta_batidas(_injeta_memoria_off_thread(
        contexts, tmp_path, 'frxEURUSD', extra_symbols=['frxAUDCAD']))
    assert threads_injeta, 'injecao lenta nao foi chamada'
    assert threads_injeta[0] is not threading.main_thread(), (
        'injecao lenta rodou NA main thread (no loop)')
    assert gap_max < _GAP_MAX_S, 'loop travou na injecao: gap %.3fs' % gap_max
    assert n_batidas >= 5, 'loop travou durante a injecao: %d batidas' % n_batidas
    assert contexts['kairo']['aprendizado_memoria'] == 'mem'


@pytest.mark.asyncio
async def test_resumo_aprendizado_off_thread_flag_e_lag(
        tmp_path, monkeypatch):
    """Flag OFF = None sem leitura; flag ON = resumo pre-computado
    fora do loop (leitura lenta nao trava). Prova DIRETA (revisao do
    Quest na #192): o resumo lento registra a thread e o assert e que
    nao e a main thread; o gap maximo (< 1,2s, menor que o bloco de
    1,5s) e a 2a prova contra o trabalho voltar para o loop."""
    def proibido(*a, **kw):
        raise AssertionError('leitura chamada com flag OFF')

    monkeypatch.setattr(a1, '_resumo_resultados_memoria', proibido)
    monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    assert await _resumo_aprendizado_off_thread(
        tmp_path, 'frxEURUSD') is None

    threads_resumo = []

    def resumo_lento(work_root, symbol, *, extra_symbols=None):
        threads_resumo.append(threading.current_thread())
        time.sleep(1.5)
        return {'symbol': symbol, 'agents': {}, 'similar': []}

    monkeypatch.setattr(a1, '_resumo_resultados_memoria', resumo_lento)
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    n_batidas, gap_max, resumo = await _conta_batidas(_resumo_aprendizado_off_thread(
        tmp_path, 'frxEURUSD', extra_symbols=None))
    assert threads_resumo, 'resumo lento nao foi chamado'
    assert threads_resumo[0] is not threading.main_thread(), (
        'resumo lento rodou NA main thread (no loop)')
    assert gap_max < _GAP_MAX_S, 'loop travou no resumo: gap %.3fs' % gap_max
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
