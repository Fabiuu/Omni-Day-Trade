"""Inert directional envelope. BUY=CALL(up),SELL=PUT(down),WAIT deliberate.
No aggregation/quorum/weights/scoring/selection/runtime or execution authority.
All scope, receipt clocks and dependency versions come from trusted caller.
Model/provider records supply observations only; cannot select their own scope.
"""
from dataclasses import dataclass,field
from decimal import Decimal
import json,math,re
VERSION='directional_vote_v2'
AGENT_IDS=('favor','contra','analyst_technical','analyst_volatility','analyst_news','entry_timer','timemachine','analyst_context_score','synthesis','multiround_debate','risk_debate')
ACTION_ENUM=frozenset(('BUY','SELL','WAIT'))
FOREX_ACTION_ENUM=frozenset(('CALL','PUT'))
ABSENCE=frozenset(('missing','timeout','quota_exceeded','model_unavailable','invalid_response','not_applicable','analyzing','no_news_for_synthetic'))  # v21 (decisão registrada): abstencao explicita do analyst_news em sintetico
# v22t (o dono/assistente): abstencao REGISTRADA que conta como presenca
# no quorum forex (nunca como voto direcional). 'abstain' = filtro sem
# direcao (volatilidade); 'no_fresh_news' = coleta viva sem materia <=6h
# (Fumi); 'collect_timeout' = agente nao respondeu no prazo da coleta.
# v22x36zi (decisão registrada): 'agent_error' = excecao inesperada do
# agente - abstencao registrada, NUNCA derruba o ciclo.
# 'esperar' (frente 1): voto ESPERAR deliberado com dados presentes
# e sem vantagem direcional - presenca no quorum, nunca direcional.
# Abstencao de verdade (sem dados) segue nos codigos de ausencia.
ABSTAIN_CODES=frozenset(('abstain','no_fresh_news','collect_timeout',
                         'agent_error','esperar'))
# 'news_stale' = falha REAL de coleta do Fumi (nao conta no quorum);
# sem ele aqui o envelope inteiro era rejeitado (invalid_absence) e o
# runner recoletava a mesma borda em loop (DRY 2adaa1e 23:00).
ABSENCE=ABSENCE|ABSTAIN_CODES|frozenset(('news_stale',))
# pacote7: abstencao do modelo (NONE/NA/null) e ausencia, NAO presenca de quorum
ABSENCE=ABSENCE|frozenset(('abstencao_modelo',))
SCOPE_FIELDS=frozenset(('broker','asset_class','product','contract_family','environment','symbol','duration_s','decision_id','signal_id','horizon_id','evidence_asof_ms','weight_version','config_version','memory_version'))
class DirectionalContractError(ValueError):pass

def _bound(obj):
 stack=[(obj,0,frozenset())];n=0;chars=0
 while stack:
  v,d,parents=stack.pop();n+=1;t=type(v)
  if d>8 or n>4000:raise DirectionalContractError('input_bounds')
  if t in (dict,list):
   if id(v) in parents:raise DirectionalContractError('input_cycle')
   if len(v)>4000:raise DirectionalContractError('input_bounds')
   p=parents|{id(v)}
   if t is dict:
    for k,x in v.items():
     if type(k) is not str:raise DirectionalContractError('invalid_type')
     stack.extend(((k,d+1,p),(x,d+1,p)))
   else:stack.extend((x,d+1,p) for x in v)
  elif t is str:
   chars+=len(v)
   if chars>32768:raise DirectionalContractError('input_bounds')
  elif t is int:
   if not -2**53<=v<=2**53:raise DirectionalContractError('invalid_number')
  elif t is float:
   if not math.isfinite(v):raise DirectionalContractError('invalid_number')
  elif t not in (bool,type(None)):raise DirectionalContractError('invalid_type')
 try:b=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
 except Exception:raise DirectionalContractError('invalid_json') from None
 if len(b)>32768:raise DirectionalContractError('input_bounds')

def _number(x,lo=0,hi=2**53):
 return type(x) in (int,float) and lo<=x<=hi and math.isfinite(x)

