"""Pure validators reused from host demo_common sanitized 20/11 source.
Generic transport and credential entry names are not included.
"""
import json
import re
from decimal import Decimal
from urllib.parse import urlsplit,parse_qsl

HOST='https://api.derivws.com'

ACCOUNTS='/trading/v1/options/accounts'

class Stop(RuntimeError):pass

def require(v,code):
 if not v:raise Stop(code)

def pairs(items):
 d={}
 for k,v in items:
  require(k not in d,'DUPLICATE_JSON');d[k]=v
 return d

def decode(raw):
 require(type(raw) in (bytes,str) and len(raw)<=65536,'BODY_LIMIT')
 o=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(Stop('NONFINITE')))
 require(type(o) is dict,'OBJECT');require(not ('error' in o or 'errors' in o),'API_ERROR');return o

def number(v):
 require(type(v) in (str,int,float,Decimal),'NUMBER_TYPE')
 try:n=Decimal(str(v))
 except Exception:raise Stop('NUMBER') from None
 require(n.is_finite(),'NONFINITE');return n

def choose(obj,expected=None,env='demo'):
 rows=obj.get('data');require(type(rows) is list and len(rows)<=256,'ACCOUNTS_ARRAY')
 # v22x37zf: env='real' (conta REAL pinada). SO com pin exato, USD, active,
 # id unico e sem conflito de classe. env='demo' (default) segue igual.
 require(env in ('demo','real'),'ENV_INVALID')
 if env=='real':
  require(expected is not None,'REAL_PIN_REQUIRED')
  sel=[a for a in rows if type(a) is dict and a.get('account_type')=='real' and a.get('currency')=='USD' and a.get('status')=='active' and a.get('account_id')==expected]
  require(len(sel)==1,'REAL_ID_PIN_MISMATCH');aid=sel[0].get('account_id')
  require(type(aid) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',aid) is not None,'REAL_ID_FORMAT')
  require(not any(type(r) is dict and r.get('account_id')==aid and r.get('account_type')!='real' for r in rows),'ID_CLASS_CONFLICT');return aid
 demos=[a for a in rows if type(a) is dict and a.get('account_type')=='demo' and a.get('currency')=='USD' and a.get('status')=='active']
 # decisão registrada: com pin (expected) a conta demo e SELECIONADA
 # pelo account_id - demos extras ou contas real NAO recusam; recusa
 # so se o pin nao existir como demo elegivel (tipo errado/ausente).
 # Sem pin (1a configuracao) segue exigindo demo unica (fail-closed).
 if expected is not None:
  sel=[a for a in demos if a.get('account_id')==expected];require(len(sel)==1,'DEMO_ID_PIN_MISMATCH');a=sel[0]
 else:
  require(len(demos)==1,'DEMO_NOT_UNIQUE');a=demos[0]
 aid=a.get('account_id')
 require(type(aid) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',aid) is not None,'DEMO_ID_FORMAT')
 require(not any(type(r) is dict and r.get('account_id')==aid and r.get('account_type')!='demo' for r in rows),'ID_CLASS_CONFLICT');return aid

def demo_url(o):
 d=o.get('data');require(type(d) is dict and type(d.get('url')) is str,'OTP_SHAPE');url=d['url'];u=urlsplit(url);q=parse_qsl(u.query,keep_blank_values=True,strict_parsing=True)
 require(u.scheme=='wss' and u.netloc=='api.derivws.com' and u.path=='/trading/v1/options/ws/demo' and not u.fragment and len(q)==1 and q[0][0]=='otp' and bool(q[0][1]) and len(url)<=4096,'OTP_DEMO_ROUTE');return url
def real_url(o):
 # v22x36g (assistente): rota do socket da conta REAL (espelho da demo;
 # fail-closed: qualquer desvio de shape/rota recusa).
 d=o.get('data');require(type(d) is dict and type(d.get('url')) is str,'OTP_SHAPE');url=d['url'];u=urlsplit(url);q=parse_qsl(u.query,keep_blank_values=True,strict_parsing=True)
 require(u.scheme=='wss' and u.netloc=='api.derivws.com' and u.path=='/trading/v1/options/ws/real' and not u.fragment and len(q)==1 and q[0][0]=='otp' and bool(q[0][1]) and len(url)<=4096,'OTP_REAL_ROUTE');return url

