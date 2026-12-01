from datetime import datetime,timezone
import hashlib
import json
import math
import pytest
from engine.data.forex_observed_feed import ObservedForexFeed
from engine.models import Candle
from engine.signals.indicators import compute_indicators,detect_regime
from test_forex_observed_feed import tick,NOW


def populated(count=100):
    feed=ObservedForexFeed('frxEURUSD',history_count=count)
    rows=[]
    for index in range(count):
        price=1.1+index*.0001+math.sin(index/3)*.0002
        rows.append(dict(epoch=NOW-60*(count-index),open=price,high=price+.0004,low=price-.0003,close=price+.0001))
    response=dict(msg_type='candles',req_id=1,echo_req=feed.requests()[0],candles=rows)
    feed.ingest_candles(response,received_at=datetime.fromtimestamp(NOW,timezone.utc),received_mono=100)
    feed.ingest_tick(tick(feed),received_epoch=NOW,received_mono=100)
    return feed,rows


def test_existing_indicator_calculation_is_bound_to_exact_feed_receipt():
    feed,rows=populated()
    result=feed.indicators(now_epoch=NOW,now_mono=100)
    payload=json.loads(result.canonical_json);source=payload['parent_feed_receipt']
    candles=[Candle('frxEURUSD',60,**r) for r in rows]
    expected=compute_indicators(candles)
    assert payload['indicators']==expected
    assert payload['regime']==detect_regime(candles,expected).value
    canonical=json.dumps(source,sort_keys=True,separators=(',',':'),allow_nan=False)
    assert payload['parent_feed_digest']==hashlib.sha256(canonical.encode()).hexdigest()
    assert result.digest==hashlib.sha256(result.canonical_json.encode()).hexdigest()
    assert source['candle_receipt']['received_ms']==NOW*1000
    assert payload['source_authenticity_verified'] is payload['account_identity_verified'] is False
    assert payload['research_only'] is True and payload['purchase_allowed'] is False
    assert result.execution_allowed is result.purchase_allowed is False


def test_repeated_calculation_keeps_input_clocks_and_values():
    feed,_=populated()
    first=json.loads(feed.indicators(now_epoch=NOW,now_mono=100).canonical_json)
    second=json.loads(feed.indicators(now_epoch=NOW+30,now_mono=130).canonical_json)
    assert first['indicators']==second['indicators']
    assert first['parent_feed_receipt']['candle_receipt']==second['parent_feed_receipt']['candle_receipt']
    assert second['checked_ms']==(NOW+30)*1000
    with pytest.raises(ValueError):feed.indicators(now_epoch=NOW+61,now_mono=161)


def test_insufficient_history_never_uses_partial_proxy():
    feed,_=populated(3)
    with pytest.raises(ValueError,match='insufficient_candles'):
        feed.indicators(now_epoch=NOW,now_mono=100)


def test_nonfinite_calculation_or_changed_batch_fail_closed(monkeypatch):
    import engine.signals.indicators as module
    feed,_=populated()
    monkeypatch.setattr(module,'compute_indicators',lambda _:dict(rsi_14=float('nan')))
    with pytest.raises(ValueError,match='unavailable'):
        feed.indicators(now_epoch=NOW,now_mono=100)