def _extra_ok(extra_symbols):
 # Opt-in Driver v15 (sintetico 24/7): extra_symbols ADITIVO e disjunto do
 # namespace frx; default None mantem o contrato forex byte-intacto.
 return (extra_symbols is None or
         (type(extra_symbols) is frozenset and
          all(type(x) is str and re.fullmatch(r'[A-Za-z0-9_]{1,32}',x) is not None
              and not x.startswith('frx') for x in extra_symbols)))

def _symbol_ok(x,extra_symbols):
 if type(x) is not str:return False
 if re.fullmatch(r'frx[A-Z]{6}',x) is not None and x[3:6]!=x[6:]:return True
 return type(extra_symbols) is frozenset and x in extra_symbols

def _scope(s,eligible,extra_symbols=None):
 if type(s) is not dict or set(s)!=SCOPE_FIELDS:raise DirectionalContractError('invalid_scope')
 for k,val in dict(broker='deriv',product='options',contract_family='rise_fall',environment='demo').items():
  if type(s[k]) is not str or s[k]!=val:raise DirectionalContractError('invalid_scope')
 # asset_class: forex estrito por padrao; synthetic_index somente com opt-in
 # E simbolo do escopo dentro do conjunto extra (mesmo controle, caminho aditivo).
 ac=s['asset_class']
 if not (type(ac) is str and (ac=='forex' or
         (ac=='synthetic_index' and type(extra_symbols) is frozenset
          and _symbol_ok(s['symbol'],extra_symbols)))):raise DirectionalContractError('invalid_scope')
 if type(eligible) is not frozenset or not eligible or len(eligible)>1000 or any(not _symbol_ok(x,extra_symbols) for x in eligible):
  raise DirectionalContractError('invalid_eligible_symbols')
 if type(s['symbol']) is not str or s['symbol'] not in eligible:raise DirectionalContractError('invalid_symbol')
 if type(s['duration_s']) is not int or s['duration_s']!=900:raise DirectionalContractError('invalid_duration')
 if type(s['evidence_asof_ms']) is not int or not 0<s['evidence_asof_ms']<=2**53:raise DirectionalContractError('invalid_evidence_time')
 for k in ('decision_id','signal_id','horizon_id','weight_version','config_version','memory_version'):
  if type(s[k]) is not str or re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}',s[k]) is None:raise DirectionalContractError('invalid_binding')

@dataclass(frozen=True)
class DirectionalEntry:
 id:str
 status:str
 action:str|None
 confidence:int|float|None
 reason_code:str
 receipt_age_s:int|float|None

@dataclass(frozen=True)
class DirectionalEnvelope:
 # Canonical ordered key/value tuple gives isolated immutable scope.
 scope:tuple[tuple[str,object],...]
 agents:tuple[DirectionalEntry,...]
 checked_mono:int|float
 version:str=field(default=VERSION,init=False)
 execution_allowed:bool=field(default=False,init=False)
 profile:str='legacy'
 stake:int|float|None=None

 def __post_init__(self):
  if self.profile not in ('legacy','forex_v1'):raise DirectionalContractError('invalid_profile')
  if self.profile=='forex_v1':object.__setattr__(self,'version','forex_directional_vote_v1')

CYCLE_PREVIOUS_CANDLE_TTL_S=30  # TTL do engine SO para voto de candle/ciclo anterior

def vote_is_fresh(receipt_mono,now_mono,cycle_anchor_mono=None):
 """UNICA regra de frescor de voto (decisão registrada; registro:35):
 valido enquanto o candle do ciclo NAO virou; o TTL de 30s vale SO para
 voto de candle/ciclo ANTERIOR (receipt < anchor). Recebimentos SEMPRE
 reais, nunca reescritos. anchor None = comportamento legacy byte-identico.
 TODOS os pontos (envelopes, selecao, relatorio, evidence) usam so ela."""
 return not (now_mono-receipt_mono>CYCLE_PREVIOUS_CANDLE_TTL_S and (cycle_anchor_mono is None or receipt_mono<cycle_anchor_mono))

