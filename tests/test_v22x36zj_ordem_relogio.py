"""#165: o feed fake nunca pode estar atrasado em relacao ao relogio fake.

Os brokers de teste (_run_opcao_b e _run_opcao_c) aplicam rx/barras
agendados por instante FAKE. Como task separada, o broker podia ficar atras
do relogio (uma task secundaria, o settlement paralelo, avanca o relogio
dentro do fake_sleep) e a coleta da borda lia um feed velho: borda sem
compra ('1 == 2'). Estes testes FORCAM a ordem ruim (atraso_broker_s=0.01:
o broker so volta a rodar 10 ms reais depois) e observam cada leitura do
feed: falham se algum instante agendado ja vencido nao foi aplicado.
"""
import importlib.util
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
import tests.test_update1_item16_hook_runner as hr
from tests.relogio_fixture_290 import (  # noqa: F401
    _sem_monotonic_real, estado_relogio_limpo, relogio_fake,
)

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness_ordem', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

E = 1000800
E2 = E + 900


def _vigiar(feeds, rx_sched, bar_sched, violacoes):
    """Cada snapshot do runner confere que o que ja venceu no relogio fake
    (rx do canal e barras agendadas) ja foi aplicado ao feed."""
    n_barras0 = {id(f): len(f.batch.closed) for f in feeds.values()}
    for feed in feeds.values():
        original = feed.snapshot

        def snap(now_epoch, now_mono, _f=feed, _o=original):
            vencidos = [i for i in rx_sched if i <= now_epoch]
            if vencidos and (_f.last_candles_rx is None
                             or _f.last_candles_rx < max(vencidos)):
                violacoes.append(('rx', now_epoch, max(vencidos),
                                  _f.last_candles_rx))
            n_bar = len([i for i, _ in bar_sched if i <= now_epoch])
            if len(_f.batch.closed) - n_barras0[id(_f)] < n_bar:
                violacoes.append(('bar', now_epoch, n_bar,
                                  len(_f.batch.closed) - n_barras0[id(_f)]))
            return _o(now_epoch, now_mono)

        feed.snapshot = snap


@pytest.mark.asyncio
async def test_opcao_b_feed_nunca_atrasado_com_broker_atrasado(
        tmp_path, monkeypatch, capsys):
    rx = []
    for e in (E, E2):
        rx += [e - 33, e - 3, e + 2, e + 32]
    bars = ((E2 - 33, E2 - 120),)
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33)
             for s in runner.PAIRS}
    violacoes = []
    _vigiar(feeds, tuple(rx), bars, violacoes)
    _, buy_at, _ = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=tuple(rx), bar_schedule=bars,
        poc_overrides={804: dict(sell_time=E + 1900),
                       805: dict(sell_time=E + 1900)},
        atraso_broker_s=0.01,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert violacoes == [], violacoes[:5]
    assert len(buy_at) == 6, buy_at  # sem trava de perna: 3 pares x 2 bordas


@pytest.mark.asyncio
async def test_opcao_c_feed_nunca_atrasado_com_broker_atrasado(
        tmp_path, monkeypatch, capsys, relogio_fake):
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    feeds, rx, bars = hr._feeds_por_edge(E, E2)
    violacoes = []
    _vigiar(feeds, rx, bars, violacoes)
    excl = ('frxAUDCAD,frxAUDCHF,frxAUDNZD,frxAUDUSD,frxEURAUD,'
            'frxEURCAD,frxEURCHF,frxEURGBP,frxEURJPY,frxEURNZD,'
            'frxGBPAUD,frxGBPCAD,frxGBPCHF,frxGBPJPY,frxGBPNZD,'
            'frxGBPUSD,frxNZDJPY,frxNZDUSD,frxUSDCAD,frxUSDCHF,'
            'frxUSDJPY,frxUSDMXN,frxUSDPLN')
    _, buy_at, _ = await hr._run_opcao_c(
        tmp_path, monkeypatch, capsys, relogio_fake, feeds=feeds, rx_schedule=rx,
        bar_schedule=bars,
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        atraso_broker_s=0.01,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25',
                    '--universo-forex-25', '--excluir-symbols', excl),
        stop_at_clock=E2 + 120)
    assert violacoes == [], violacoes[:5]
    # Onda unica/A0 paralelo (bug 25): os 2 pares sem moeda
    # compartilhada compram nas 2 bordas (empilha mesma direcao).
    # Antes o settlement paralelo avancava o relogio fake em dobro e
    # o A1 da borda 2 escorregava pra depois de E2 de forma
    # intermitente (2 ou 3 compras conforme o host).
    assert len(buy_at) == 4, buy_at
    assert all(E <= t < E + 2 for t in buy_at[:2]), buy_at
    assert all(E2 <= t < E2 + 2 for t in buy_at[2:]), buy_at
