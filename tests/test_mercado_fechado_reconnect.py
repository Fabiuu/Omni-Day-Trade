"""MC2: reconnect on + pump morto: set completo sai market_closed rc0;
incompleto/com tick/probe open seguem rc6.

Reusa o harness offline do aceite reconnect. Sem rede, sem ordens e sem
edicao de scripts: o pump falso registra os pares fechados DENTRO do pump e
depois falha, como o run() limpa o conjunto no inicio do episodio.
"""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
import test_aceite1_fixes_driver as fixes
import test_aceite1_live_dry_run as dry
from engine.deriv.reconexao import ReconnectPolicy


def _policy():
    return ReconnectPolicy(base_delay=1, max_delay=4,
                           max_attempts=3, jitter='none')


async def _rodar(tmp_path, monkeypatch, capsys, *, pares, probe_result,
                 com_tick=False):
    holder, clock = {}, {'t': 1000738.5}
    kw = fixes._integration_kwargs(tmp_path, monkeypatch, holder, clock, False)
    kw['monotonic'] = lambda: clock['t']
    kw['argv'] += ['--feed-reconnect', 'on', '--v20-smoke']
    feeds = kw['feeds_factory']()
    for feed in feeds.values():
        feed.last_mono = None
    if com_tick:
        primeiro = sorted(feeds)[0]
        feeds[primeiro].last_mono = 5.0
    kw['feeds_factory'] = lambda: feeds

    async def public_pump(feeds, stop, **opts):
        if pares:
            runner._MERCADO_FECHADO_PARES.update(pares)
        raise RuntimeError('boom')

    monkeypatch.setattr(runner, '_feed_pump', public_pump)
    kw['feed_pump'] = public_pump

    supervised = runner._feed_pump_supervised

    async def bounded(feeds, stop, **opts):
        async def no_wait(delay):
            await asyncio.sleep(0)
        opts.update(policy=_policy(), sleep=no_wait)
        return await supervised(feeds, stop, **opts)

    monkeypatch.setattr(runner, '_feed_pump_supervised', bounded)

    async def market_probe(**kwargs):
        return probe_result

    kw['market_probe'] = market_probe
    stop = {'stop': False}
    responder = asyncio.create_task(dry._responder(holder, stop, clock))
    try:
        code = await asyncio.wait_for(runner.run(**kw), 8)
    finally:
        stop['stop'] = True
        responder.cancel()
        await asyncio.gather(responder, return_exceptions=True)

    captura = capsys.readouterr()
    fluxo = [('stdout', json.loads(linha))
             for linha in captura.out.splitlines() if linha.strip()] + [
        ('stderr', obj)
        for linha in captura.err.splitlines() if linha.strip()
        for obj in _json_ou_nada(linha)
    ]
    objetos = [obj for nome, obj in fluxo if nome == 'stdout']
    return code, objetos, fluxo


def _json_ou_nada(linha):
    try:
        return [json.loads(linha)]
    except ValueError:
        return []


def _decisoes(objetos):
    return [(nome, obj['mercado_fechado_decisao'])
            for nome, obj in objetos
            if 'mercado_fechado_decisao' in obj]


def _ultimo_status(objetos):
    return [obj for obj in objetos
            if obj.get('status') in ('market_closed', 'feed_pump_failed')][-1]


@pytest.mark.asyncio
async def test_reconnect_pump_morto_set_completo_sai_mercado_fechado(
        tmp_path, monkeypatch, capsys):
    pares = sorted(runner.PAIRS)
    try:
        code, objetos, fluxo = await _rodar(
            tmp_path, monkeypatch, capsys, pares=pares, probe_result='unknown')
        decisoes = _decisoes(fluxo)
        status = _ultimo_status(objetos)
        assert code == 0
        assert status['status'] == 'market_closed'
        assert len(decisoes) == 1
        assert decisoes[0][0] == 'stderr'
        assert decisoes[0][1]['decisao'] == 'market_closed'
        assert status['orders_sent'] == 0
        assert len(status['refusals']) == 1
        assert status['refusals']['total'] == 0
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_reconnect_pump_morto_set_incompleto_segue_rc6(
        tmp_path, monkeypatch, capsys):
    pares = sorted(runner.PAIRS)
    ausente = pares[0]
    try:
        code, objetos, fluxo = await _rodar(
            tmp_path, monkeypatch, capsys, pares=pares[1:],
            probe_result='unknown')
        decisoes = _decisoes(fluxo)
        status = _ultimo_status(objetos)
        assert code == 6
        assert status['status'] == 'feed_pump_failed'
        assert len(decisoes) == 1
        assert decisoes[0][1]['decisao'] == 'erro'
        assert decisoes[0][1]['faltando'] == [ausente]
        assert len(status['refusals']) == 1
        assert status['refusals']['total'] == 1
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_reconnect_pump_morto_par_com_tick_segue_rc6(
        tmp_path, monkeypatch, capsys):
    try:
        code, objetos, _ = await _rodar(
            tmp_path, monkeypatch, capsys, pares=sorted(runner.PAIRS),
            probe_result='unknown', com_tick=True)
        status = _ultimo_status(objetos)
        assert code == 6
        assert status['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()


@pytest.mark.asyncio
async def test_reconnect_pump_morto_probe_open_segue_rc6(
        tmp_path, monkeypatch, capsys):
    try:
        code, objetos, _ = await _rodar(
            tmp_path, monkeypatch, capsys, pares=sorted(runner.PAIRS),
            probe_result='open')
        status = _ultimo_status(objetos)
        assert code == 6
        assert status['status'] == 'feed_pump_failed'
    finally:
        runner._mercado_fechado_reset()
