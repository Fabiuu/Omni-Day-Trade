"""Contrato stdout: exatamente um objeto JSON; logs vao para stderr."""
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
from tests.test_mercado_fechado_integracao import _FeedSemTick


def _saida(capsys):
    captura = capsys.readouterr()
    stdout_linhas = [
        json.loads(line) for line in captura.out.splitlines() if line.strip()
    ]
    stderr_linhas = [
        json.loads(line) for line in captura.err.splitlines() if line.strip()
    ]
    return stdout_linhas, stderr_linhas


async def _run(tmp_path, capsys, *, pump, feeds=None, market_probe=None):
    if feeds is None:
        feeds = {symbol: _FeedSemTick() for symbol in runner.PAIRS}
    kwargs = dict(
        session_factory=lambda args: FakeSession(),
        llm_factory=lambda args: FakeLlm(),
        calendar_factory=_calendar,
        sleep=asyncio.sleep,
        utc=lambda: 1796533200.0,
        feed_pump=pump,
        feeds_factory=lambda: feeds,
        argv=_argv(tmp_path),
    )
    if market_probe is not None:
        kwargs['market_probe'] = market_probe
    code = await runner.run(**kwargs)
    return code, *_saida(capsys)


def _pump_set_incompleto(pares):
    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    return pump


def _probe(resultado):
    async def probe(**kwargs):
        return resultado

    return probe


@pytest.mark.asyncio
async def test_market_closed_stdout_um_json_e_logs_no_stderr(tmp_path, capsys):
    try:
        code, stdout_linhas, stderr_linhas = await _run(
            tmp_path,
            capsys,
            pump=_pump_set_incompleto(sorted(runner.PAIRS)),
            market_probe=_probe('unknown'),
        )
        assert code == 0
        assert len(stdout_linhas) == 1
        assert stdout_linhas[0]['status'] == 'market_closed'
        assert stdout_linhas[0]['orders_sent'] == 0
        assert stdout_linhas[0]['refusals'] == {'total': 0}
        assert {'market_probe': {
            'resultado': 'unknown',
            'utc_epoch': 1796533200,
        }} in stderr_linhas
        assert {'mercado_fechado_decisao': {
            'decisao': 'market_closed',
            'faltando': [],
            'pares_fechados': len(runner.PAIRS),
            'pares_total': len(runner.PAIRS),
            'probe': 'unknown',
            'sem_tick': True,
            'orders_sent': 0,
        }} in stderr_linhas
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_probe_closed_stdout_um_json(tmp_path, capsys):
    async def pump(feeds, stop_flag):
        raise AssertionError('pump nao deve executar')

    try:
        code, stdout_linhas, stderr_linhas = await _run(
            tmp_path,
            capsys,
            pump=pump,
            market_probe=_probe('closed'),
        )
        assert code == 0
        assert len(stdout_linhas) == 1
        assert stdout_linhas[0]['status'] == 'market_closed'
        assert stdout_linhas[0]['orders_sent'] == 0
        assert {'market_probe': {
            'resultado': 'closed',
            'utc_epoch': 1796533200,
        }} in stderr_linhas
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_probe_open_stdout_um_json_e_probe_no_stderr(tmp_path, capsys):
    try:
        code, stdout_linhas, stderr_linhas = await _run(
            tmp_path,
            capsys,
            pump=_pump_set_incompleto(sorted(runner.PAIRS)),
            market_probe=_probe('open'),
        )
        assert code == 6
        assert len(stdout_linhas) == 1
        assert stdout_linhas[0]['status'] == 'feed_pump_failed'
        assert len(stdout_linhas[0]['refusals']) == 1
        assert stdout_linhas[0]['refusals']['total'] == 1
        assert {'market_probe': {
            'resultado': 'open',
            'utc_epoch': 1796533200,
        }} in stderr_linhas
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_erro_rc6_stdout_um_json(tmp_path, capsys):
    pares = sorted(runner.PAIRS)[:-1]
    try:
        code, stdout_linhas, stderr_linhas = await _run(
            tmp_path,
            capsys,
            pump=_pump_set_incompleto(pares),
            market_probe=_probe('unknown'),
        )
        assert code == 6
        assert len(stdout_linhas) == 1
        assert stdout_linhas[0]['status'] == 'feed_pump_failed'
        assert {'mercado_fechado_decisao': {
            'decisao': 'erro',
            'faltando': [sorted(runner.PAIRS)[-1]],
            'pares_fechados': len(runner.PAIRS) - 1,
            'pares_total': len(runner.PAIRS),
            'probe': 'unknown',
            'sem_tick': True,
            'orders_sent': 0,
        }} in stderr_linhas
    finally:
        runner._mercado_fechado_reset()
