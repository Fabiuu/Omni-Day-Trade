"""Testes das linhas de log do caminho de mercado fechado.

Somente testes: a producao ainda nao emite os contratos abaixo.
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
from tests.test_mercado_fechado_integracao import _FeedComTick
from tests.test_mercado_fechado_integracao import _FeedSemTick


def _json_lines(capsys):
    return _ambas_json_lines(capsys)[1]


def _ambas_json_lines(capsys):
    saida = capsys.readouterr()
    stdout_linhas = [
        json.loads(line)
        for line in saida.out.splitlines()
        if line.strip()
    ]
    stderr_linhas = [
        json.loads(line)
        for line in saida.err.splitlines()
        if line.strip()
    ]
    return stdout_linhas, stderr_linhas


async def _run_pump_linhas(tmp_path, capsys, *, pump, feeds=None, argv=None,
                           market_probe=None):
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
        argv=argv or _argv(tmp_path),
    )
    if market_probe is not None:
        kwargs['market_probe'] = market_probe
    code = await runner.run(**kwargs)
    return code, *_ambas_json_lines(capsys)


def _probe(resultado):
    async def probe(**kwargs):
        return resultado

    return probe


def _pump_que_registra_e_falha(pares):
    async def pump(feeds, stop_flag):
        runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    return pump


@pytest.mark.asyncio
async def test_probe_unknown_emite_um_registro_com_utc_fixo(tmp_path, capsys):
    try:
        code, _, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            market_probe=_probe('unknown'),
        )
        assert code == 0
        registros = [linha for linha in linhas if 'market_probe' in linha]
        assert registros == [
            {
                'market_probe': {
                    'resultado': 'unknown',
                    'utc_epoch': 1796533200,
                },
            },
        ]
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_probe_open_emite_resultado_open(tmp_path, capsys):
    try:
        code, _, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            market_probe=_probe('open'),
        )
        assert code == 6
        registros = [linha['market_probe'] for linha in linhas
                     if 'market_probe' in linha]
        assert registros == [{'resultado': 'open', 'utc_epoch': 1796533200}]
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_sem_probe_nao_emite_registro(tmp_path, capsys):
    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            market_probe=None,
        )
        assert code == 6
        assert stdout_linhas[-1]['status'] == 'feed_pump_failed'
        assert all('market_probe' not in linha for linha in linhas)
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_set_completo_emite_decisao_antes_do_status(tmp_path, capsys):
    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            market_probe=_probe('unknown'),
        )
        assert code == 0
        decisoes = [linha for linha in linhas
                    if 'mercado_fechado_decisao' in linha]
        assert decisoes == [
            {
                'mercado_fechado_decisao': {
                    'decisao': 'market_closed',
                    'faltando': [],
                    'pares_fechados': len(runner.PAIRS),
                    'pares_total': len(runner.PAIRS),
                    'probe': 'unknown',
                    'sem_tick': True,
                    'orders_sent': 0,
                },
            },
        ]
        status = [linha for linha in stdout_linhas
                  if linha.get('status') == 'market_closed']
        assert len(status) == 1
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_set_mutante_emite_erro_e_mantem_status(tmp_path, capsys):
    par_faltando = sorted(runner.PAIRS)[-1]
    pares = sorted(runner.PAIRS)[:-1]
    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(pares),
            market_probe=_probe('unknown'),
        )
        assert code == 6
        decisoes = [linha for linha in linhas
                    if 'mercado_fechado_decisao' in linha]
        assert decisoes == [
            {
                'mercado_fechado_decisao': {
                    'decisao': 'erro',
                    'faltando': [par_faltando],
                    'pares_fechados': len(runner.PAIRS) - 1,
                    'pares_total': len(runner.PAIRS),
                    'probe': 'unknown',
                    'sem_tick': True,
                    'orders_sent': 0,
                },
            },
        ]
        assert stdout_linhas[-1]['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_par_com_tick_emite_sem_tick_falso(tmp_path, capsys):
    feeds = {symbol: FakeFeedUnavailable() for symbol in runner.PAIRS}
    feeds[sorted(runner.PAIRS)[0]] = _FeedComTick()
    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            feeds=feeds,
            market_probe=_probe('unknown'),
        )
        assert code == 6
        decisoes = [linha['mercado_fechado_decisao'] for linha in linhas
                    if 'mercado_fechado_decisao' in linha]
        assert decisoes == [
            {
                'decisao': 'erro',
                'faltando': [],
                'pares_fechados': len(runner.PAIRS),
                'pares_total': len(runner.PAIRS),
                'probe': 'unknown',
                'sem_tick': False,
                'orders_sent': 0,
            },
        ]
        assert stdout_linhas[-1]['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_probe_open_emite_decisao_erro(tmp_path, capsys):
    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=_pump_que_registra_e_falha(sorted(runner.PAIRS)),
            market_probe=_probe('open'),
        )
        assert code == 6
        decisoes = [linha['mercado_fechado_decisao'] for linha in linhas
                    if 'mercado_fechado_decisao' in linha]
        assert decisoes == [
            {
                'decisao': 'erro',
                'faltando': [],
                'pares_fechados': len(runner.PAIRS),
                'pares_total': len(runner.PAIRS),
                'probe': 'open',
                'sem_tick': True,
                'orders_sent': 0,
            },
        ]
        assert stdout_linhas[-1]['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_set_vazio_nao_emite_decisao(tmp_path, capsys):
    async def pump(feeds, stop_flag):
        raise RuntimeError('boom')

    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=pump,
            market_probe=_probe('unknown'),
        )
        assert code == 6
        assert stdout_linhas[-1]['status'] == 'feed_pump_failed'
        assert all('mercado_fechado_decisao' not in linha for linha in linhas)
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_probe_closed_sai_antes_do_pump_sem_decisao(tmp_path, capsys):
    async def pump(feeds, stop_flag):
        raise AssertionError('pump nao deve executar')

    try:
        code, stdout_linhas, linhas = await _run_pump_linhas(
            tmp_path,
            capsys,
            pump=pump,
            market_probe=_probe('closed'),
        )
        assert code == 0
        registros = [linha['market_probe'] for linha in linhas
                     if 'market_probe' in linha]
        assert registros == [{'resultado': 'closed', 'utc_epoch': 1796533200}]
        assert stdout_linhas[-1]['status'] == 'market_closed'
        assert all('mercado_fechado_decisao' not in linha for linha in linhas)
    finally:
        runner._mercado_fechado_reset()
