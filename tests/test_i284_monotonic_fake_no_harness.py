"""issue #284 (decisão registrada): flake do
test_restart_com_dois_abertos_drain_reconcilia na suite da main
(run 48342551653) — o harness _run_opcao_b roda a runner com
time.monotonic REAL (default) e o guarda de idade do proposal
(IDADE_MAX_PROPOSAL_S = 4s, engine/application/borda_fases.py) media
SEGUNDOS REAIS no meio do relogio fake: sob carga do CI o dispatch
paralelo da borda morria (1 compra em vez de 2, buy_at=[1000800.0]).

Repro DETERMINISTICA (sem xfail): atraso REAL de 5s entre a cotacao e
o consume/dispatch — sem o pino do monotonic fake no harness a compra
morre; com o pino (fix no _run_opcao_b) o atraso real e invisivel e as
2 compras da borda saem.
"""
import importlib.util
import time
from pathlib import Path

import pytest

import engine.data.deriv_demo_readonly as readonly_mod
import scripts.aceite_1_live_demo as runner

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

E = 1000800
E2 = E + 900


def _feeds():
    return {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}


def _rx_ate(*edges):
    rx = []
    for e in edges:
        rx += [e - 33, e - 3, e + 2, e + 32]
    return tuple(rx)


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Multi-par ATIVO: o guarda de idade do proposal (fases) roda.
    monkeypatch.setenv('ODT_MULTI_PAR', '1')


@pytest.mark.asyncio
async def test_atraso_real_na_cotacao_nao_mata_compra_da_borda(
        tmp_path, monkeypatch, capsys):
    # 5s REAIS de atraso no caminho da cotacao (simula o CI sob carga).
    # O cenario roda em relogio fake: o atraso real NAO pode estourar o
    # guarda de idade do proposal nem mudar o resultado da borda.
    atraso = {'total': 0.0}

    async def _lenta(impl, self, *, symbol, direction):
        r = await impl(self, symbol=symbol, direction=direction)
        time.sleep(5.0)  # bloqueia o loop em TEMPO REAL (carga do CI)
        atraso['total'] += 5.0
        return r

    for nome in ('_prepare_reservation_quote',
                 '_prepare_reservation_quote_multi'):
        impl = getattr(readonly_mod.DemoReadOnlySession, nome)

        async def wrapper(self, *, symbol, direction, _impl=impl):
            return await _lenta(_impl, self, symbol=symbol,
                                direction=direction)

        monkeypatch.setattr(readonly_mod.DemoReadOnlySession, nome, wrapper)
    tarde = {804: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert atraso['total'] > 0, 'o atraso real nao entrou no caminho'
    assert code == 4, out
    assert len(buy_at) == 2, buy_at
