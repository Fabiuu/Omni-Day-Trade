"""v22x36zy (decisão registrada): preparo de cache na borda com TETO
(asyncio.wait_for) e compute pesado (pandas_ta, segura o GIL) em
PROCESSO via ProcessPoolExecutor (spawn), nao to_thread.

Contexto: dry 3a7c1ddb (borda 06:43:30, cache frio) - a cadeia de
preparo ficou muda >4min sem produzir nada e sem deadline, e o exit
levou ~55s. Criterios do dono: (1) compute em processo; (2) coleta
com wait_for no prazo da borda, abandonando o resultado atrasado;
(3) lag do event loop < 0,5s mesmo com compute travado."""
import asyncio
import json
import math
import time
from types import SimpleNamespace

import pytest

import engine.data.base_study as bs
import scripts.aceite_1_live_demo as a1
from scripts.aceite_1_live_demo import (
    _compute_estudo_em_processo, _estudo_base_atualiza,
    _grava_base_study_doc, _prep_cache_com_preco_teto)

LAG_LIMITE_S = 0.5


async def _mede_lag(coro):
    """Roda `coro` medindo o maior intervalo entre beats de 50ms do
    loop (stall = CPU/IO sincrono no loop)."""
    gaps = []
    parado = asyncio.Event()

    async def beat():
        t = time.monotonic()
        while not parado.is_set():
            await asyncio.sleep(0.05)
            agora = time.monotonic()
            gaps.append(agora - t)
            t = agora

    task = asyncio.create_task(beat())
    try:
        resultado = await coro
    finally:
        parado.set()
        await task
    return (max(gaps) if gaps else 0.0), resultado


def _velas_m15(n=300):
    return [SimpleNamespace(epoch=1700000000 + i * 900,
                            open=1.10 + math.sin(i / 50.0) * 0.002,
                            high=1.11 + math.sin(i / 50.0) * 0.002,
                            low=1.09 + math.sin(i / 50.0) * 0.002,
                            close=1.10 + math.sin(i / 50.0) * 0.002)
            for i in range(n)]


class _Refusals:
    def __init__(self):
        self.razoes = []

    def record(self, reason=None, **_kw):
        self.razoes.append(reason)


@pytest.mark.asyncio
async def test_compute_real_em_processo_lag_e_resultado():
    """Compute REAL via pool de processos (spawn): resultado identico
    ao compute direto e lag do loop abaixo do criterio."""
    pytest.importorskip('pandas_ta')
    velas = _velas_m15(1500)
    direto = bs.compute_base_study(velas)
    lag, via_pool = await _mede_lag(
        _compute_estudo_em_processo(velas, timeout_s=30.0))
    assert lag < LAG_LIMITE_S
    assert via_pool == direto


@pytest.mark.asyncio
async def test_compute_travado_abandono_no_prazo(monkeypatch):
    """Compute TRAVADO: wait_for abandona no prazo e devolve None
    (fail-closed); o trabalho segue no fundo e e descartado."""
    import concurrent.futures as cf
    executor = cf.ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(a1, '_executor_compute', lambda: executor)

    def compute_travado(_velas):
        time.sleep(4.0)
        return {}

    monkeypatch.setattr(bs, 'compute_base_study', compute_travado)
    t0 = time.monotonic()
    lag, res = await _mede_lag(
        _compute_estudo_em_processo(_velas_m15(300), timeout_s=0.5))
    decorrido = time.monotonic() - t0
    assert res is None
    assert decorrido < 2.0
    assert lag < LAG_LIMITE_S
    executor.shutdown(wait=False)


@pytest.mark.asyncio
async def test_prep_deadline_fetch_travado_abandona(
        tmp_path, monkeypatch, capsys):
    """Borda com fetch travado: o preparo estoura o teto e ABANDONA -
    o par segue (priors neutros), cache nao gravado, lag ok, visivel
    no stdout (sem URL/segredo)."""
    monkeypatch.setenv('ODT_GRAFICO', '1')

    async def m15_travado(connect_fn, symbol):
        await asyncio.sleep(60.0)
        return _velas_m15(300)

    monkeypatch.setattr(a1, '_m15_coleta', m15_travado)
    refusals = _Refusals()
    slot = {}
    t0 = time.monotonic()
    lag, _ = await _mede_lag(_prep_cache_com_preco_teto(
        _estudo_base_atualiza(
            slot, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
            utc_fn=lambda: '2026-11-25T06:00:00'),
        teto_s=0.5, restante_s=80.0, etapa='estudo_base',
        symbol='frxEURUSD', refusals=refusals))
    decorrido = time.monotonic() - t0
    assert decorrido < 2.0
    assert lag < LAG_LIMITE_S
    assert 'cache_prep_deadline' in refusals.razoes
    assert not (tmp_path / 'base-study').exists()
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida['type'] == 'CACHE_PREP_DEADLINE'
    assert saida['etapa'] == 'estudo_base'
    assert saida['symbol'] == 'frxEURUSD'
    assert 'teto_s' in saida


