"""v22x37f: detector por par atras de flag (default OFF)."""
import asyncio
import json
import time

import scripts.aceite_1_live_demo as runner
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS
from engine.deriv.reconexao import ReconnectPolicy

NOW = 1700000040


def _mk():
    from tests.test_v22m2f3_reconnect_reset import _policy as p
    return p()


def _tick(f, sub='fixture'):
    return json.dumps(dict(msg_type='tick', req_id=2,
                           echo_req=f.requests()[1],
                           subscription=dict(id=sub),
                           tick=dict(symbol=f.config.symbol, epoch=NOW,
                                     quote=1.2)))


def _seed(f):
    f.ingest_tick(_tick(f), received_epoch=NOW,
                  monotonic_now=time.monotonic())


def _cena(par_stale_s):
    a, b = ForexPublicFeed(PAIRS[0]), ForexPublicFeed(PAIRS[1])
    chamadas = []
    diag = {}

    async def pump(feeds, stop_flag, diag=None, **kw):
        chamadas.append(1)
        if len(chamadas) == 1:
            _seed(feeds[PAIRS[0]])
            _seed(feeds[PAIRS[1]])
            # PAIRS[1] segue ticando; PAIRS[0] cala
            for i in range(40):
                await asyncio.sleep(0.05)
                feeds[PAIRS[1]].last_mono = time.monotonic()
            return 'sem-corte'
        return 'volta'

    out = asyncio.run(runner._feed_pump_supervised(
        {PAIRS[0]: a, PAIRS[1]: b}, {'stop': False}, pump=pump,
        policy=_mk(), diag=diag, watchdog_s=30.0,
        par_stale_s=par_stale_s))
    return out, diag


def test_desligado_nao_corta_par_mudo():
    out, diag = _cena(None)
    assert out == 'sem-corte'


def test_ligado_corta_par_mudo_e_reconecta():
    out, diag = _cena(0.3)
    assert out == 'volta'
    assert diag['reconnect_attempts'][0]['error_class'] == '_FeedTickSilence'


def test_flag_default_off_e_validada():
    import argparse
    src = open(runner.__file__, encoding='utf-8').read()
    assert "'--feed-par-stale-s', type=float, default=None" in src
    assert "par_stale_s=getattr(args, 'feed_par_stale_s', None)" in src
