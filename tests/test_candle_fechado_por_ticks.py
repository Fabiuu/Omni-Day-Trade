"""Candle fix 1.1.0 (DEMO): quando a confirmacao do fechamento da vela
atrasar alem do deadline, a vela do minuto fecha PELOS TICKS do proprio
feed e a origem fica registrada (deriv/ticks) — a entrada nao morre por
lag da API (collection_deadline_missed em 8 bordas seguidas no PC,
11:15→13:15 BRT 09/12, lag 48-118s).

Regras (ordens do dono):
- vela PARCIAL (nenhum tick alem do fechamento prova que o minuto
  virou) NUNCA vira sinal/trade — critico na virada dos 15 min, onde o
  bot entra;
- par SEM tick na janela: NAO inventa vela vazia — pula so aquele par
  com motivo 'no_ticks';
- replay OHLC por ticks == vela Deriv (fechamento <=1s).
"""
import scripts.aceite_1_live_demo as runner

A = 1000800  # abertura do minuto-alvo; fechamento (fecha_alvo) = A+60


def _feed(ticks):
    return type('F', (), {'ticks': list(ticks)})()


def test_fecha_por_ticks_minuto_completo():
    ticks = [(A + 1, 100.0), (A + 20, 100.5), (A + 40, 99.5),
             (A + 59, 100.2), (A + 60, 100.3)]  # tick alem do fechamento
    r = runner._candle_fechado_por_ticks(_feed(ticks), A + 60)
    assert r['status'] == 'ticks'
    c = r['candle']
    assert (c['open'], c['high'], c['low'], c['close']) == (
        100.0, 100.5, 99.5, 100.2)
    assert c['n_ticks'] == 4
    assert r['ultimo_tick_epoch'] == A + 60


def test_sem_ticks_no_minuto_e_no_ticks():
    ticks = [(A - 120, 100.0), (A + 300, 100.3)]  # nada dentro do minuto
    r = runner._candle_fechado_por_ticks(_feed(ticks), A + 60)
    assert r['status'] == 'no_ticks'
    assert r['candle'] is None


def test_vela_parcial_nunca_fecha():
    # ticks so DENTRO do minuto, nenhum alem do fechamento: a virada
    # nao esta provada — vela parcial NUNCA vira ancora/sinal/trade.
    ticks = [(A + 1, 100.0), (A + 30, 100.4), (A + 59, 100.2)]
    r = runner._candle_fechado_por_ticks(_feed(ticks), A + 60)
    assert r['status'] == 'parcial'
    assert r['candle'] is None


def test_vela_parcial_na_virada_dos_15min():
    # Virada dos 15 min (borda E multipla de 900): o minuto que fecha
    # em E-60 com ticks parciais NAO pode virar trade.
    E = 1000800  # 1000800 % 900 == 0 seria ideal; o caso vale para
    # qualquer fecha_alvo: parcial = sem tick alem do fechamento.
    fecha = E - 60
    abertura = fecha - 60
    ticks = [(abertura + 5, 100.0), (abertura + 45, 100.1)]
    r = runner._candle_fechado_por_ticks(_feed(ticks), fecha)
    assert r['status'] == 'parcial'
    assert r['candle'] is None


def test_replay_ohlc_ticks_igual_vela_deriv():
    # Replay: ticks montam a MESMA OHLC da vela Deriv; o close sai do
    # ultimo tick <=1s antes do fechamento (cobertura da virada).
    ticks = [(A + 0.5, 101.25), (A + 10, 101.80), (A + 33, 100.90),
             (A + 59.0, 101.40), (A + 60.4, 101.41)]
    r = runner._candle_fechado_por_ticks(_feed(ticks), A + 60)
    assert r['status'] == 'ticks'
    c = r['candle']
    assert (c['open'], c['high'], c['low'], c['close']) == (
        101.25, 101.80, 100.90, 101.40)
    assert r['fecha_alvo'] - ticks[-2][0] <= 1.0  # close <=1s do fecha


