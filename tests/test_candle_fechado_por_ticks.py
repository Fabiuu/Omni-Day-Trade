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
    # code 4 (borda aberta no fim) ou 0 (tudo liquidado no fim) — a
    # saida exata depende do instante do poll de settle; ambas ok.
    assert code in (0, 4), out
    assert len(buy_at) == 6, buy_at  # 3 pares x 2 bordas, sem teto/perna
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


def test_decisao_nao_consulta_relogio_da_maquina(monkeypatch):
    # Ordem do dono 13:22:09 (item 1): a decisao de vela fechada usa o
    # EPOCH DO TICK, nunca o relogio da maquina. Com o relogio local
    # adiantado/atrasado de forma absurda, o resultado e IDENTICO.
    import time as _time
    import scripts.aceite_1_live_demo as runner
    ticks = [(E - 115, 100.0), (E - 61, 100.2), (E - 58, 100.3)]
    esperado = runner._candle_fechado_por_ticks(_feeds_ticks(ticks)['frxEURUSD'],
                                                E - 60)
    assert esperado['status'] == 'ticks'
    for desloca in (-10 ** 9, 10 ** 9):
        monkeypatch.setattr(_time, 'time',
                            lambda: 1700000000.0 + desloca)
        monkeypatch.setattr(_time, 'monotonic',
                            lambda: 900000.0 + desloca)
        got = runner._candle_fechado_por_ticks(
            _feeds_ticks(ticks)['frxEURUSD'], E - 60)
        assert got == esperado


def test_decisao_por_epoch_do_tick_mesmo_com_tick_no_futuro(monkeypatch):
    # Tick com epoch 5s ALEM do fechamento prova a virada mesmo que o
    # relogio da maquina esteja atrasado ANTES do proprio minuto —
    # quem decide e o epoch do tick.
    import time as _time
    import scripts.aceite_1_live_demo as runner
    ticks = [(E - 115, 100.0), (E - 61, 100.2), (E - 60 + 5, 100.4)]
    monkeypatch.setattr(_time, 'time', lambda: float(E - 300))
    monkeypatch.setattr(_time, 'monotonic', lambda: 1.0)
    got = runner._candle_fechado_por_ticks(_feeds_ticks(ticks)['frxEURUSD'],
                                           E - 60)
    assert got['status'] == 'ticks'
    assert got['ultimo_tick_epoch'] == E - 60 + 5


@pytest.mark.asyncio
@pytest.mark.timeout(150)
async def test_e2e_vela_deriv_atrasada_so_corrige_registro(
        tmp_path, monkeypatch, capsys):
    # Ordem do dono 13:35:04 (item 2) + 13:22:09 (item 2): a vela da
    # Deriv chega ATRASADA, depois do close do slot — ela so corrige o
    # registro (candle_divergente se divergir, UMA vez) e NAO dispara
    # entrada nova nem duplica trade no mesmo slot.
    ticks = [(E - 115, 100.0), (E - 100, 100.5), (E - 80, 99.5),
             (E - 61, 100.2), (E - 58, 100.3)]
    # Vela oficial do minuto [E-120, E-60) chega DEPOIS da borda E, com
    # close divergente do close por ticks (100.3 -> 101.9).
    divergente = {'open': 100.0, 'high': 100.6, 'low': 99.4,
                  'close': 101.9}
    # Contratos liquidam em E+300: na borda E2 a exposicao esta livre
    # e o collect le o snapshot (que ja tem a vela atrasada no batch).
    tarde = {804: dict(sell_time=E + 300)}
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=_feeds_ticks(ticks),
        rx_schedule=_rx_ate(E, E2),
        bar_schedule=((E + 2, E - 120, divergente),),
        poc_overrides=tarde, stop_at_clock=E2 + 5,
        extra_argv=('--perfil-demo-96', '--max-minutes', '25'))
    # Trades UNICOS na borda E (pela origem ticks): a vela atrasada da
    # Deriv NAO dispara entrada nova nem duplica trade no mesmo slot.
    # (A correcao do registro em si — candle_divergente, Deriv
    # prevalece, log unico — esta provada no teste unitario do proxy.)
    assert buy_at != [], buy_at
    assert all(b < E + 10 for b in buy_at), buy_at


def test_proxy_divergencia_logada_uma_vez_e_deriv_prevalece():
    # Ordem do dono 13:22:09 (item 2): vela por ticks x vela Deriv
    # divergindo no close (>1s de lacuna OU close diferente) loga
    # candle_divergente UMA vez; a vela da Deriv PREVALECE no snapshot.
    import scripts.aceite_1_live_demo as runner
    feed = _feeds_ticks([(E - 115, 100.0), (E - 61, 100.2),
                         (E - 58, 100.3)])['frxEURUSD']
    registro = {}
    logs = []
    proxy = runner._FeedCandlesFallback(feed, 'frxEURUSD', registro,
                                        lambda **kw: logs.append(kw))
    fb = runner._candle_fechado_por_ticks(feed, E - 60)
    assert fb['status'] == 'ticks'
    registro[('frxEURUSD', E - 120)] = fb['candle']
    # Vela oficial DIVERGENTE chega para o mesmo minuto.
    feed.append_bar(E - 120, {'open': 100.0, 'high': 100.6,
                              'low': 99.4, 'close': 101.9})
    proxy.snapshot(E, 1.0)
    div = [g for g in logs if g.get('gate_reason') == 'candle_divergente']
    assert len(div) == 1, logs
    # close por ticks = ultimo tick DENTRO do minuto (E-61); o tick de
    # E-58 so prova a virada (pronto_epoch), nao entra na vela.
    assert div[0]['close_ticks'] == 100.2
    assert div[0]['close_deriv'] == 101.9
    assert div[0]['abertura'] == E - 120
    # A Deriv prevalece: o registro cedeu e o snapshot mostra o close
    # oficial; um segundo snapshot NAO reloga (uma unica vez).
    assert ('frxEURUSD', E - 120) not in registro
    snap = proxy.snapshot(E, 1.0)
    fechadas = {c.epoch: c for c in snap['candle_batch'].closed}
    assert fechadas[E - 120].close == 101.9
    proxy.snapshot(E, 1.0)
    div2 = [g for g in logs if g.get('gate_reason') == 'candle_divergente']
    assert len(div2) == 1
