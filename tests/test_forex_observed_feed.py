from dataclasses import FrozenInstanceError
from datetime import datetime,timezone
import json
import pytest
from engine.data.forex_observed_feed import ObservedForexFeed
from engine.data.current_public_stream import StreamStopped
from test_forex_public_feed import history_frame,NOW


def tick(feed,at=NOW):
    return json.dumps(dict(msg_type='tick',req_id=2,echo_req=feed.requests()[1],subscription=dict(id='fixture'),
        tick=dict(symbol='frxEURUSD',epoch=at,quote=1.2)))


def seed(feed,at=NOW,mono=100):
    feed.ingest_candles(history_frame(feed,at),received_at=datetime.fromtimestamp(at,timezone.utc),received_mono=mono)
    feed.ingest_tick(tick(feed,at),received_epoch=at,received_mono=mono)


def test_correlated_actual_ingress_receipts_and_batch_no_authenticity_claim():
    feed=ObservedForexFeed('frxEURUSD');seed(feed)
    result=feed.snapshot(now_epoch=NOW,now_mono=100)
    row=json.loads(result.canonical_json)
    assert row['closed_count']==99 and row['candle_close_ms']==NOW*1000
    assert row['candle_receipt']['received_ms']==row['tick_receipt']['received_ms']==NOW*1000
    assert row['candle_receipt']['received_mono']==row['tick_receipt']['received_mono']==100
    assert len(row['candle_receipt']['response_digest'])==len(result.digest)==64
    assert row['source_authenticity_verified'] is row['account_identity_verified'] is False
    assert row['execution_allowed'] is row['purchase_allowed'] is False
    assert row['research_only'] is True
    with pytest.raises(FrozenInstanceError):result.digest='changed'
    assert all(not hasattr(feed,name) for name in ('buy','call','request','ws','authorize'))


def test_snapshot_never_renews_original_receipt_clocks():
    feed=ObservedForexFeed('frxEURUSD');seed(feed)
    first=json.loads(feed.snapshot(now_epoch=NOW,now_mono=100).canonical_json)
    later=json.loads(feed.snapshot(now_epoch=NOW+59,now_mono=159).canonical_json)
    assert first['candle_receipt']==later['candle_receipt']
    assert first['tick_receipt']==later['tick_receipt']
    with pytest.raises(ValueError):feed.snapshot(now_epoch=NOW+60.001,now_mono=160.001)


def test_repeated_old_candle_response_does_not_make_candle_new():
    feed=ObservedForexFeed('frxEURUSD');seed(feed)
    # Re-delivery preserves old close epoch. New arrival alone is not freshness.
    feed.ingest_candles(history_frame(feed,NOW),received_at=datetime.fromtimestamp(NOW+61,timezone.utc),received_mono=161)
    feed.ingest_tick(tick(feed,NOW+61),received_epoch=NOW+61,received_mono=161)
    row=json.loads(feed.snapshot(now_epoch=NOW+61,now_mono=161).canonical_json)
    assert row['candle_close_ms']==(NOW+60)*1000  # formerly open candle legitimately closed
    feed.ingest_tick(tick(feed,NOW+121),received_epoch=NOW+121,received_mono=221)
    with pytest.raises(ValueError,match='unavailable'):feed.snapshot(now_epoch=NOW+121,now_mono=221)


def test_new_minute_receipts_and_merged_history_stay_bound():
    feed=ObservedForexFeed('frxEURUSD');seed(feed)
    seed(feed,NOW+60,160)
    row=json.loads(feed.snapshot(now_epoch=NOW+60,now_mono=160).canonical_json)
    assert row['closed_count']==100 and row['candle_close_ms']==(NOW+60)*1000
    assert row['candle_receipt']['received_ms']==(NOW+60)*1000


@pytest.mark.parametrize('kind',['mono','utc','echo','tick','missing','bool'])
def test_bad_or_missing_receipt_fails_closed(kind):
    feed=ObservedForexFeed('frxEURUSD')
    if kind=='missing':
        with pytest.raises(ValueError,match='unavailable'):feed.snapshot(now_epoch=NOW,now_mono=100)
        return
    seed(feed)
    if kind=='mono':
        with pytest.raises(ValueError):feed.snapshot(now_epoch=NOW,now_mono=99)
    elif kind=='utc':
        with pytest.raises(ValueError):feed.ingest_candles(history_frame(feed),received_at=datetime.fromtimestamp(NOW-1,timezone.utc),received_mono=101)
    elif kind=='bool':
        with pytest.raises(ValueError):feed.snapshot(now_epoch=NOW,now_mono=True)
    elif kind=='echo':
        frame=history_frame(feed,NOW+60);frame['echo_req']['ticks_history']='frxGBPUSD'
        with pytest.raises(StreamStopped):feed.ingest_candles(frame,received_at=datetime.fromtimestamp(NOW+60,timezone.utc),received_mono=160)
    else:
        with pytest.raises(StreamStopped):feed.ingest_tick(tick(feed,NOW),received_epoch=NOW+1,received_mono=101)