def test_ticks_malformados_sao_ignorados():
    ticks = [(A + 1, 100.0), ('x', 1), (A + 2, None), None,
             (A + 3, 100.2), (A + 61, 100.3)]
    r = runner._candle_fechado_por_ticks(_feed(ticks), A + 60)
    assert r['status'] == 'ticks'
    assert r['candle']['n_ticks'] == 2
    assert (r['candle']['open'], r['candle']['close']) == (100.0, 100.2)


# ---- regressao e2e (harness _run_opcao_b, relogio fake) ----
import importlib.util
from pathlib import Path

import pytest

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness_ct', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

E = 1000800
E2 = E + 900


def _feeds_ticks(ticks):
    # Batch SEM o candle do minuto-alvo: a confirmacao da API NUNCA
    # chega dentro da janela (lag total >45s ate a borda; no PC o lag
    # foi 48-118s em 8 bordas seguidas). Canal fresco (last_rx recente)
    # como no caso real.
    return {s: fx._BatchFeed([E - 180], last_rx=E - 33, ticks=ticks)
            for s in runner.PAIRS}


def _rx_ate(*edges):
    rx = []
    for e in edges:
        rx += [e - 33, e - 3, e + 2, e + 32]
    return tuple(rx)


def _gate_reasons(tmp_path):
    import json as _json
    log = tmp_path / 'work' / 'cycle-log.jsonl'
    out = []
    for ln in log.read_text().splitlines():
        try:
            d = _json.loads(ln)
        except Exception:
            continue
        if d.get('gate_reason'):
            out.append(d)
    return out


@pytest.fixture(autouse=True)
def _multi_par_on(monkeypatch):
    monkeypatch.setenv('ODT_MULTI_PAR', '1')


@pytest.mark.asyncio
@pytest.mark.timeout(150)
async def test_e2e_entrada_sai_com_candle_fechado_por_ticks(
        tmp_path, monkeypatch, capsys):
    # Minuto [E-120, E-60) coberto por ticks + tick alem do fechamento:
    # a entrada SAI pela origem 'ticks' mesmo sem confirmacao da API
    # (lag >45s: a borda E esta 60s depois do fechamento-alvo e a
    # confirmacao nao chegou em momento algum da janela).
    ticks = [(E - 115, 100.0), (E - 100, 100.5), (E - 80, 99.5),
             (E - 61, 100.2), (E - 58, 100.3)]
    tarde = {804: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds_ticks(ticks),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E2 - 33, E + 780),),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert code == 4, out
    assert len(buy_at) == 2, buy_at
    gates = _gate_reasons(tmp_path)
    fb = [g for g in gates if g['gate_reason'] == 'candle_fechado_por_ticks']
    assert fb, f'sem candle_fechado_por_ticks no cycle-log: {gates}'
    assert all(g.get('origem_candle') == 'ticks' for g in fb)
    assert all(g.get('ultimo_tick_epoch') == E - 58 for g in fb)


@pytest.mark.asyncio
@pytest.mark.timeout(150)
async def test_e2e_vela_parcial_na_virada_nao_vira_trade(
        tmp_path, monkeypatch, capsys):
    # Ticks so DENTRO do minuto (nada alem do fechamento): vela parcial
    # na virada dos 15 min NAO vira trade — o skip segue
    # candle_close_unconfirmed, sem ancora inventada.
    ticks = [(E - 115, 100.0), (E - 100, 100.5), (E - 61, 100.2)]
    tarde = {804: dict(sell_time=E + 1900)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds_ticks(ticks),
        rx_schedule=_rx_ate(E, E2),
        # NENHUM bar chega: a confirmacao aceita qualquer vela fechada
        # com close >= alvo, entao a borda E2 so fica sem vela se o
        # feed nao entregar bar nenhum (ticks velhos, vela parcial).
        bar_schedule=(),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    assert buy_at == [], buy_at
    gates = _gate_reasons(tmp_path)
    fb = [g for g in gates if g['gate_reason'] == 'candle_fechado_por_ticks']
    assert not fb, f'vela parcial virou trade: {fb}'
    un = [g for g in gates if g['gate_reason'] == 'candle_close_unconfirmed']
    assert un, f'esperava candle_close_unconfirmed: {gates}'
    assert any(g.get('candle_fallback') == 'parcial' for g in un), un
