"""v22x36zx (decisão registrada): pre-aquecimento OBRIGATORIO dos caches
diarios de aprendizado (base-study + azathoth-hist) no boot e na
virada do dia GMT, tudo fora do event loop (compute em to_thread via
v22x36zw). Criterio do dono: event loop responsivo durante o warm-up.
Fixes #123 (ordem 15:00:42): prova LOGICA no lugar de cronometro -
timing nao se resolve com tolerancia."""
import asyncio
import json
import threading
import time

import pytest

import scripts.aceite_1_live_demo as a1
from scripts.aceite_1_live_demo import _caches_aprendizado_warmup


@pytest.fixture(autouse=True)
def _executor_default(monkeypatch):
    """v22x36zy: compute via executor default (threads, mesmo
    processo) para enxergar o compute mockado. O caminho de processo
    real e coberto em test_v22x36zy_prep_deadline.py."""
    monkeypatch.setattr(a1, '_executor_compute', lambda: None)


def _liga_flags(monkeypatch):
    monkeypatch.setenv('ODT_GRAFICO', '1')
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')


def _fakes_coleta(monkeypatch, chamadas):
    async def fake_m15(connect_fn, symbol):
        chamadas.append(('m15', symbol))
        await asyncio.sleep(0)
        return [object()] * 8

    async def fake_m1(connect_fn, symbol, **kw):
        chamadas.append(('m1', symbol))
        await asyncio.sleep(0)
        return [[1700000000 + i * 60, 1.1] for i in range(100)]

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    monkeypatch.setattr(a1, '_m1_longo_coleta', fake_m1)


@pytest.mark.asyncio
async def test_warmup_compute_bloqueante_fora_do_loop(
        tmp_path, monkeypatch):
    """Fixes #123 (ordem 15:00:42): prova LOGICA, sem cronometro.
    O compute (simulando pandas_ta) fica PRESO num threading.Event:
    (1) ele roda em thread != da do loop (executor), e (2) ENQUANTO
    ele bloqueia, o loop executa um tick completo (acorda do sleep,
    marca a prova e so entao libera o compute). Se o compute rodasse
    no loop, o tick nunca aconteceria e o teste travava/falhava.
    Warm-up de 3 pares; caches gravados ao final."""
    _liga_flags(monkeypatch)
    chamadas = []
    _fakes_coleta(monkeypatch, chamadas)
    import engine.data.base_study as bs

    loop_ident = threading.get_ident()
    iniciado = threading.Event()
    libera = threading.Event()
    terminou = threading.Event()
    threads_compute = []
    tick_com_compute_preso = []

    def compute_travado(velas):
        threads_compute.append(threading.get_ident())
        if not iniciado.is_set():
            iniciado.set()
            # Teto de seguranca p/ NUNCA pendurar o CI; se estourar,
            # o par fica frio e as provas de cache abaixo falham.
            libera.wait(timeout=120)
        terminou.set()
        return {(3, 'rsi_extreme'): {'rate': 0.6, 'n': 40}}

    monkeypatch.setattr(bs, 'compute_base_study', compute_travado)
    pares = ['frxEURUSD', 'frxAUDCAD', 'frxUSDJPY']

    async def tick_do_loop():
        # Espera o compute COMECAR (e ficar preso no Event)...
        while not iniciado.is_set():
            await asyncio.sleep(0.001)
        # ...e so chega aqui se o loop respondeu ENQUANTO o compute
        # bloqueava: ordem logica, nao tempo. O compute TEM que estar
        # preso neste instante (trava extra do dono 15:03:17):
        assert not terminou.is_set(), 'compute terminou antes do tick do loop'
        tick_com_compute_preso.append(True)
        libera.set()

    await asyncio.gather(
        _caches_aprendizado_warmup(
            tmp_path, pares, monotonic=time.monotonic,
            utc_fn=lambda: '2026-11-25T09:00:00'),
        tick_do_loop())
    assert tick_com_compute_preso == [True]
    assert threads_compute, 'compute nao rodou'
    assert all(t != loop_ident for t in threads_compute)
    for par in pares:
        doc = json.loads((tmp_path / 'base-study' / (par + '.json'))
                         .read_text(encoding='utf-8'))
        assert doc['date'] == '2026-11-25'
        doc_az = json.loads(
            (tmp_path / 'azathoth-hist' / (par + '.json'))
            .read_text(encoding='utf-8'))
        assert doc_az['date'] == '2026-11-25'
        assert len(doc_az['candles']) == 100
    assert [c for c in chamadas if c[0] == 'm15'] == [
        ('m15', p) for p in pares]
    assert [c for c in chamadas if c[0] == 'm1'] == [
        ('m1', p) for p in pares]


