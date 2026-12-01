"""Inert bounded parser for CURRENT Deriv public active_symbols schema.
No account eligibility, trading permission, TTL policy, network or runtime wiring.
Malformed forex rows reject the WHOLE manifest; absence is never a fallback asset.
"""
from dataclasses import dataclass,field
import json,math,re

VERSION='omnidayt.forex_public_manifest.v1'
FIELDS=frozenset(('exchange_is_open','is_trading_suspended','market','pip_size','subgroup','submarket','trade_count','underlying_symbol','underlying_symbol_name','underlying_symbol_type'))
KNOWN=frozenset(('AUD','CAD','CHF','EUR','GBP','JPY','MXN','NZD','PLN','USD'))
MAX_BYTES=262144
MAX_NODES=20000
MAX_DEPTH=8
class ForexUniverseError(ValueError):pass

def _bounded(obj):
    # Check exact types/cycles/depth/nodes and aggregate string lengths BEFORE
    # json encoding. Full serialized byte check follows, with bounded nodes.
    stack=[(obj,0,frozenset())];count=0;strings=0
    while stack:
        value,depth,parents=stack.pop();count+=1
        if count>MAX_NODES or depth>MAX_DEPTH:raise ForexUniverseError('input_bounds')
        t=type(value)
        if t in (dict,list):
            if id(value) in parents:raise ForexUniverseError('input_cycle')
            if len(value)>MAX_NODES:raise ForexUniverseError('input_bounds')
            ids=parents|{id(value)}
            children=list(value.items()) if t is dict else value
            if t is dict:
                for k,v in children:
                    if type(k) is not str:raise ForexUniverseError('invalid_type')
                    stack.extend(((k,depth+1,ids),(v,depth+1,ids)))
            else:stack.extend((v,depth+1,ids) for v in children)
        elif t is str:
            strings+=len(value)
            if strings>MAX_BYTES:raise ForexUniverseError('input_bounds')
        elif t is int:
            if not -2**53<=value<=2**53:raise ForexUniverseError('invalid_number')
        elif t is float:
            if not math.isfinite(value):raise ForexUniverseError('invalid_number')
        elif t not in (bool,type(None)):raise ForexUniverseError('invalid_type')
    try:encoded=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
    except Exception:raise ForexUniverseError('invalid_json') from None
    if len(encoded)>MAX_BYTES:raise ForexUniverseError('input_bounds')

def _num(x):
    return type(x) in (int,float) and 0<=x<=2**53 and math.isfinite(x)

@dataclass(frozen=True)
class ForexPair:
    symbol:str
    display_name:str
    base_currency:str
    quote_currency:str
    pip_size:float
    exchange_is_open:int
    is_trading_suspended:int
    trade_count:int
    submarket:str
    subgroup:str

@dataclass(frozen=True)
class ForexUniverseManifest:
    pairs:tuple[ForexPair,...]
    receipt_utc_s:int|float
    received_mono:int|float
    checked_mono:int|float
    filtered_nonforex:int
    source:str=field(default='deriv_active_symbols_public_current',init=False)
    schema_version:str=field(default=VERSION,init=False)
    public_catalog_only:bool=field(default=True,init=False)
    account_eligibility_verified:bool=field(default=False,init=False)
    execution_allowed:bool=field(default=False,init=False)

def build_forex_universe_manifest(rows,*,receipt_utc_s,received_mono,checked_mono):
    """Caller supplies trusted local receipt clocks, not model/provider claims.
    These are facts only, not evidence age/TTL or personal DEMO eligibility.
    Exact current schema: flags integer0/1, pip_size price increment float,
    symbol_type forex, subgroup none, submarket major_pairs/minor_pairs.
    Future schema changes fail closed and need explicit versioned support.
    """
    _bounded(rows)
    if type(rows) is not list:raise ForexUniverseError('invalid_rows')
    if not all(_num(v) for v in (receipt_utc_s,received_mono,checked_mono)) or receipt_utc_s==0 or received_mono>checked_mono:
        raise ForexUniverseError('invalid_clock')
    pairs=[];seen=set();filtered=0
    for row in rows:
        if type(row) is not dict or type(row.get('market')) is not str:raise ForexUniverseError('invalid_row')
        if row['market']!='forex':
            filtered+=1;continue
        if set(row)!=FIELDS:raise ForexUniverseError('invalid_schema')
        for k in ('underlying_symbol','underlying_symbol_name','underlying_symbol_type','submarket','subgroup'):
            if type(row[k]) is not str:raise ForexUniverseError('invalid_field')
        if row['underlying_symbol_type']!='forex' or row['submarket'] not in ('major_pairs','minor_pairs') or row['subgroup']!='none':
            raise ForexUniverseError('invalid_metadata')
        name=row['underlying_symbol_name']
        if re.fullmatch(r'[A-Z]{3}/[A-Z]{3}',name) is None:raise ForexUniverseError('invalid_pair')
        base,quote=name.split('/')
        if base==quote or base not in KNOWN or quote not in KNOWN:raise ForexUniverseError('unknown_currency')
        symbol=row['underlying_symbol']
        if symbol!='frx'+base+quote:raise ForexUniverseError('symbol_mismatch')
        if symbol in seen:raise ForexUniverseError('duplicate_symbol')
        seen.add(symbol)
        pip=row['pip_size']
        if type(pip) is not float or not math.isfinite(pip) or not 0<pip<=1:raise ForexUniverseError('invalid_pip')
        for k in ('exchange_is_open','is_trading_suspended'):
            if type(row[k]) is not int or row[k] not in (0,1):raise ForexUniverseError('invalid_flag')
        count=row['trade_count']
        if type(count) is not int or not 0<=count<=2**31-1:raise ForexUniverseError('invalid_count')
        pairs.append(ForexPair(symbol,name,base,quote,pip,row['exchange_is_open'],row['is_trading_suspended'],count,row['submarket'],row['subgroup']))
    return ForexUniverseManifest(tuple(pairs),receipt_utc_s,received_mono,checked_mono,filtered)
