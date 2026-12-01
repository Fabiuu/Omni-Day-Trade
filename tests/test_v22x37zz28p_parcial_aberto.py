import pytest
from engine.data.current_public_stream import StreamStopped
from tests.test_aceite1_fixes_driver import (
    _feed_verified, _real_closed_frame, _REAL_RECEIVED, _REAL_CLOSED_OC)
from engine.data.forex_public_feed import ForexPublicFeed

ENV = 'ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO'


def test_default_legado_aberto_fatal(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    f = _feed_verified('open')
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)


def test_optin_aberto_pula_conta_e_loga(monkeypatch):
    monkeypatch.setenv(ENV, '1')
    f = _feed_verified('open')
    batch = f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)
    assert [c.epoch for c in batch.closed] == [e for e, _, _ in _REAL_CLOSED_OC[1:]]
    assert f.rejected_candle_rows == 1
    assert f.last_candle_rejection == {'reason': 'unaligned_epoch',
                                       'epoch': 1795207514, 'count': 1,
                                       'mercado': 'open'}


def test_optin_sem_agenda_tolera_e_marca_desconhecido(monkeypatch):
    monkeypatch.setenv(ENV, '1')
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)
    assert f.last_candle_rejection['mercado'] == 'desconhecido'


def test_optin_divergente_segue_fatal(monkeypatch):
    monkeypatch.setenv(ENV, '1')
    from tests.test_aceite1_fixes_driver import _FRI_SCHED
    f = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=100)
    f.apply_market_schedule(days=[_FRI_SCHED], active_open=True,
                            now_epoch=1795213514)
    with pytest.raises(StreamStopped, match='invalid_candles'):
        f.ingest_candles(_real_closed_frame(), _REAL_RECEIVED)


def test_optin_segunda_ou_meio_ou_ohlc_ruim_fatal(monkeypatch):
    monkeypatch.setenv(ENV, '1')
    ok = dict(open=1.0, high=1.1, low=0.9, close=1.05)
    casos = [
        [dict(epoch=1795207514, **ok), dict(epoch=1795207533, **ok)],
        [dict(epoch=1795207560, **ok), dict(epoch=1795207577, **ok),
         dict(epoch=1795207620, **ok)],
        [dict(epoch=1795207514, open=1.0, high=0.5, low=0.9, close=1.05),
         dict(epoch=1795207560, **ok)],
    ]
    for rows in casos:
        f = _feed_verified('open')
        fr = _real_closed_frame()
        fr['candles'] = rows
        with pytest.raises(StreamStopped, match='invalid_candles'):
            f.ingest_candles(fr, _REAL_RECEIVED)