def build_directional_vote(agent_records,*,trusted_scope,eligible_symbols,received_mono,now_mono,profile='legacy',trusted_stake=None,extra_symbols=None,cycle_anchor_mono=None):
 """All supplied records must bind EXACTLY to trusted common scope.
 received_mono is local caller receipt map, never accepted from model record.
 Model confidence is strength, not calibrated probability. Weight deliberately
 absent: policy/scoring owns frozen weight versions and must not zero weights
 for absence. UTC evidence timestamp is NOT compared to monotonic clock.
 Fresh receipts do not prove source evidence fresh; source TTL is a separate
 blocked pipeline contract. No legacy approve/reject conversion.
 """
 if type(profile) is not str or profile not in ('legacy','forex_v1'):raise DirectionalContractError('invalid_profile')
 if profile=='forex_v1':
  if type(trusted_stake) not in (int,float,Decimal):raise DirectionalContractError('invalid_stake')
  try:
   stake=trusted_stake if isinstance(trusted_stake,Decimal) else Decimal(str(trusted_stake))
   if not stake.is_finite() or stake<=0:raise ValueError
  except Exception:raise DirectionalContractError('invalid_stake') from None
 actions=FOREX_ACTION_ENUM if profile=='forex_v1' else ACTION_ENUM
 _bound({'records':agent_records,'scope':trusted_scope,'receipts':received_mono})
 if not _extra_ok(extra_symbols):raise DirectionalContractError('invalid_scope')
 _scope(trusted_scope,eligible_symbols,extra_symbols=extra_symbols)
 if type(agent_records) is not dict or type(received_mono) is not dict or set(received_mono)!=set(agent_records):raise DirectionalContractError('invalid_records')
 if any(k not in AGENT_IDS for k in agent_records):raise DirectionalContractError('invalid_ids')
 if not _number(now_mono):raise DirectionalContractError('invalid_clock')
 # v22b (decisão registrada, fonte; registro:35/08:02:09): dentro do MESMO
 # candle do ciclo o voto NUNCA vira stale por idade; o TTL de 30s vale SO
 # para voto de candle/ciclo ANTERIOR (receipt < anchor). Default None =
 # comportamento legacy byte-identico.
 if cycle_anchor_mono is not None and (not _number(cycle_anchor_mono) or cycle_anchor_mono>now_mono):raise DirectionalContractError('invalid_clock')
 out=[]
 for name in AGENT_IDS:
  if name not in agent_records:
   out.append(DirectionalEntry(name,'unavailable',None,None,'missing',None));continue
  r=agent_records[name];receipt=received_mono[name]
  if not _number(receipt) or receipt>now_mono:raise DirectionalContractError('invalid_clock')
  if type(r) is not dict or set(r)!={'scope','status','action','confidence','reason_code'}:raise DirectionalContractError('invalid_record')
  # Validate record scope separately to reject bool900 or type-coercing equality.
  _scope(r['scope'],eligible_symbols,extra_symbols=extra_symbols)
  if r['scope']!=trusted_scope:raise DirectionalContractError('scope_mismatch')
  status=r['status'];action=r['action'];conf=r['confidence'];code=r['reason_code']
  if type(status) is not str or type(code) is not str:raise DirectionalContractError('invalid_record')
  if status=='available':
   if type(action) is not str or action not in actions or not _number(conf,0,1) or code!=action.lower():raise DirectionalContractError('invalid_vote')
  elif status=='unavailable':
   if action is not None or conf is not None or code not in ABSENCE:raise DirectionalContractError('invalid_absence')
  else:raise DirectionalContractError('invalid_status')
  age=now_mono-receipt
  if not vote_is_fresh(receipt,now_mono,cycle_anchor_mono):out.append(DirectionalEntry(name,'stale',None,None,'stale',age))
  else:out.append(DirectionalEntry(name,status,action,conf,code,age))
 return DirectionalEnvelope(tuple((k,trusted_scope[k]) for k in sorted(SCOPE_FIELDS)),tuple(out),now_mono,profile,trusted_stake if profile=='forex_v1' else None)

def execution_allowed(_view):
 return False

def validate_directional_vote(agent_records,**trusted_inputs):
 """Return only fixed error code orNone; same trusted inputs as builder.
 This validates data, never permits execution. Upstream JSON loader must reject
 repeated keys BEFORE constructing dictionaries; dicts cannot retain duplicates.
 """
 try:build_directional_vote(agent_records,**trusted_inputs)
 except DirectionalContractError as e:return str(e)
 except TypeError:return 'invalid_arguments'
 return None
