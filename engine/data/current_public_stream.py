"""Bounded offline R_100 stream state. No sockets, disk writes, orders or timers.

Transport and resource watchdogs are separate. This class cannot activate a feed.
Local tick candles are never broker settlement evidence. A failure latches state.
"""
from collections import deque
from dataclasses import dataclass
import json
import math


class StreamStopped(ValueError):
    pass


@dataclass(frozen=True)
class LocalTickCandle:
    epoch: int
    open: float
    high: float
    low: float
    close: float
    symbol: str = 'R_100'
    granularity_s: int = 60
    source: str = 'current_public_tick_aggregate'
    broker_settlement_verified: bool = False


def tick_subscription_request():
    return {'ticks': 'R_100', 'subscribe': 1, 'req_id': 2}


class BoundedTickState:
    MAX_FRAMES = 2000
    MAX_BYTES = 5 * 1024 * 1024
    MAX_FRAME_BYTES = 65536

    def __init__(self):
        self.ticks = deque(maxlen=512)
        self.closed = deque(maxlen=600)
        self.frames = 0
        self.bytes = 0
        self.subscription_id = None
        self.stopped_reason = None
        self.last_epoch = None
        self.last_received_monotonic = None
        self.started_monotonic = None
        self._epoch = None
        self._ohlc = None
        self._partial = True

    def _stop(self, reason):
        self.stopped_reason = reason
        raise StreamStopped(reason)

    def _active(self):
        if self.stopped_reason is not None:
            raise StreamStopped(self.stopped_reason)

    def check_idle(self, *, monotonic_now):
        self._active()
        if not isinstance(monotonic_now, (int, float)) or isinstance(monotonic_now, bool) or not math.isfinite(monotonic_now):
            self._stop('invalid_monotonic_clock')
        if self.last_received_monotonic is not None:
            elapsed = monotonic_now - self.last_received_monotonic
            if elapsed < 0:
                self._stop('monotonic_clock_reversed')
            if elapsed >= 10:
                self._stop('stale_stream')
        if self.started_monotonic is not None and monotonic_now - self.started_monotonic >= 600:
            self._stop('pilot_duration_limit')

    def ingest(self, raw, *, received_epoch, monotonic_now):
        self.check_idle(monotonic_now=monotonic_now)
        if self.frames >= self.MAX_FRAMES:
            self._stop('frame_limit')
        if not isinstance(raw, (str, bytes)):
            self._stop('invalid_frame_type')
        # Check length before encoding a potentially unbounded string.
        if len(raw) > self.MAX_FRAME_BYTES:
            self._stop('frame_size_limit')
        size = len(raw.encode('utf-8') if isinstance(raw, str) else raw)
        if size > self.MAX_FRAME_BYTES or self.bytes + size > self.MAX_BYTES:
            self._stop('byte_limit')
        self.frames += 1
        self.bytes += size
        if not isinstance(received_epoch, (int, float)) or isinstance(received_epoch, bool) or not math.isfinite(received_epoch):
            self._stop('invalid_receipt_clock')
        try:
            response = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            self._stop('invalid_json')
        if not isinstance(response, dict) or response.get('error') is not None:
            self._stop('api_error_or_shape')
        if response.get('msg_type') != 'tick' or type(response.get('req_id')) is not int or response['req_id'] != 2:
            self._stop('response_correlation')
        echo = response.get('echo_req')
        if not isinstance(echo, dict) or any(type(echo.get(k)) is not type(v) or echo[k] != v for k,v in tick_subscription_request().items()):
            self._stop('echo_mismatch')
        sub = response.get('subscription')
        if not isinstance(sub, dict) or not isinstance(sub.get('id'), str) or not 1 <= len(sub['id']) <= 256:
            self._stop('missing_subscription_id')
        if self.subscription_id is not None and sub['id'] != self.subscription_id:
            self._stop('subscription_changed')
        tick = response.get('tick')
        if not isinstance(tick, dict) or tick.get('symbol') != 'R_100':
            self._stop('tick_symbol')
        epoch, quote = tick.get('epoch'), tick.get('quote')
        if type(epoch) is not int or epoch < 0:
            self._stop('tick_epoch')
        if isinstance(quote, bool) or not isinstance(quote, (int,float)) or quote <= 0 or quote > 1e308 or not math.isfinite(quote):
            self._stop('tick_quote')
        if not -2 <= received_epoch - epoch <= 10:
            self._stop('tick_age')
        if self.last_epoch is not None:
            if epoch <= self.last_epoch:
                self._stop('duplicate_or_out_of_order')
            if epoch - self.last_epoch > 10:
                self._stop('tick_gap')
        self.subscription_id = sub['id']
        if self.started_monotonic is None:
            self.started_monotonic = monotonic_now
        self.last_epoch = epoch
        self.last_received_monotonic = monotonic_now
        self.ticks.append((epoch,quote))
        bucket = epoch - epoch % 60
        finalized = None
        if self._epoch is None:
            self._epoch, self._ohlc = bucket, [quote]*4
            # First minute is always partial, including an apparent boundary tick.
        elif bucket == self._epoch:
            self._ohlc[1] = max(self._ohlc[1], quote)
            self._ohlc[2] = min(self._ohlc[2], quote)
            self._ohlc[3] = quote
        else:
            if not self._partial:
                finalized = LocalTickCandle(self._epoch,*self._ohlc)
                self.closed.append(finalized)
            self._epoch, self._ohlc, self._partial = bucket, [quote]*4, False
        return finalized