@pytest.mark.asyncio
async def test_prep_deadline_compute_travado_abandona(
        tmp_path, monkeypatch):
    """Borda com compute travado: estoura o teto, ABANDONA, segue com
    priors neutros; cache anterior (se houvesse) preservado."""
    import concurrent.futures as cf
    monkeypatch.setenv('ODT_GRAFICO', '1')
    executor = cf.ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(a1, '_executor_compute', lambda: executor)

    def compute_travado(_velas):
        time.sleep(4.0)
        return {}

    monkeypatch.setattr(bs, 'compute_base_study', compute_travado)

    async def fake_m15(connect_fn, symbol):
        await asyncio.sleep(0)
        return _velas_m15(300)

    monkeypatch.setattr(a1, '_m15_coleta', fake_m15)
    refusals = _Refusals()
    t0 = time.monotonic()
    lag, _ = await _mede_lag(_prep_cache_com_preco_teto(
        _estudo_base_atualiza(
            {}, 'frxEURUSD', tmp_path, monotonic=time.monotonic,
            utc_fn=lambda: '2026-11-25T06:00:00'),
        teto_s=0.8, restante_s=80.0, etapa='estudo_base',
        symbol='frxEURUSD', refusals=refusals))
    decorrido = time.monotonic() - t0
    assert decorrido < 2.0
    assert lag < LAG_LIMITE_S
    assert 'cache_prep_deadline' in refusals.razoes
    assert not (tmp_path / 'base-study').exists()
    executor.shutdown(wait=False)


@pytest.mark.asyncio
async def test_prep_teto_respeita_restante_da_borda():
    """O teto efetivo e min(teto, max(1, restante)): perto do marco
    E-5s o preparo abandona mais cedo."""
    t0 = time.monotonic()
    await _prep_cache_com_preco_teto(
        asyncio.sleep(30.0), teto_s=10.0, restante_s=0.6,
        etapa='azathoth_hist', symbol='frxEURUSD')
    assert time.monotonic() - t0 < 2.0


@pytest.mark.asyncio
async def test_prep_cancelamento_propaga():
    """Cancelamento externo (stop) NUNCA vira deadline silencioso:
    CancelledError propaga."""
    with pytest.raises(asyncio.CancelledError):
        tarefa = asyncio.create_task(_prep_cache_com_preco_teto(
            asyncio.sleep(30.0), teto_s=10.0, restante_s=80.0,
            etapa='estudo_base', symbol='frxEURUSD'))
        await asyncio.sleep(0.05)
        tarefa.cancel()
        await tarefa


def test_grava_base_study_doc_conteudo(tmp_path):
    """Gravacao sincrona: mesmo formato legado {date, study{h|nome}}."""
    estudo = {(3, 'rsi_extreme'): {'rate': 0.6, 'n': 40}}
    _grava_base_study_doc(tmp_path, 'frxEURUSD', '2026-11-25', estudo)
    doc = json.loads((tmp_path / 'base-study' / 'frxEURUSD.json')
                     .read_text(encoding='utf-8'))
    assert doc == {'date': '2026-11-25',
                   'study': {'3|rsi_extreme': {'rate': 0.6, 'n': 40}}}


def test_pool_shutdown_nao_bloqueia():
    """Shutdown do pool (atexit): shutdown(wait=False,
    cancel_futures=True) nao espera trabalho em curso; o pool e
    recriado sob demanda."""
    pool = a1._pool_compute()
    pool.submit(time.sleep, 3.0)
    t0 = time.monotonic()
    a1._fecha_pool_compute()
    assert time.monotonic() - t0 < 1.0
    assert a1._POOL_COMPUTE is None
    pool2 = a1._pool_compute()
    assert pool2 is not pool
    a1._fecha_pool_compute()
