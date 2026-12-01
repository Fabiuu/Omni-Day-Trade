"""Current public-schema tests. No account eligibility or trading effects."""
from dataclasses import FrozenInstanceError
import copy,pytest
from engine.data.forex_universe_contract import *

def row(base='EUR',quote='USD'):
 return dict(exchange_is_open=1,is_trading_suspended=0,market='forex',pip_size=.00001,subgroup='none',submarket='major_pairs',trade_count=1,underlying_symbol='frx'+base+quote,underlying_symbol_name=base+'/'+quote,underlying_symbol_type='forex')
def parse(rows,**changes):
 k=dict(receipt_utc_s=1800000000,received_mono=100,checked_mono=101);k.update(changes)
 return build_forex_universe_manifest(rows,**k)

@pytest.mark.parametrize('base,quote',[('EUR','USD'),('USD','JPY'),('USD','MXN'),('USD','PLN')])
def test_current_schema(base,quote):
 m=parse([row(base,quote)]);assert m.pairs[0].symbol=='frx'+base+quote
 assert m.public_catalog_only and not m.account_eligibility_verified and not m.execution_allowed
 assert m.pairs[0].pip_size==.00001 and type(m.pairs[0].pip_size) is float

def test_freeze_and_isolation():
 r=row();m=parse([r]);r['underlying_symbol_name']='BAD'
 assert m.pairs[0].display_name=='EUR/USD'
 with pytest.raises(FrozenInstanceError):m.execution_allowed=True
 with pytest.raises(FrozenInstanceError):m.pairs[0].symbol='BAD'
 with pytest.raises(TypeError):ForexUniverseManifest((),1,1,1,0,execution_allowed=True)

@pytest.mark.parametrize('key,val',[('pip_size',True),('pip_size',5),('pip_size',float('nan')),('pip_size',float('inf')),('pip_size',0.0),('exchange_is_open',True),('exchange_is_open',2),('exchange_is_open',1.0),('is_trading_suspended','0'),('trade_count',True),('trade_count',1.0),('trade_count',-1),('trade_count',10**1000),('underlying_symbol_name','eur/usd'),('underlying_symbol_name',' EUR/USD '),('underlying_symbol_name','USD/USD'),('underlying_symbol_name','USD/BRL'),('underlying_symbol','frxUSDEUR'),('underlying_symbol_type','currency'),('submarket','major'),('subgroup','major_pairs')])
def test_invalid_field(key,val):
 r=row();r[key]=val
 with pytest.raises(ForexUniverseError):parse([r])

def test_duplicates_and_unknown_fields():
 with pytest.raises(ForexUniverseError,match='duplicate_symbol'):parse([row(),row()])
 for key in ('display_name','reasoning','eligible','execution_allowed'):
  r=row();r[key]='attacker'
  with pytest.raises(ForexUniverseError,match='invalid_schema'):parse([r])

def test_nonforex_not_transformed():
 r=row();r['market']='crypto';m=parse([r]);assert m.pairs==() and m.filtered_nonforex==1
 r=row();r['underlying_symbol']='frxRANDOM'
 with pytest.raises(ForexUniverseError):parse([r])

def test_cycle_and_bounds():
 x=[];x.append(x)
 with pytest.raises(ForexUniverseError,match='input_cycle'):parse(x)
 with pytest.raises(ForexUniverseError):parse([{}]*20001)
 r=row();r['extra']='x'*262145
 with pytest.raises(ForexUniverseError):parse([r])
 x=[];y=x
 for _ in range(10):z=[];y.append(z);y=z
 with pytest.raises(ForexUniverseError,match='input_bounds'):parse(x)

@pytest.mark.parametrize('field,val',[('receipt_utc_s',True),('receipt_utc_s',0),('receipt_utc_s',float('nan')),('received_mono',-1),('received_mono',102),('checked_mono',10**1000)])
def test_clock(field,val):
 with pytest.raises(ForexUniverseError):parse([row()],**{field:val})

def test_subclasses():
 class S(str):pass
 class L(list):pass
 class D(dict):pass
 for v in (L([row()]),[D(row())]):
  with pytest.raises(ForexUniverseError):parse(v)
 r=row();r['underlying_symbol']=S(r['underlying_symbol'])
 with pytest.raises(ForexUniverseError):parse([r])

def test_empty_has_no_fallback():
 m=parse([]);assert m.pairs==() and not m.execution_allowed

# ATENCAO: 20261110 e fixture SINTETICA; so 20261112 e derivada de recibo publico real.
@pytest.mark.parametrize('fixture',['forex_public_rows_20261110.json','forex_public_rows_20261112.json'])
def test_all_25_universe_rows_are_accepted_not_demo_eligible(fixture):
 import json
 from pathlib import Path
 rows=json.loads((Path(__file__).parent/'fixtures'/fixture).read_text())
 m=parse(rows)
 assert len(m.pairs)==25 and len({p.symbol for p in m.pairs})==25
 assert not m.account_eligibility_verified and not m.execution_allowed


def test_real_20261112_universe_matches_synthetic_20261110_symbols():
 import json
 from pathlib import Path
 old=json.loads((Path(__file__).parent/'fixtures/forex_public_rows_20261110.json').read_text())
 new=json.loads((Path(__file__).parent/'fixtures/forex_public_rows_20261112.json').read_text())
 key=lambda r:r['underlying_symbol']
 assert {r['underlying_symbol'] for r in old}=={r['underlying_symbol'] for r in new}
 for ro,rn in zip(sorted(old,key=key),sorted(new,key=key)):
  assert {k:v for k,v in ro.items() if k!='trade_count'}=={k:v for k,v in rn.items() if k!='trade_count'}
