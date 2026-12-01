"""NO_BUY feed observer. Preserves ingress clocks, not broker authenticity.

Reuses ForexPublicFeed parsing/correlation/freshness and owns its local feed.
No network, credentials, source permission, account or order capability.
"""
from dataclasses import asdict,dataclass
from datetime import datetime
import hashlib
import json
import math
from engine.data.forex_public_feed import ForexPublicFeed


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _mono(value):
    if type(value) not in (int,float) or not math.isfinite(value) or value<0:
        raise ValueError('finite_monotonic_receipt_required')


@dataclass(frozen=True)
class ObservedFeedReceipt:
    canonical_json: str
    digest: str
    execution_allowed: bool=False
    purchase_allowed: bool=False


class ObservedForexFeed:
    def __init__(self,symbol,*,duration_s=1200,history_count=100):
        self.__feed=ForexPublicFeed(symbol,duration_s=duration_s,history_count=history_count)
        self.__candle=None
        self.__tick=None
        self.__last_mono=None

    def requests(self):return self.__feed.requests()

    def _clock(self,now):
        _mono(now)
        if self.__last_mono is not None and now<self.__last_mono:
            raise ValueError('observed_feed_clock_regressed')
        self.__last_mono=now

    def ingest_candles(self,response,*,received_at,received_mono):
        self._clock(received_mono)
        if not isinstance(received_at,datetime) or received_at.tzinfo is None or received_at.utcoffset() is None:
            raise ValueError('explicit_utc_receipt_required')
        if self.__candle is not None and received_at.timestamp()*1000<self.__candle['received_ms']:
            raise ValueError('candle_receipt_clock_regressed')
        batch=self.__feed.ingest_candles(response,received_at)
        self.__candle=dict(received_ms=int(received_at.timestamp()*1000),received_mono=received_mono,
            response_digest=_digest(response),batch_digest=_digest(asdict(batch)))
        return batch

    def ingest_tick(self,raw,*,received_epoch,received_mono):
        self._clock(received_mono)
        if type(raw) not in (str,bytes):raise ValueError('tick_frame_required')
        if self.__tick is not None and received_epoch*1000<self.__tick['received_ms']:
            raise ValueError('tick_receipt_clock_regressed')
        self.__feed.ingest_tick(raw,received_epoch=received_epoch,monotonic_now=received_mono)
        data=raw.encode() if type(raw) is str else raw
        self.__tick=dict(received_ms=int(received_epoch*1000),received_mono=received_mono,
            response_digest=hashlib.sha256(data).hexdigest())

    def snapshot(self,*,now_epoch,now_mono):
        self._clock(now_mono)
        view=self.__feed.snapshot(now_epoch,now_mono)
        if view['snapshot_status']!='available' or self.__candle is None or self.__tick is None:
            raise ValueError('observed_feed_unavailable')
        now_ms=int(now_epoch*1000)
        for receipt in (self.__candle,self.__tick):
            if not 0<=now_ms-receipt['received_ms']<=60000 or not 0<=now_mono-receipt['received_mono']<=60:
                raise ValueError('observed_receipt_stale')
        batch=view['candle_batch']
        if _digest(asdict(batch))!=self.__candle['batch_digest']:
            raise ValueError('observed_batch_changed')
        last=batch.closed[-1]
        payload=dict(symbol=self.__feed.config.symbol,environment='demo_analysis',
            source_endpoint=batch.source_endpoint,symbol_identity=batch.symbol_identity,
            checked_ms=now_ms,checked_mono=now_mono,candle_close_ms=(last.epoch+60)*1000,
            candle_receipt=self.__candle,tick_receipt=self.__tick,
            candle_age_s=view['candle_age_s'],tick_age_s=view['tick_age_s'],closed_count=len(batch.closed),
            candles=[asdict(c) for c in batch.closed],
            source_authenticity_verified=False,account_identity_verified=False,
            broker_settlement_verified=False,research_only=True,
            execution_allowed=False,purchase_allowed=False)
        canonical=json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False)
        return ObservedFeedReceipt(canonical,hashlib.sha256(canonical.encode()).hexdigest())


    def indicators(self,*,now_epoch,now_mono):
        """Existing deterministic calculations tied to this exact ingress receipt.

        Snapshot and calculation are synchronous. This does not make research
        data an executable source or a verified account snapshot.
        """
        from engine.signals.indicators import compute_indicators,detect_regime
        receipt=self.snapshot(now_epoch=now_epoch,now_mono=now_mono)
        source=json.loads(receipt.canonical_json)
        batch=self.__feed.batch
        if batch is None or len(batch.closed)<50:
            raise ValueError('observed_indicators_insufficient_candles')
        values=compute_indicators(list(batch.closed))
        if type(values) is not dict or not values or any(type(v) not in (int,float) or not math.isfinite(v) for v in values.values()):
            raise ValueError('observed_indicators_unavailable')
        regime=detect_regime(list(batch.closed),values)
        if _digest(asdict(batch))!=source['candle_receipt']['batch_digest']:
            raise ValueError('observed_batch_changed_during_indicators')
        payload=dict(symbol=source['symbol'],environment='demo_analysis',
            indicators=values,close=batch.closed[-1].close,regime=regime.value,
            calculation='engine.signals.indicators.compute_indicators',
            parent_feed_digest=receipt.digest,parent_feed_receipt=source,
            checked_ms=source['checked_ms'],checked_mono=source['checked_mono'],
            source_authenticity_verified=False,account_identity_verified=False,
            research_only=True,execution_allowed=False,purchase_allowed=False)
        canonical=json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False)
        return ObservedFeedReceipt(canonical,hashlib.sha256(canonical.encode()).hexdigest())
