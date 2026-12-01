"""v22x37h: gap longo + invalid_candles = retry unico do snapshot completo
com merge fail-closed (ponta a ponta no feed, sem rede)."""
import sys
from datetime import datetime, timezone
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS  # noqa
from engine.data.current_public_stream import StreamStopped  # noqa
from test_forex_public_feed import history_frame, NOW  # noqa


def _dt(t):
    return datetime.fromtimestamp(t, timezone.utc)


def test_gap_longo_incremental_invalido_retry_snapshot_funde():
    f = ForexPublicFeed(PAIRS[0], history_count=100)
    f.ingest_candles(history_frame(f), _dt(NOW))
    antes = f.batch.closed
    agora = NOW + 600  # 10 min sem ingestao (gap longo)
    inc = history_frame(f, agora)  # pede count=2
    inc['echo_req']['count'] = 100  # resposta incompativel: invalid_candles
    with pytest.raises(StreamStopped):
        f.ingest_candles(inc, _dt(agora))
    assert f.stopped_reason == 'invalid_candles'
    assert f.batch.closed == antes  # nada mutado na falha
    rq = f.retry_snapshot_unico()
    assert rq is not None and rq['count'] == 100
    ep0 = agora - agora % 60  # snapshot completo count=100 (eco = rq)
    snap = dict(msg_type='candles', req_id=1, echo_req=rq, candles=[
        dict(epoch=ep0 - 60 * i, open=1., high=2., low=.5, close=1.1)
        for i in range(99, -1, -1)])
    f.ingest_candles(snap, _dt(agora))
    ep = [c.epoch for c in f.batch.closed]
    assert len(ep) == 100 and all(b - a == 60 for a, b in zip(ep, ep[1:]))
    assert ep[-1] >= antes[-1].epoch + 600 - 60  # gap coberto pelo historico


def test_retry_com_resposta_ainda_invalida_para_igual_hoje():
    f = ForexPublicFeed(PAIRS[0], history_count=100)
    f.ingest_candles(history_frame(f), _dt(NOW))
    agora = NOW + 600
    inc = history_frame(f, agora)
    inc['echo_req']['count'] = 100
    with pytest.raises(StreamStopped):
        f.ingest_candles(inc, _dt(agora))
    assert f.retry_snapshot_unico() is not None
    ruim = dict(msg_type='candles', req_id=1, echo_req=dict(
        history_frame(f, agora)['echo_req'], ticks_history=PAIRS[1]),
        candles=[])  # identidade errada
    with pytest.raises(StreamStopped):
        f.ingest_candles(ruim, _dt(agora))
    assert f.retry_snapshot_unico() is None  # segunda falha: para
