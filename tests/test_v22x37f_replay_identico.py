"""v22x37f P1 (decisão registrada): tick IDENTICO (mesmo epoch e mesma cotacao) na
1a frame de uma conexao nova e idempotente; o resto continua fail-closed."""
import json

import pytest

from engine.data.current_public_stream import StreamStopped
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS

NOW = 1700000040


def _raw(f, epoch, quote=1.2, sub='s1'):
    return json.dumps(dict(
        msg_type='tick', req_id=2, echo_req=f.requests()[1],
        subscription=dict(id=sub),
        tick=dict(symbol=f.config.symbol, epoch=epoch, quote=quote)))


def _ing(f, epoch, quote=1.2, sub='s1', mono=100.0):
    f.ingest_tick(_raw(f, epoch, quote, sub), received_epoch=max(NOW, epoch),
                  monotonic_now=mono)


def _feed_reconectado():
    f = ForexPublicFeed(PAIRS[0])
    _ing(f, NOW)
    f.reset_para_reconnect()
    return f


def test_replay_identico_na_1a_frame_e_ignorado():
    f = _feed_reconectado()
    _ing(f, NOW, 1.2, sub='s2', mono=105.0)
    assert f.replays_identicos == 1 and f.dups_blocked == 0
    assert len(f.ticks) == 1                # nao virou tick novo
    assert f.last_mono is None              # frescor NAO renovado
    assert f.subscription_id == 's2' and f.frames == 1
    # tick novo seguinte entra normal
    _ing(f, NOW + 1, 1.3, sub='s2', mono=106.0)
    assert len(f.ticks) == 2 and f.last_mono == 106.0


def test_mesmo_epoch_cotacao_diferente_continua_bloqueado():
    f = _feed_reconectado()
    with pytest.raises(StreamStopped):
        _ing(f, NOW, 1.25, sub='s2')
    assert f.dups_blocked == 1 and f.replays_identicos == 0


def test_epoch_menor_continua_bloqueado():
    f = _feed_reconectado()
    with pytest.raises(StreamStopped):
        _ing(f, NOW - 1, 1.2, sub='s2')
    assert f.dups_blocked == 1


def test_identico_fora_da_1a_frame_continua_bloqueado():
    f = _feed_reconectado()
    _ing(f, NOW + 1, 1.3, sub='s2')
    with pytest.raises(StreamStopped):
        _ing(f, NOW + 1, 1.3, sub='s2')


def test_identico_sem_reconexao_continua_bloqueado():
    f = ForexPublicFeed(PAIRS[0])
    _ing(f, NOW)
    with pytest.raises(StreamStopped):
        _ing(f, NOW)
    assert f.dups_blocked == 1 and f.replays_identicos == 0
