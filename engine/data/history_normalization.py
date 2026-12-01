"""Read-only CSV OHLC normalization. Schema is explicit, never guessed as DTrader."""
from __future__ import annotations
import csv
from dataclasses import dataclass,asdict
from datetime import datetime,timezone
from hashlib import sha256
import io,json,math,re
from zoneinfo import ZoneInfo
from engine.models import Candle

MAX_BYTES=32*1024*1024
MAX_ROWS=100000
MARKETS={'R_100':'synthetic_index','R_75':'synthetic_index','R_50':'synthetic_index',
         'EURUSD':'forex'}
FIELDS={'timestamp','open','high','low','close'}

@dataclass(frozen=True)
class HistorySchema:
    symbol: str
    asset_class: str
    granularity_s: int
    columns: dict
    timestamp_format: str  # epoch_s / epoch_ms / iso8601
    timezone: str | None = None
    delimiter: str = ','
    decimal_mark: str = '.'
    timestamp_semantics: str = 'bar_open'


def _time(value,schema):
    if schema.timestamp_format in ('epoch_s','epoch_ms'):
        if not re.fullmatch(r'[0-9]{1,16}',value):raise ValueError('integer epoch required')
        n=int(value)
        if schema.timestamp_format=='epoch_ms':
            if n%1000:raise ValueError('subsecond candle timestamp rejected')
            n//=1000
        return n
    if schema.timestamp_format!='iso8601':raise ValueError('unsupported timestamp format')
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.microsecond:raise ValueError('subsecond candle timestamp rejected')
    if dt.tzinfo is None:
        if not schema.timezone:raise ValueError('naive timestamps require explicit timezone')
        zone=ZoneInfo(schema.timezone)
        first=dt.replace(tzinfo=zone,fold=0);second=dt.replace(tzinfo=zone,fold=1)
        if first.utcoffset()!=second.utcoffset():raise ValueError('ambiguous/nonexistent local timestamp needs explicit offset')
        if first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=dt:
            raise ValueError('nonexistent local timestamp')
        dt=first
    return int(dt.timestamp())


def normalize_csv(data: bytes, schema: HistorySchema, *, as_of:datetime, source_ref:str):
    if not isinstance(data,bytes) or len(data)>MAX_BYTES:raise ValueError('bounded bytes required')
    if as_of.tzinfo is None:raise ValueError('aware as_of required')
    if MARKETS.get(schema.symbol)!=schema.asset_class:raise ValueError('explicit supported market required')
    if type(schema.granularity_s) is not int or not 60<=schema.granularity_s<=86400 or schema.granularity_s%60:
        raise ValueError('minute-aligned bounded granularity required')
    if schema.timestamp_semantics!='bar_open':raise ValueError('only explicitly bar-open timestamps supported')
    if schema.timestamp_format not in ('epoch_s','epoch_ms','iso8601'):raise ValueError('timestamp format required')
    if set(schema.columns)!=FIELDS or len(set(schema.columns.values()))!=5:raise ValueError('five distinct explicit columns required')
    if schema.delimiter not in (',',';','\t') or schema.decimal_mark not in ('.',',') or schema.delimiter==schema.decimal_mark:
        raise ValueError('explicit unambiguous delimiter/decimal mark required')
    if not isinstance(source_ref,str) or not 1<=len(source_ref)<=300 or any(x in source_ref.lower() for x in ('api_key=','token=','password=')):
        raise ValueError('nonsecret source reference required')
    reader=csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline=''),delimiter=schema.delimiter,strict=True)
    names=reader.fieldnames
    if not names or len(names)!=len(set(names)) or not set(schema.columns.values())<=set(names):raise ValueError('missing/duplicate CSV columns')
    cutoff=int(as_of.timestamp());closed=[];open_count=0;previous=None;count=0
    for row in reader:
        count+=1
        if count>MAX_ROWS:raise ValueError('row bound exceeded')
        if None in row or any(v is None for v in row.values()):raise ValueError('malformed CSV row')
        stamp=_time(row[schema.columns['timestamp']],schema)
        if stamp<0 or stamp>cutoff or stamp%60:raise ValueError('future/negative/nonaligned bar timestamp')
        if previous is not None and stamp<=previous:raise ValueError('duplicate/unordered timestamp')
        previous=stamp
        prices=[]
        for key in ('open','high','low','close'):
            raw=row[schema.columns[key]].replace(schema.decimal_mark,'.')
            if len(raw)>64 or not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',raw):
                raise ValueError('positive decimal price required')
            v=float(raw)
            if not math.isfinite(v) or v<=0:raise ValueError('finite positive price required')
            prices.append(v)
        o,h,l,c=prices
        if h<max(o,c) or l>min(o,c) or h<l:raise ValueError('invalid OHLC geometry')
        if stamp+schema.granularity_s>cutoff:open_count+=1;continue
        closed.append(Candle(schema.symbol,schema.granularity_s,stamp,o,h,l,c))
    if not closed:raise ValueError('no closed candles')
    gaps=[(a.epoch,b.epoch) for a,b in zip(closed,closed[1:]) if b.epoch-a.epoch!=schema.granularity_s]
    return dict(schema='omnidayt.normalized_history.v1',symbol=schema.symbol,asset_class=schema.asset_class,
                granularity_s=schema.granularity_s,source_ref=source_ref,source_sha256=sha256(data).hexdigest(),
                mapping=asdict(schema),as_of=as_of.astimezone(timezone.utc).isoformat(),
                source_verified=False,source_kind='user_supplied_unverified_capture',
                outcome_kind='ohlc_proxy_not_demo_contract',calibrated=False,orders=False,
                excluded_open_count=open_count,row_count=count,closed_count=len(closed),gaps=gaps,
                first_epoch=closed[0].epoch,last_epoch=closed[-1].epoch,
                candles=[asdict(c) for c in closed])
