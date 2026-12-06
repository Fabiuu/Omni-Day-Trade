# Testes de acumulo do set de mercado fechado no pump.
# Producao ainda sem as classes nomeadas: os testes devem ficar vermelhos.
import asyncio
import sys

sys.path.insert(0, '.')

import scripts.aceite_1_live_demo as runner
from tests.test_v22x36f_feed_api_ping import (
    _Cm,
    _FeedMinimo,
    _Relogio,
    _WsScript,
    _roda_ate_consumir,
    _time_frame,
)


def _frame_mercado_fechado(msg_type, symbol, echo_key):
    return {
        'error': {'code': 'MarketIsClosed', 'message': 'x'},
        'msg_type': msg_type,
        'echo_req': {echo_key: symbol},
    }


async def _roda_frames(feeds, frames, diag):
    relogio = _Relogio()
    ws = _WsScript([_time_frame()] + frames + [_time_frame()], relogio)
    task = asyncio.ensure_future(runner._feed_pump(
        feeds, {'stop': False},
        connect=lambda *a, **k: _Cm(ws),
        monotonic=relogio, utc=lambda: 1700000000.0, diag=diag))
    await _roda_ate_consumir(task, ws)


def test_tick_market_closed_acumula_e_diag_legado_igual():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxEURUSD': _FeedMinimo()}

    asyncio.run(_roda_frames(
        feeds,
        [_frame_mercado_fechado('ticks', 'frxEURUSD', 'ticks')],
        diag))

    assert runner._MERCADO_FECHADO_PARES == {'frxEURUSD'}
    assert diag['api_error_total'] == 1
    assert diag['api_error_ultimo'] == {
        'code': 'MarketIsClosed', 'msg_type': 'ticks'}
    assert not [k for k in diag if 'mercado' in k]
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_candles_market_closed_acumula():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxGBPJPY': _FeedMinimo()}

    asyncio.run(_roda_frames(
        feeds,
        [_frame_mercado_fechado('candles', 'frxGBPJPY', 'ticks_history')],
        diag))

    assert runner._MERCADO_FECHADO_PARES == {'frxGBPJPY'}
    assert diag['api_error_total'] == 1
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_mesmo_par_e_idempotente_erro_total_conta_todos():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxA': _FeedMinimo(), 'frxB': _FeedMinimo()}
    frames = [
        _frame_mercado_fechado('ticks', 'frxA', 'ticks'),
        _frame_mercado_fechado('ticks', 'frxA', 'ticks'),
        _frame_mercado_fechado('ticks', 'frxB', 'ticks'),
    ]

    asyncio.run(_roda_frames(feeds, frames, diag))

    assert runner._MERCADO_FECHADO_PARES == {'frxA', 'frxB'}
    assert diag['api_error_total'] == 3
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_outro_erro_nao_acumula():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxEURUSD': _FeedMinimo()}
    frame = {
        'error': {'code': 'RateLimit', 'message': 'x'},
        'msg_type': 'ticks',
        'echo_req': {'ticks': 'frxEURUSD'},
    }

    asyncio.run(_roda_frames(feeds, [frame], diag))

    assert runner._MERCADO_FECHADO_PARES == set()
    assert diag['api_error_total'] == 1
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_simbolo_fora_de_feeds_nao_acumula():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxEURUSD': _FeedMinimo()}
    frames = [_frame_mercado_fechado(
        'ticks', 'frxZZZZZZ', 'ticks')]

    asyncio.run(_roda_frames(feeds, frames, diag))

    assert runner._MERCADO_FECHADO_PARES == set()
    assert diag['api_error_total'] == 1
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_echo_req_invalido_nao_acumula_e_nao_levanta():
    runner._mercado_fechado_reset()
    diag = {}
    feeds = {'frxEURUSD': _FeedMinimo()}
    frames = [
        {
            'error': {'code': 'MarketIsClosed', 'message': 'x'},
            'msg_type': 'ticks',
        },
        {
            'error': {'code': 'MarketIsClosed', 'message': 'x'},
            'msg_type': 'ticks',
            'echo_req': 'x',
        },
        {
            'error': {'code': 'MarketIsClosed', 'message': 'x'},
            'msg_type': 'ticks',
            'echo_req': {'ticks': 123},
        },
    ]

    asyncio.run(_roda_frames(feeds, frames, diag))

    assert runner._MERCADO_FECHADO_PARES == set()
    assert diag['api_error_total'] == 3
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_diag_none_nao_impede_acumulo():
    runner._mercado_fechado_reset()
    feeds = {'frxEURUSD': _FeedMinimo()}
    frame = _frame_mercado_fechado('ticks', 'frxEURUSD', 'ticks')

    asyncio.run(_roda_frames(feeds, [frame], None))

    assert runner._MERCADO_FECHADO_PARES == {'frxEURUSD'}
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()


def test_reset_limpa_no_mesmo_objeto():
    runner._mercado_fechado_reset()
    runner._MERCADO_FECHADO_PARES.add('frxEURUSD')
    identidade = id(runner._MERCADO_FECHADO_PARES)

    runner._mercado_fechado_reset()

    assert runner._MERCADO_FECHADO_PARES == set()
    assert id(runner._MERCADO_FECHADO_PARES) == identidade


def test_ordem_nao_muda_resultado_e_nao_cobre_feeds():
    runner._mercado_fechado_reset()
    feeds = {f'frxP{i:02d}': _FeedMinimo() for i in range(25)}
    frames = [
        _frame_mercado_fechado('ticks', f'frxP{i:02d}', 'ticks')
        for i in range(24)
    ]
    diag = {}

    asyncio.run(_roda_frames(feeds, frames, diag))

    assert len(runner._MERCADO_FECHADO_PARES) == 24
    assert runner._MERCADO_FECHADO_PARES != set(feeds)
    runner._mercado_fechado_reset()
    assert runner._MERCADO_FECHADO_PARES == set()