@pytest.mark.asyncio
async def test_warmup_falha_de_um_par_nao_afeta_os_demais(
        tmp_path, monkeypatch):
    """Excecao num par = aquele par frio; os demais seguem
    (fail-closed individual; NUNCA levanta)."""
    _liga_flags(monkeypatch)
    chamadas = []
    _fakes_coleta(monkeypatch, chamadas)

    estudo_original = a1._estudo_base_atualiza

    async def estudo_falhando(slot, symbol, work_root, **kw):
        if symbol == 'frxAUDCAD':
            raise RuntimeError('falha simulada')
        await estudo_original(slot, symbol, work_root, **kw)

    monkeypatch.setattr(a1, '_estudo_base_atualiza', estudo_falhando)
    import engine.data.base_study as bs
    monkeypatch.setattr(bs, 'compute_base_study',
                        lambda velas: {(3, 'adx_trend'): {'rate': 0.5}})
    pares = ['frxEURUSD', 'frxAUDCAD', 'frxUSDJPY']
    await _caches_aprendizado_warmup(
        tmp_path, pares, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00')
    assert (tmp_path / 'base-study' / 'frxEURUSD.json').exists()
    assert not (tmp_path / 'base-study' / 'frxAUDCAD.json').exists()
    assert (tmp_path / 'base-study' / 'frxUSDJPY.json').exists()
    # par que falhou sai inteiro do `try` (continue) - azathoth dele
    # tambem fica frio; os demais pares seguem completos.
    assert not (tmp_path / 'azathoth-hist' / 'frxAUDCAD.json').exists()
    assert (tmp_path / 'azathoth-hist' / 'frxUSDJPY.json').exists()


@pytest.mark.asyncio
async def test_warmup_stop_flag_interrompe(tmp_path, monkeypatch):
    """stop_flag setado = warm-up sai sem processar nenhum par
    (cooperacao com ENCERRAR)."""
    _liga_flags(monkeypatch)
    chamadas = []
    _fakes_coleta(monkeypatch, chamadas)
    await _caches_aprendizado_warmup(
        tmp_path, ['frxEURUSD', 'frxAUDCAD'], monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00',
        stop_flag={'stop': True})
    assert chamadas == []


@pytest.mark.asyncio
async def test_warmup_flags_off_noop(tmp_path, monkeypatch):
    """Flags OFF = no-op completo: nenhuma coleta, nenhum arquivo
    (legado byte-identico)."""
    monkeypatch.delenv('ODT_GRAFICO', raising=False)
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)

    async def coleta_proibida(connect_fn, symbol, **kw):
        raise AssertionError('coleta chamada com flags OFF')

    monkeypatch.setattr(a1, '_m15_coleta', coleta_proibida)
    monkeypatch.setattr(a1, '_m1_longo_coleta', coleta_proibida)
    await _caches_aprendizado_warmup(
        tmp_path, ['frxEURUSD', 'frxAUDCAD'], monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00')
    assert not (tmp_path / 'base-study').exists()
    assert not (tmp_path / 'azathoth-hist').exists()


@pytest.mark.asyncio
async def test_warmup_cache_do_dia_pula_recalculo(tmp_path, monkeypatch):
    """Com cache do dia valido o warm-up NAO recalcula nem recoleta
    (idempotente: boot + virada no mesmo dia nao repetem trabalho)."""
    _liga_flags(monkeypatch)
    pasta = tmp_path / 'base-study'
    pasta_az = tmp_path / 'azathoth-hist'
    pasta.mkdir()
    pasta_az.mkdir()
    (pasta / 'frxEURUSD.json').write_text(json.dumps(
        {'date': '2026-11-25',
         'study': {'3|rsi_extreme': {'rate': 0.55}}}),
        encoding='utf-8')
    (pasta_az / 'frxEURUSD.json').write_text(json.dumps(
        {'date': '2026-11-25',
         'candles': [[1700000000 + i * 60, 1.1] for i in range(50)]}),
        encoding='utf-8')

    async def coleta_proibida(connect_fn, symbol, **kw):
        raise AssertionError('recoleta com cache do dia valido')

    monkeypatch.setattr(a1, '_m15_coleta', coleta_proibida)
    monkeypatch.setattr(a1, '_m1_longo_coleta', coleta_proibida)
    await _caches_aprendizado_warmup(
        tmp_path, ['frxEURUSD'], monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00')
    doc = json.loads((pasta / 'frxEURUSD.json')
                     .read_text(encoding='utf-8'))
    assert doc['study']['3|rsi_extreme']['rate'] == 0.55
