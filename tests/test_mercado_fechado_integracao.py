"""Testes de integracao para o caminho final do pump em mercado fechado.

Somente testes: producao ainda nao tem os nomes contratados, entao esta
suite deve ficar vermelha ate a implementacao existir.
"""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
from tests.test_aceite1_fixes_driver import (
    FakeFeedUnavailable,
    FakeLlm,
    FakeSession,
    _argv,
    _calendar,
)


class _FeedComTick(FakeFeedUnavailable):
    last_mono = 5.0


class _FeedSemTick(FakeFeedUnavailable):
    last_mono = None


async def _run_pump(tmp_path, capsys, *, pump, feeds=None, argv=None,
                    market_probe='unknown'):
    if feeds is None:
        feeds = {s: _FeedSemTick() for s in runner.PAIRS}
    kwargs = dict(
        session_factory=lambda args: FakeSession(),
        llm_factory=lambda args: FakeLlm(),
        calendar_factory=_calendar,
        sleep=asyncio.sleep,
        feed_pump=pump,
        feeds_factory=lambda: feeds,
        argv=argv or _argv(tmp_path),
    )
    if market_probe is not None:
        kwargs['market_probe'] = market_probe
    code = await runner.run(**kwargs)
    out = None
    for line in capsys.readouterr().out.splitlines():
        if not line.strip():
            continue
        out = json.loads(line)
    assert out is not None
    return code, out


def _texto_ou_vazio(path):
    if not path.exists():
        return ''
    return path.read_text()


@pytest.mark.asyncio
async def test_pump_falha_probe_unknown_set_completo_sai_mercado_fechado(
        tmp_path, capsys):
    pares = sorted(runner.PAIRS)

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=probe)
        assert code == 0
        assert out['status'] == 'market_closed'
        assert out['orders_sent'] == 0
        assert out['refusals'] == {'total': 0}
        cycle_log = _texto_ou_vazio(tmp_path / 'work' / 'cycle-log.jsonl')
        refusal_log = _texto_ou_vazio(
            tmp_path / 'work' / 'refusals' / 'DEMO' /
            'refusals.memory.json'
        )
        assert 'feed_pump_failed' not in cycle_log
        assert 'feed_pump_failed' not in refusal_log
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_set_incompleto_segue_feed_pump_failed(
        tmp_path, capsys):
    pares = sorted(runner.PAIRS)[:-1]

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_par_com_tick_segue_feed_pump_failed(
        tmp_path, capsys):
    pares = sorted(runner.PAIRS)
    feeds = {s: _FeedSemTick() for s in pares}
    feeds[pares[0]] = _FeedComTick()

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump, feeds=feeds,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_probe_open_segue_feed_pump_failed(
        tmp_path, capsys):
    pares = sorted(runner.PAIRS)

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'open'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_sem_probe_segue_feed_pump_failed(tmp_path, capsys):
    pares = sorted(runner.PAIRS)

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=None)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_set_vazio_segue_feed_pump_failed(tmp_path, capsys):
    async def pump(feeds, stop_flag):
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_reset_por_episodio_limpa_pares(tmp_path, capsys):
    async def pump(feeds, stop_flag):
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        runner._MERCADO_FECHADO_PARES.update(runner.PAIRS)
        code, out = await _run_pump(tmp_path, capsys, pump=pump,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_lista_propria_sai_mercado_fechado(
        tmp_path, capsys):
    pares = ['frxEURUSD', 'frxUSDJPY', 'frxGBPUSD']
    feeds = {s: _FeedSemTick() for s in pares}
    argv = _argv(tmp_path) + ['--symbols', ','.join(pares)]

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump, feeds=feeds,
                                    argv=argv, market_probe=probe)
        assert code == 0
        assert out['status'] == 'market_closed'
        assert out['orders_sent'] == 0
        assert out['refusals'] == {'total': 0}
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_pump_falha_feed_sem_atributo_segue_fail_closed(
        tmp_path, capsys):
    pares = sorted(runner.PAIRS)
    feeds = {s: FakeFeedUnavailable() for s in pares}

    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    async def probe(**kwargs):
        return 'unknown'

    try:
        code, out = await _run_pump(tmp_path, capsys, pump=pump, feeds=feeds,
                                    market_probe=probe)
        assert code == 6
        assert out['status'] == 'feed_pump_failed'
        assert out['refusals'] == {'total': 1}
    finally:
        runner._mercado_fechado_reset()
