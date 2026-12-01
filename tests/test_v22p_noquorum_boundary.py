"""v22p (Driver 21:14, DRY 056): no_quorum no caminho DRY puro marcava a
borda? Antes do fix, o laco recoletava a MESMA borda em loop quente
(~3 coletas/s). Aqui: 1 coleta por borda, borda seguinte avanca."""
import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner
from engine.data.forex_public_feed import ForexPublicFeed

_FX = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FX)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)
dry = fx.dry


class SplitLlm:
    """Votos divididos CALL/PUT: coleta completa, quorum 0 (no_quorum)."""

    def __init__(self):
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        d = 'CALL' if self.calls % 2 else 'PUT'
        return ('{"direction":"%s","confidence":0.9,'
                '"rationale":"fixture"}' % d)


@pytest.mark.asyncio
async def test_no_quorum_marca_borda_e_avanca(tmp_path, monkeypatch, capsys):
    import time as real_time
    from datetime import datetime, timezone

    ws_holder = {}
    clock = {'t': 1000770.0}
    stop_flag = {'stop': False}

    # Monotonic falso na MESMA base do real (mono real na montagem +
    # delta do relogio falso): deadline cobre ~3 bordas de 15 min sem
    # clock_reversed/duration_limit espurio no feed.
    mono0 = real_time.monotonic()
    clock0 = clock['t']
    fake_mono = lambda: mono0 + (clock['t'] - clock0)

    def open_schedule(feed, t):
        feed.apply_market_schedule(
            days=[(datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%d'),
                   ((0, 86399),))],
            active_open=True, now_epoch=t)

    def make_feeds():
        feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
        t = clock['t']
        last_closed = int(t) // 60 * 60 - 60
        open_schedule(feed, t)
        req = feed.requests()[0]
        feed.ingest_candles(
            json.loads(fx._candles_frame('frxEURUSD', req,
                                         fx._candle_rows(last_closed, 100))),
            datetime.fromtimestamp(t, timezone.utc))
        feed.ingest_tick(fx._tick_frame('frxEURUSD', int(t)),
                         received_epoch=t,
                         monotonic_now=fake_mono())
        return {'frxEURUSD': feed}

    async def driving_pump(feeds, sf):
        feed = feeds['frxEURUSD']
        last_tick = int(clock['t'])
        last_minute = int(clock['t']) // 60
        while not sf['stop']:
            t = clock['t']
            open_schedule(feed, t)
            now_i = int(t)
            if now_i // 60 > last_minute:
                last_minute = now_i // 60
                last_closed = last_minute * 60 - 60
                req = feed.requests()[0]
                feed.ingest_candles(
                    json.loads(fx._candles_frame('frxEURUSD', req,
                                                 fx._candle_rows(last_closed, 2))),
                    datetime.fromtimestamp(t, timezone.utc))
            if now_i > last_tick:
                last_tick = now_i
                feed.ingest_tick(fx._tick_frame('frxEURUSD', now_i),
                                 received_epoch=float(now_i),
                                 monotonic_now=fake_mono())
            await asyncio.sleep(0)

    kwargs = fx._integration_kwargs(tmp_path, monkeypatch, ws_holder, clock,
                                    skip_buy=False)
    kwargs['monotonic'] = fake_mono
    # Contextos vazios (como o DRY 056 com o feed em aquecimento): todos
    # os votos 'missing' por insumo, quorum 0, ZERO chamada LLM.
    monkeypatch.setattr(runner, '_feed_contexts', lambda agents, feeds: {})
    kwargs['feeds_factory'] = make_feeds
    kwargs['feed_pump'] = driving_pump
    i = kwargs['argv'].index('--max-minutes')
    kwargs['argv'][i + 1] = '30'
    responder = asyncio.ensure_future(dry._responder(ws_holder, stop_flag, clock))
    try:
        code = await runner.run(**kwargs)
    finally:
        stop_flag['stop'] = True
        responder.cancel()

    out = json.loads(capsys.readouterr().out)
    assert code == 8 and out['orders_sent'] == 0, out  # v22x3: rc 8 dedicado (decisão registrada)

    log = tmp_path / 'work' / 'cycle-log.jsonl'
    linhas = [json.loads(l) for l in log.read_text(encoding='utf8').splitlines()
              if l.strip()]
    por_ciclo = {}
    for l in linhas:
        if l.get('gate_reason') == 'collect_window' and l.get('cycle_id'):
            por_ciclo[l['cycle_id']] = por_ciclo.get(l['cycle_id'], 0) + 1
    assert len(por_ciclo) >= 2, por_ciclo  # mais de uma borda processada
    assert max(por_ciclo.values()) == 1, por_ciclo  # 1 coleta por borda

    no_quorum = [l for l in linhas if l.get('gate_reason') == 'no_quorum']
    assert no_quorum, 'caminho no_quorum nao exercitado'
