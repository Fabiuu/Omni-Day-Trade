"""v22x4 (decisão registrada): backoff consciente de rate limit da Deriv.

Falha na fase connect ou HTTP 429 no handshake = Deriv limitando; o
supervisor aplica um piso maior (default 30s no runner) em vez do
backoff curto 1-4s que martela o endpoint. rate_limit_piso_s=None =
legado byte-identico.
"""
import asyncio

import pytest

import scripts.aceite_1_live_demo as runner
from engine.deriv.reconexao import ReconnectPolicy


def _policy():
    return ReconnectPolicy(base_delay=1.0, max_delay=4.0,
                           max_attempts=3, jitter='none')


def _pump_com_diag(falhas, marca):
    """pump fake: falha 'falhas' vezes gravando 'marca' no diag."""
    chamadas = {'n': 0}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= falhas:
            if diag is not None:
                diag.clear()
                diag.update(marca)
            raise ConnectionError('queda')
        return 'ok'

    return pump, chamadas


def _roda(pump, piso):
    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    out = asyncio.run(runner._feed_pump_supervised(
        {}, {'stop': False}, pump=pump, policy=_policy(),
        sleep=sleep_fake, diag={}, rate_limit_piso_s=piso))
    return out, esperas


def test_fase_connect_aplica_piso():
    pump, _ = _pump_com_diag(1, {'phase': 'connect',
                                 'exception': 'ConnectionError'})
    out, esperas = _roda(pump, 30.0)
    assert out == 'ok' and esperas == [30.0]


def test_http_429_aplica_piso_mesmo_em_recv():
    pump, _ = _pump_com_diag(1, {'phase': 'recv', 'http_status': 429,
                                 'exception': 'InvalidStatus'})
    out, esperas = _roda(pump, 30.0)
    assert out == 'ok' and esperas == [30.0]


def test_recv_sem_429_sem_piso():
    pump, _ = _pump_com_diag(1, {'phase': 'recv', 'close_code': 1006,
                                 'exception': 'ConnectionClosed'})
    out, esperas = _roda(pump, 30.0)
    assert out == 'ok' and esperas == [1.0]


def test_piso_none_legado_byte_identico():
    pump, _ = _pump_com_diag(1, {'phase': 'connect',
                                 'exception': 'ConnectionError'})
    out, esperas = _roda(pump, None)
    assert out == 'ok' and esperas == [1.0]


def test_piso_invalido_falha_fechado():
    pump, _ = _pump_com_diag(0, {})
    with pytest.raises(ValueError):
        _roda(pump, 0)
    with pytest.raises(ValueError):
        _roda(pump, '30')
