"""issue #284 (decisão registrada): flake do
test_restart_com_dois_abertos_drain_reconcilia na suite da main
(run 48342551653) — o harness _run_opcao_b roda a runner com
time.monotonic REAL (default) e o guarda de idade do proposal
(IDADE_MAX_PROPOSAL_S = 4s, engine/application/borda_fases.py) media
SEGUNDOS REAIS no meio do relogio fake: sob carga do CI o dispatch
paralelo da borda morria (1 compra em vez de 2, buy_at=[1000800.0]).

Repro DETERMINISTICA (sem xfail): atraso entre a cotacao e o
consume/dispatch — sem o pino do monotonic fake no harness a compra
morre; com o pino (fix no _run_opcao_b) o atraso e invisivel e as
2 compras da borda saem.

Atraso INJETADO deterministico (decisão registrada): trabalho de CPU
bounded (~60ms, SEM sleep) no caminho da cotacao. O bloco real de 5s
congelava o event loop: timers REAIS (ex.: receipt 0.5s) disparavam
no freeze e a fase do interleave main/settle variava com a carga do
xdist. E o sell default do POC (base+900) deixava o contrato 805
liquidavel NA janela fake [E+900, E+905): na iteracao vermelha (1/30)
um poll de settle caia na janela, o desfecho 'settled' ganhava o
desempate final e o run saia rc 0 em vez de 4. O cenario declara
"run sai com os contratos ainda abertos", entao os DOIS contratos
ganham sell_time alem do STOP (E+1900): sem poll liquidavel antes do
STOP, o desfecho nao depende mais da ordem de scheduling.
"""
import importlib.util
import time
import warnings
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
    # Atraso injetado deterministico: spin de CPU bounded, SEM sleep —
    # ocupa o caminho da cotacao sem congelar o loop por segundos
    # reais (timers reais nao disparam) e sem avancar o relogio fake.
    atraso = {'total': 0, 'spin_s': 0.0}
    ATRASO_SPIN = 400000

    async def _lenta(impl, self, *, symbol, direction):
        r = await impl(self, symbol=symbol, direction=direction)
        _acc = 0
        _t0 = time.perf_counter()
        for _i in range(ATRASO_SPIN):
            _acc += _i * _i
        atraso['spin_s'] += time.perf_counter() - _t0
        assert _acc > 0
        atraso['total'] += 1
        return r

    for nome in ('_prepare_reservation_quote',
                 '_prepare_reservation_quote_multi'):
        impl = getattr(readonly_mod.DemoReadOnlySession, nome)

        async def wrapper(self, *, symbol, direction, _impl=impl):
            return await _lenta(_impl, self, symbol=symbol,
                                direction=direction)

        monkeypatch.setattr(readonly_mod.DemoReadOnlySession, nome, wrapper)
    # TODOS os contratos (3 pares x 2 bordas) seguem ABERTOS alem do
    # STOP (ver docstring).
    tarde = {cid: dict(sell_time=E + 1900) for cid in range(804, 810)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    # tempo REAL do spin (runner lento): se o teste falhar, a mensagem
    # diz se o atraso foi o spin do harness e nao o motor.
    spin_info = (f"spin real: {atraso['total']} chamadas, "
                 f"{atraso['spin_s'] * 1000:.1f}ms total, "
                 f"{atraso['spin_s'] / max(atraso['total'], 1) * 1000:.1f}"
                 "ms/chamada (400000 iteracoes fixas)")
    print(spin_info)
    # so LOGA: nunca assert (runner lento nao pode virar flake novo);
    # warning se passar de ~10x o medido (~150ms por chamada).
    if atraso['spin_s'] / max(atraso['total'], 1) > 0.150:
        warnings.warn(f"spin do harness lento: {spin_info}")
    assert atraso['total'] > 0, 'o atraso injetado nao entrou no caminho'
    assert code == 4, f"{spin_info}\n{out}"
    assert len(buy_at) == 6, f"{spin_info}\n{buy_at}"  # 3 pares x 2 bordas


@pytest.mark.asyncio
async def test_settle_poll_na_janela_nao_liquida_antes_do_stop(
        tmp_path, monkeypatch, capsys):
    # Anti-regressao da corrida (iter vermelha da sonda, seed=37):
    # FORCA polls do settle com o contrato 805 JA VENCIDO (due em
    # E+900) ANTES do STOP — janela larga [E+900, E+960) (60s fake;
    # a janela original de 5s nao garante slot do settle: a main
    # atravessa em rajada). SETTLE_POLL_S=1 => varios polls na janela
    # em QUALQUER seed: a corrida vira condicao estrutural. Com TODOS
    # os contratos abertos alem do STOP (sell_time E+1900), nenhum poll
    # liquida: desfecho stopped_by_owner (rc 4) — a corrida ACABOU.
    # Controle negativo (805 no default base+900) liquida na janela e
    # sai rc 0, como na iteracao vermelha.
    monkeypatch.setattr(runner, 'SETTLE_POLL_S', 1)
    tarde = {cid: dict(sell_time=E + 1900) for cid in range(804, 810)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds(),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde, stop_at_clock=E2 + 60,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 4, out
    assert len(buy_at) == 6, buy_at  # 3 pares x 2 bordas, sem teto/perna
