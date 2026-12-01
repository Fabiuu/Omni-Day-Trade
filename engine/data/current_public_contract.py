"""Pure reresponse boundary for the current public Options market API.

No network or legacy client reuse. The minimal request was accepted in the
2026-11-07 approved one-shot read. No subscriptions, auth, reconnects or orders.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from engine.models import Candle
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS


@dataclass(frozen=True)
class CurrentPublicConfig:
    endpoint: str = PUBLIC_OPTIONS_WS
    symbol: str = 'R_100'
    granularity_s: int = 60
    count: int = 3

    def __post_init__(self):
        if self.endpoint != PUBLIC_OPTIONS_WS or self.symbol != 'R_100':
            raise ValueError('current public R_100 endpoint only')
        if type(self.granularity_s) is not int or self.granularity_s != 60:
            raise ValueError('initial scope is 60 second candles')
        if type(self.count) is not int or not 1 <= self.count <= 3:
            raise ValueError('bounded initial request requires 1 to 3 candles')


def candle_request(config: CurrentPublicConfig, *, req_id: int = 1) -> dict:
    if not isinstance(config, CurrentPublicConfig) or type(req_id) is not int or req_id <= 0:
        raise ValueError('validated config and positive request ID required')
    # The deployed server rejected explicit subscribe:0/adjust_start_time:0.
    # Omit both optional fields; do not silently replace with subscription:1.
    return dict(ticks_history=config.symbol, count=config.count, end='latest',
                style='candles', granularity=config.granularity_s, req_id=req_id)


@dataclass(frozen=True)
class PublicCandleBatch:
    closed: tuple[Candle, ...]
    excluded_open_count: int
    received_count: int
    symbol_identity: str
    source_endpoint: str = PUBLIC_OPTIONS_WS
    broker_settlement_verified: bool = False


def parse_candles(response, *, config: CurrentPublicConfig, req_id: int,
                  received_at: datetime) -> PublicCandleBatch:
    expected = candle_request(config, req_id=req_id)
    if not isinstance(received_at, datetime) or received_at.tzinfo is None or received_at.utcoffset() is None:
        raise ValueError('explicit receipt timezone required')
    now = received_at.astimezone(timezone.utc).timestamp()
    if not isinstance(response, dict) or response.get('error') is not None:
        raise ValueError('API error or invalid response')
    if response.get('msg_type') != 'candles' or type(response.get('req_id')) is not int or response['req_id'] != req_id:
        raise ValueError('response type or correlation mismatch')
    # No perpetual subscription is accepted by a one-shot reader.
    if 'subscription' in response:
        raise ValueError('unexpected subscription in one-shot response')
    echo = response.get('echo_req')
    if not isinstance(echo, dict):
        raise ValueError('echo required to verify symbol and request context')
    for key, value in expected.items():
        if type(echo.get(key)) is not type(value) or echo.get(key) != value:
            raise ValueError('echo request mismatch')
    identity = 'request_and_echo'
    rows = response.get('candles')
    if not isinstance(rows, list) or not 0 < len(rows) <= config.count:
        raise ValueError('missing, empty or excessive candles')
    closed=[];excluded=0;last=-1
    for row in rows:
        if not isinstance(row, dict) or not all(k in row for k in ('epoch','open','high','low','close')):
            raise ValueError('missing candle fields')
        epoch=row['epoch']
        if type(epoch) is not int or epoch < 0 or epoch % config.granularity_s or epoch <= last or epoch > now:
            raise ValueError('invalid, future, duplicate or unordered epoch')
        prices=[row[k] for k in ('open','high','low','close')]
        if any(isinstance(p,bool) or not isinstance(p,(int,float)) or p <= 0 or p > 1e308 or not math.isfinite(p) for p in prices):
            raise ValueError('nonfinite or invalid price')
        o,h,l,c=prices
        if not l <= min(o,c) <= max(o,c) <= h:
            raise ValueError('invalid OHLC')
        last=epoch
        if epoch+config.granularity_s <= now:
            closed.append(Candle(config.symbol,config.granularity_s,epoch,o,h,l,c))
        else:
            excluded+=1
    return PublicCandleBatch(tuple(closed),excluded,len(rows),identity)
