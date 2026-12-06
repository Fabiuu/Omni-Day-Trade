"""v22x37a (decisão registrada): warm-up dos caches de aprendizado PARALELO
(max_paralelo>1) - o boot nao segura mais a borda (dry 9883762b:
~7min37s sequencial para 25 pares). Fail-closed por par e stop-coop
preservados; default max_paralelo=1 segue sequencial byte-identico
(coberto em test_v22x36zx_warmup_caches.py)."""
import asyncio
import json
import threading
import time

import pytest

import scripts.aceite_1_live_demo as a1
from scripts.aceite_1_live_demo import _caches_aprendizado_warmup


@pytest.fixture(autouse=True)
def _executor_default(monkeypatch):
    """Compute via executor default (threads), como no zx."""
    monkeypatch.setattr(a1, '_executor_compute', lambda: None)


def _liga_flags(monkeypatch):
    monkeypatch.setenv('ODT_GRAFICO', '1')
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')


def _fakes_coleta(monkeypatch):
    async def fake_m15(connect_fn, symbol):
        await asyncio.sleep(0)
        return [object()] * 8

    async def fake_m1(connect_fn, symbol, **kw):
        await asyncio.sleep(0)
        return [[1700000000 + i * 60, 1.1] for i in range(100)]

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    monkeypatch.setattr(a1, '_m1_longo_coleta', fake_m1)


@pytest.mark.asyncio
async def test_warmup_paralelo_mais_rapido_e_completo(
        tmp_path, monkeypatch):
    """8 pares com compute sincrono de 1,5s/par: com teto 4 os 4 slots
    rodam juntos (~2 rodadas) e TODOS os caches sao gravados
    (fail-closed individual preservado).
    T6 (#173): o paralelismo e provado por CONCORRENCIA MAXIMA
    (deterministico), nao por wall-clock — o limite `duracao < 9.0`
    flakou em CI (9,085s) por contencao de CPU no runner
    compartilhado, nao por regressao do warm-up."""
    _liga_flags(monkeypatch)
    _fakes_coleta(monkeypatch)
    import engine.data.base_study as bs

    conc = {'atual': 0, 'max': 0}
    trava = threading.Lock()

    def compute_lento(velas):
        with trava:
            conc['atual'] += 1
            conc['max'] = max(conc['max'], conc['atual'])
        try:
            time.sleep(1.5)
            return {(3, 'rsi_extreme'): {'rate': 0.6, 'n': 40}}
        finally:
            with trava:
                conc['atual'] -= 1

    monkeypatch.setattr(bs, 'compute_base_study', compute_lento)
    pares = ['frxPAR%d' % i for i in range(8)]
    await _caches_aprendizado_warmup(
        tmp_path, pares, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00', max_paralelo=4)
    # teto 4 honrado: os 4 slots chegam a rodar juntos (sequencial
    # daria max 1); 8 pares em 2 rodadas, sem wall-clock.
    assert conc['max'] == 4, 'paralelo nao usou o teto: max=%d' % conc['max']
    for par in pares:
        doc = json.loads((tmp_path / 'base-study' / (par + '.json'))
                         .read_text(encoding='utf-8'))
        assert doc['date'] == '2026-11-25'
        doc_az = json.loads(
            (tmp_path / 'azathoth-hist' / (par + '.json'))
            .read_text(encoding='utf-8'))
        assert doc_az['date'] == '2026-11-25'


@pytest.mark.asyncio
async def test_warmup_paralelo_stop_flag_interrompe(
        tmp_path, monkeypatch):
    """stop_flag ligado antes do warm-up = NENHUM par aquecido e
    retorno imediato (cooperacao com o ENCERRAR preservada)."""
    _liga_flags(monkeypatch)
    _fakes_coleta(monkeypatch)
    pares = ['frxPAR%d' % i for i in range(8)]
    await _caches_aprendizado_warmup(
        tmp_path, pares, monotonic=time.monotonic,
        utc_fn=lambda: '2026-11-25T09:00:00', max_paralelo=4,
        stop_flag={'stop': True})
    assert not (tmp_path / 'base-study').exists()
