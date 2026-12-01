"""PUBLIC DATA-ONLY. No auth, account, proposal, order, votes, payout or risk API.
Sampled 15min candles are OBSERVED_PARTIAL, never claimed broker-complete candles.
"""
import argparse,asyncio,contextlib,hashlib,importlib.metadata,json,logging,math,os,random,shutil,sqlite3,ssl,sys,time,uuid
from decimal import Decimal
from pathlib import Path
from engine.ops.coleta_publica_escada import RefusalLadder,TRANSIENT_CODES
# ROOT nao tem default no repo: vem de configura_root() (--root ou ODT_COLETA_ROOT).
ROOT=STATE=DB=LOCK=None
LOCK_HELD=False
SCHEMAS_DIR=Path(__file__).with_name('coleta_publica_schemas')
def configura_root(root):
 global ROOT,STATE,DB,LOCK
 if root is None or not str(root):raise RuntimeError('COLETA_ROOT_REQUIRED')
 ROOT=Path(root);STATE=ROOT/'state';DB=STATE/'public-frxEURUSD-900-data-v1.sqlite'
 LOCK=STATE/'public-frxEURUSD-900-data-v1.lock'
ENDPOINT='wss://api.derivws.com/trading/v1/options/ws/public'
SYMBOL='frxEURUSD';MODE='PUBLIC_DATA_ONLY';PAPER_STATE='PAPER_WAIT_NO_AUTHENTICATED_VOTES'
MAX_BYTES=16384;MIN_DISK=1024**3
MAX_CONSECUTIVE_FAILURES=20;MAX_TOTAL_RECONNECTS=500
TIME_REQUEST={'time':1,'req_id':1}
TICK_REQUEST={'ticks':SYMBOL,'subscribe':1,'req_id':2}
SCHEMA_HASHES={
 'ping_request.schema.json':'b9a60fb1ab51eeca7e5e068ac0d37ea21d738db3372ad4acb800557b2c99ed74',
 'ping_response.schema.json':'1c864851e0c173ca8ca00e5738c90fc3501fdd8441177267ad7ff629e16f5d26',
 'ticks_request.schema.json':'e66308a3bee3d2ffc02df96ef35b38bf15b2051ed23301677542d85a2b1e7de2',
 'ticks_response.schema.json':'e45cb48b2d3bdcc02f89456b2a3d7e9745c0c6ca1588233b15b7c6732b41ea5b',
 'time_request.schema.json':'9a5f6f3600d641ec101ba191e470638ecdbc5693bda44e2cbb30cb9b69064118',
 'time_response.schema.json':'7fd4580176c76fae3be0fa114adf8d55b3351058e2f35a1768dedb87420dc303',
 'trading_times_request.schema.json':'e2a781ec5df2a4c5b96bdf5a66eaa4dbe235883f84baf16c62bf3328c8d89a39',
 'trading_times_response.schema.json':'69d9a9fab81f6ac3175c90c11af7e1853f649f6231148b33f6c8a02ed240ad1f'}
# sha256 do codigo de erro do broker 'MarketIsClosed' (confirmado pelo Driver
# na sessao de 2026-11-21 01:54): o codigo em claro NAO entra na allowlist
# de 6 transientes - vira candidato a prova publica antes de classificar.
MARKET_CLOSED_REFUSAL_SHA256='b26225ac47ab0a086b483830a619e86498e3078d1e9ccc3131ccaef35ec5fe0d'
# v5 (decisao o dono/assistente): dormir ATE A PROXIMA ABERTURA VERIFICADA
# (margem pequena), sem polling agressivo e sem consumir a escada.
OPEN_MARGIN_S=120
# v9 (Driver 02:25, decisão registrada): ESPERA DE CALENDARIO fora do orcamento de
# coleta, no proprio processo, em blocos de 5 min (faixa 5-10 min pedida):
# heartbeat por bloco, SEM conexao ao broker, CPU ~zero, STOP/cancelamento
# responsivo na fronteira do bloco (asyncio.sleep e cancelavel).
CALENDAR_WAIT_BLOCK_S=300
# Sentinela STOP do dono (convencao <work_root>/STOP; o wrapper faz chdir na
# raiz): lida em fatias leves de 5s DENTRO de cada bloco de 5 min - resposta
# a STOP em <=5s com CPU ~zero. Parada por sentinela = saida LIMPA (exit 0).
STOP_POLL_S=5
STOP_FILE='STOP'
_SAUDE_T=[0.0]
def saude_coletor(ok,erro=None,*,agora=None,intervalo=60.0,estado=None):
 # Fonte 'coletor' do painel: heartbeat throttled (1x/min no OK, erro sempre).
 # Raiz do painel vem de ODT_WORK_ROOT; ausente = nao escreve. Nunca levanta.
 try:
  wr=os.environ.get('ODT_WORK_ROOT')
  if not wr:return False
  t=time.time() if agora is None else agora
  if ok and t-_SAUDE_T[0]<intervalo:return False
  from engine.data.saude_fontes import registra
  if ok:_SAUDE_T[0]=t
  if estado:
   from engine.data.saude_fontes import _atualiza
   _atualiza(wr,{'coletor':{'estado_coletor':estado}})
  return registra(wr,'coletor',ok,erro,agora=t)
 except Exception:return False
class OwnerStop(Exception):pass
def owner_stop_requested(path=Path(STOP_FILE)):
 return path.exists()
OPEN_PROBE_MAX_DAYS=7
DDL=(
 'CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)',
 'CREATE TABLE runs(id TEXT PRIMARY KEY,started REAL NOT NULL,ended REAL,status TEXT NOT NULL)',
 'CREATE TABLE sessions(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,started REAL NOT NULL,ended REAL,status TEXT NOT NULL)',
 'CREATE TABLE ticks(seq INTEGER PRIMARY KEY AUTOINCREMENT,session_id TEXT NOT NULL,epoch INTEGER NOT NULL,quote TEXT NOT NULL,receipt REAL NOT NULL,frame_hash TEXT NOT NULL,raw_frame TEXT NOT NULL,quality TEXT NOT NULL,UNIQUE(session_id,frame_hash))',
 'CREATE TABLE candles(boundary INTEGER PRIMARY KEY,first_epoch INTEGER NOT NULL,last_epoch INTEGER NOT NULL,open TEXT NOT NULL,high TEXT NOT NULL,low TEXT NOT NULL,close TEXT NOT NULL,n INTEGER NOT NULL,max_gap INTEGER NOT NULL,quality TEXT NOT NULL)',
 'CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT,ts REAL NOT NULL,kind TEXT NOT NULL,detail TEXT NOT NULL)')
class Refused(RuntimeError):pass
class TransportLost(RuntimeError):pass
class SessionRefused(RuntimeError):pass
class ProbeRefused(RuntimeError):pass
def _error_code(obj):
 err=obj.get('error') or obj.get('errors') or {}
 code=err.get('code') if type(err) is dict else None
 if type(code) is not str or not code or len(code)>64 or not all(32<=ord(c)<127 for c in code):return 'UNSPECIFIED'
 return code
def demand(value,code='LOCAL_REFUSED'):
 if not value:raise Refused(code)
def no_reparse(path):
 for item in (path,*path.parents):
  if item.exists():demand(not item.is_symlink() and not(getattr(item.lstat(),'st_file_attributes',0)&0x400),'REPARSE_REFUSED')
def pairs(rows):
 out={}
 for k,v in rows:demand(k not in out,'DUPLICATE_JSON');out[k]=v
 return out
def bad(_):raise Refused('NONFINITE_JSON')
def decode(raw,bound=MAX_BYTES):
 demand(type(raw) is str and 0<len(raw.encode('utf8'))<=bound,'FRAME_BOUND')
 try:obj=json.loads(raw,object_pairs_hook=pairs,parse_float=Decimal,parse_constant=bad)
 except (ValueError,UnicodeError,RecursionError):raise Refused('INVALID_JSON') from None
 demand(type(obj) is dict,'BROKER_ERROR_STOP')
 if {'error','errors'}&set(obj):raise SessionRefused(_error_code(obj))
 return obj
def identical(a,b):
 if type(a) is not type(b):return False
 if type(a) is dict:return a.keys()==b.keys() and all(identical(a[k],b[k]) for k in a)
 if type(a) is list:return len(a)==len(b) and all(identical(x,y) for x,y in zip(a,b))
 return a==b
class Protocol:
 def __init__(self):self.subscription=None;self.previous=None
 def server_time(self,raw):
  o=decode(raw);demand(set(o)=={'time','req_id','msg_type','echo_req'},'TIME_ENVELOPE')
  demand(o['msg_type']=='time' and type(o['req_id']) is int and o['req_id']==1 and identical(o['echo_req'],TIME_REQUEST),'TIME_CORRELATION')
  demand(type(o['time']) is int and 0<o['time']<2**40,'TIME_TYPE');return o['time']
 def tick(self,raw):
  o=decode(raw);demand(set(o)=={'tick','subscription','req_id','msg_type','echo_req'},'TICK_ENVELOPE')
  demand(o['msg_type']=='tick' and type(o['req_id']) is int and o['req_id']==2 and identical(o['echo_req'],TICK_REQUEST),'TICK_CORRELATION')
  t=o['tick'];sub=o['subscription'];demand(type(t) is dict and type(sub) is dict and set(sub)=={'id'},'TICK_FIELDS')
  demand({'epoch','quote','symbol','pip_size','id'}<=set(t)<= {'epoch','quote','symbol','pip_size','id','ask','bid'},'TICK_FIELDS')
  sid=sub['id'];demand(type(sid) is str and 0<len(sid)<=128 and t['id']==sid,'SUBSCRIPTION')
  demand(self.subscription is None or self.subscription==sid,'SUBSCRIPTION_CHANGED')
  demand(t['symbol']==SYMBOL and type(t['epoch']) is int and 0<t['epoch']<2**40,'SYMBOL_EPOCH')
  demand(type(t['quote']) in (int,Decimal) and Decimal(t['quote']).is_finite() and Decimal(t['quote'])>0,'QUOTE')
  demand(type(t['pip_size']) in (int,Decimal) and 0<=t['pip_size']<=20,'PIP_SIZE')
  for k in ('ask','bid'):
   if k in t:demand(type(t[k]) in (int,Decimal) and Decimal(t[k]).is_finite(),'BID_ASK')
  epoch=t['epoch'];quality='OBSERVED'
  if self.previous is not None and epoch<self.previous:quality='OUT_OF_ORDER_EXCLUDED_FROM_CANDLE'
  self.previous=max(self.previous or epoch,epoch);self.subscription=sid
  return epoch,Decimal(t['quote']),quality
class Lock:
 def __init__(self):self.file=None
 def __enter__(self):
  no_reparse(LOCK);self.file=open(LOCK,'a+b');self.file.seek(0,2)
  if self.file.tell()==0:self.file.write(b'0');self.file.flush();os.fsync(self.file.fileno())
  self.file.seek(0)
  try:
   if os.name=='nt':
    import msvcrt
    msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
   else:
    import fcntl
    fcntl.flock(self.file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BaseException:self.file.close();raise Refused('COLLECTOR_ALREADY_OWNED') from None
  global LOCK_HELD
  LOCK_HELD=True
  return self
 def __exit__(self,*unused):
  global LOCK_HELD
  LOCK_HELD=False;self.file.close()  # persistent file; kernel ownership is lock
class Store:
 def __init__(self,initialize=False):
  no_reparse(DB);demand(STATE.is_dir(),'STATE_DIRECTORY_MISSING')
  if initialize:
   with DB.open('xb'):pass
  demand(DB.is_file(),'DB_MISSING_INITIALIZE_EXPLICITLY')
  self.db=sqlite3.connect(DB.as_uri()+'?mode=rw',uri=True,timeout=0,isolation_level=None)
  self.db.execute('PRAGMA synchronous=FULL');self.db.execute('PRAGMA journal_mode=WAL')
  if initialize:
   try:
    self.db.execute('BEGIN IMMEDIATE')
    for sql in DDL:self.db.execute(sql)
    for key,value in self.metadata().items():self.db.execute('INSERT INTO meta VALUES(?,?)',(key,value))
    self.db.execute('COMMIT')
   except BaseException:
    if self.db.in_transaction:self.db.execute('ROLLBACK')
    self.db.close();raise
  self.verify()
 def metadata(self):return {'schema':'public-data-v1','symbol':SYMBOL,'duration':'900','endpoint':ENDPOINT,'mode':MODE,'paper_state':PAPER_STATE}
 def verify(self):
  demand(self.db.execute('PRAGMA quick_check').fetchall()==[('ok',)],'DB_CORRUPT')
  demand(dict(self.db.execute('SELECT key,value FROM meta'))==self.metadata(),'DB_IDENTITY')
  norm=lambda s:''.join(s.lower().split())
  actual=self.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
  demand(sorted(norm(row[0]) for row in actual)==sorted(norm(x) for x in DDL),'DB_SCHEMA')
 def event(self,kind,detail=''):
  self.db.execute('INSERT INTO events(ts,kind,detail) VALUES(?,?,?)',(time.time(),kind,detail))
 def interrupt_orphans(self):
  # Run sem fim com o lock do kernel LIVRE (somos dono) = dono morto: o
  # kernel solta o lock quando o processo morre, entao a prova nao depende de
  # PID (sem reuso). Marca INTERRUPTED e registra o tamanho do buraco: horario
  # do ultimo tick do run orfao. Sem lock em maos nao decide nada.
  demand(LOCK_HELD,'ORPHAN_DECISION_REQUIRES_LOCK')
  rows=self.db.execute("SELECT id,started FROM runs WHERE ended IS NULL").fetchall()
  for rid0,started in rows:
   last=self.db.execute('SELECT max(t.epoch),max(t.receipt) FROM ticks t JOIN sessions s ON s.id=t.session_id WHERE s.run_id=?',(rid0,)).fetchone()
   now=time.time()
   self.db.execute("UPDATE sessions SET ended=?,status='INTERRUPTED' WHERE run_id=? AND ended IS NULL",(now,rid0))
   self.db.execute("UPDATE runs SET ended=?,status='INTERRUPTED' WHERE id=?",(now,rid0))
   self.event('RUN_INTERRUPTED_ORPHAN',json.dumps({'run_id':rid0,'started':started,'last_tick_epoch':last[0],'last_tick_receipt':last[1],'detected_at':now,'proof':'KERNEL_LOCK_FREE'},sort_keys=True))
  return len(rows)
 def begin_run(self,rid):
  if LOCK_HELD:self.interrupt_orphans()
  demand(self.db.execute("SELECT count(*) FROM runs WHERE ended IS NULL").fetchone()[0]==0,'PRIOR_RUN_UNCLEAN_REVIEW_REQUIRED')
  self.db.execute('INSERT INTO runs VALUES(?,?,NULL,?)',(rid,time.time(),'RUNNING'))
 def end_run(self,rid,status):self.db.execute('UPDATE runs SET ended=?,status=? WHERE id=?',(time.time(),status,rid))
 def start_session(self,sid,rid):self.db.execute('INSERT INTO sessions VALUES(?,?,?,NULL,?)',(sid,rid,time.time(),'CONNECTING'))
 def end_session(self,sid,status):self.db.execute('UPDATE sessions SET ended=?,status=? WHERE id=?',(time.time(),status,sid))
 def tick(self,sid,raw,epoch,quote,receipt,quality):
  digest=hashlib.sha256(raw.encode('utf8')).hexdigest()
  try:
   self.db.execute('BEGIN IMMEDIATE')
   self.db.execute('INSERT OR IGNORE INTO ticks(session_id,epoch,quote,receipt,frame_hash,raw_frame,quality) VALUES(?,?,?,?,?,?,?)',(sid,epoch,str(quote),receipt,digest,raw,quality))
   inserted=self.db.execute('SELECT changes()').fetchone()[0]
   if inserted and quality=='OBSERVED':
    boundary=epoch//900*900;row=self.db.execute('SELECT first_epoch,last_epoch,open,high,low,close,n,max_gap FROM candles WHERE boundary=?',(boundary,)).fetchone()
    if row is None:self.db.execute('INSERT INTO candles VALUES(?,?,?,?,?,?,?,?,?,?)',(boundary,epoch,epoch,str(quote),str(quote),str(quote),str(quote),1,0,'OBSERVED_PARTIAL_NO_COMPLETENESS_GUARANTEE'))
    elif epoch>=row[1]:
     self.db.execute('UPDATE candles SET last_epoch=?,high=?,low=?,close=?,n=?,max_gap=? WHERE boundary=?',(epoch,str(max(quote,Decimal(row[3]))),str(min(quote,Decimal(row[4]))),str(quote),row[6]+1,max(row[7],epoch-row[1]),boundary))
    else:self.event('GLOBAL_OUT_OF_ORDER_CANDLE_EXCLUDED')
   self.db.execute('COMMIT');return inserted
  except BaseException:
   if self.db.in_transaction:self.db.execute('ROLLBACK')
   raise
 def summary(self):
  count,earliest,latest=self.db.execute('SELECT count(*),min(epoch),max(epoch) FROM ticks').fetchone()
  return dict(mode=MODE,paper_state=PAPER_STATE,ticks=count,first_tick_epoch=earliest,last_tick_epoch=latest,candles_900s=self.db.execute('SELECT count(*) FROM candles').fetchone()[0],decisions=0,paper_entries=0,broker_orders=0)
 def backup(self,rid,ordinal):
  folder=STATE/'public-data-checkpoints-v1';no_reparse(folder);folder.mkdir(exist_ok=True)
  path=folder/(rid+'-'+str(ordinal)+'.sqlite');no_reparse(path)
  with path.open('xb'):pass
  target=sqlite3.connect(path);source=None
  try:
   source=sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=0,isolation_level=None)
   source.execute('PRAGMA query_only=ON')
   source.backup(target,pages=256,sleep=0)
   demand(target.execute('PRAGMA quick_check').fetchall()==[('ok',)],'BACKUP_CORRUPT')
  finally:
   if source is not None:source.close()
   target.close()
  with path.open('r+b') as f:os.fsync(f.fileno())
  manifest={'snapshot':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size,'summary':self.summary()}
  with path.with_suffix('.manifest.json').open('x',encoding='utf8') as f:json.dump(manifest,f,sort_keys=True);f.flush();os.fsync(f.fileno())
  return manifest
 def close(self):self.db.close()
def emit(value):
 sys.__stdout__.write(json.dumps(value,sort_keys=True)+'\n');sys.__stdout__.flush()
def preflight():
 demand(importlib.metadata.version('websockets')=='15.0.1','DEPENDENCY_PIN')
 for name,digest in SCHEMA_HASHES.items():
  path=SCHEMAS_DIR/name;no_reparse(path);demand(hashlib.sha256(path.read_bytes()).hexdigest()==digest,'SCHEMA_PIN')
 demand(shutil.disk_usage(STATE).free>=MIN_DISK,'DISK_LOW')
def close_diagnostic(exc,ws):
 # Neverpersistarbitraryremoteexception/reasontext. Reasoncategory+length+hash
 # permitscorrelationwithoutcredential/privatepayloadinjection. No repr/str(exc).
 received=getattr(exc,'rcvd',None);sent=getattr(exc,'sent',None)
 def side(frame):
  code=getattr(frame,'code',None);reason=getattr(frame,'reason',None)
  if type(code) is not int or not 1000<=code<=4999:code=None
  if type(reason) is not str:reason=''
  safe={'':'EMPTY','keepalive ping timeout':'KEEPALIVE_PING_TIMEOUT','going away':'GOING_AWAY','OK':'OK','normal closure':'NORMAL_CLOSURE'}
  return {'code':code,'reason_category':safe.get(reason,'OTHER_REMOTE_TEXT_NOT_RECORDED'),
          'reason_utf8_bytes':len(reason.encode('utf8',errors='replace')),
          'reason_sha256':hashlib.sha256(reason.encode('utf8',errors='replace')).hexdigest()}
 return {'class':type(exc).__name__ if type(exc).__name__ in ('ConnectionClosedOK','ConnectionClosedError','TimeoutError','OSError','TransportLost','Refused','CancelledError','SessionRefused') else 'OTHER_EXCEPTION',
         'received':side(received),'sent':side(sent),'socket_close_code':getattr(ws,'close_code',None) if type(getattr(ws,'close_code',None)) is int else None}
class ApplicationPing:
 def __init__(self):self.pending=None;self.next_id=100
 def request(self,now):
  demand(self.pending is None,'PING_OVERLAP')
  request={'ping':1,'req_id':self.next_id};self.next_id+=1;self.pending=(request,now);return request
 def accept(self,raw,now):
  obj=decode(raw)
  if obj.get('msg_type')!='ping':return False
  demand(self.pending is not None,'UNEXPECTED_PONG')
  request,sent=self.pending
  demand(set(obj)=={'ping','msg_type','req_id','echo_req'} and obj['ping']=='pong' and type(obj['req_id']) is int and identical(obj['echo_req'],request) and obj['req_id']==request['req_id'],'PONG_CORRELATION')
  demand(now>=sent,'PONG_CLOCK')
  if now-sent>15:raise TransportLost('PONG_TIMEOUT')
  self.pending=None;return True
async def session(store,rid,deadline,on_tick):
 from websockets.asyncio.client import connect
 class NoRedirect(connect):
  def process_redirect(self,exc):return exc
 sid=uuid.uuid4().hex;store.start_session(sid,rid);protocol=Protocol();status='SESSION_UNKNOWN';ws=None;reader=None;failure_recorded=False
 logger=logging.Logger('public_data_only',level=logging.CRITICAL+1);logger.addHandler(logging.NullHandler());logger.propagate=False
 try:
  ws=await NoRedirect(ENDPOINT,proxy=None,additional_headers=None,compression=None,ssl=ssl.create_default_context(),open_timeout=15,close_timeout=5,max_size=MAX_BYTES,max_queue=4,write_limit=16384,ping_interval=30,ping_timeout=10,logger=logger)
  await asyncio.wait_for(ws.send(json.dumps(TIME_REQUEST)),10)
  raw=await asyncio.wait_for(ws.recv(),15);server_time=protocol.server_time(raw)
  store.event('PUBLIC_TIME_RECEIVED',json.dumps({'server_time':server_time,'local_wall':time.time()}))
  await asyncio.wait_for(ws.send(json.dumps(TICK_REQUEST)),10)
  ping=ApplicationPing();next_ping=time.monotonic()+30;last_tick=time.monotonic()
  reader=asyncio.create_task(ws.recv())
  while time.monotonic()<deadline:
   now=time.monotonic()
   if now>=next_ping:
    if ping.pending is not None:raise TransportLost('PONG_TIMEOUT')
    await asyncio.wait_for(ws.send(json.dumps(ping.request(now))),10);next_ping=now+30
   if ping.pending is not None and now-ping.pending[1]>15:raise TransportLost('PONG_TIMEOUT')
   done,_=await asyncio.wait({reader},timeout=min(1,max(.01,deadline-now)))
   if not done:
    if time.monotonic()-last_tick>30:raise TransportLost('TICK_IDLE_30S')
    continue
   raw=reader.result();receipt=time.time();mono=time.monotonic()
   reader=asyncio.create_task(ws.recv())
   if ping.accept(raw,mono):
    store.event('APPLICATION_PONG_RECEIVED',json.dumps({'session_id':sid}));continue
   epoch,quote,quality=protocol.tick(raw)
   store.tick(sid,raw,epoch,quote,receipt,quality);last_tick=mono;on_tick();saude_coletor(True,estado='COLETANDO')
  status='BOUNDED_END'
 except TransportLost as exc:
  store.event('SESSION_DROP_DIAGNOSTIC',json.dumps(dict(session_id=sid,transport_reason='PONG_TIMEOUT' if exc.args==('PONG_TIMEOUT',) else 'TRANSPORT_OTHER',**close_diagnostic(exc,ws)),sort_keys=True));failure_recorded=True
  status='TRANSPORT_GAP';raise
 except SessionRefused as exc:
  store.event('SESSION_DROP_DIAGNOSTIC',json.dumps(dict(session_id=sid,**close_diagnostic(exc,ws)),sort_keys=True));failure_recorded=True
  status='SESSION_REFUSED';raise
 except (sqlite3.Error,OSError) as exc:
  store.event('SESSION_DROP_DIAGNOSTIC',json.dumps(dict(session_id=sid,**close_diagnostic(exc,ws)),sort_keys=True));failure_recorded=True
  status='LOCAL_IO_STOP_NO_RETRY';raise Refused(status) from None
 except Refused as exc:
  store.event('SESSION_DROP_DIAGNOSTIC',json.dumps(dict(session_id=sid,**close_diagnostic(exc,ws)),sort_keys=True));failure_recorded=True
  status='PROTOCOL_STOP_NO_RETRY';raise
 except (KeyboardInterrupt,asyncio.CancelledError):status='CANCELLED';raise
 except Exception as exc:
  store.event('SESSION_DROP_DIAGNOSTIC',json.dumps(dict(session_id=sid,**close_diagnostic(exc,ws)),sort_keys=True));failure_recorded=True
  if getattr(exc,'response',None) is not None or getattr(exc,'status_code',None) is not None:
   status='HTTP_HANDSHAKE_STOP_NO_RETRY';raise Refused(status) from None
  status='TRANSPORT_GAP';raise TransportLost(status) from None
 finally:
  if reader is not None and not reader.done():
   reader.cancel()
   try:await reader
   except BaseException:pass
  closed=True
  if ws is not None:
   task=asyncio.create_task(ws.close())
   try:
    done,pending=await asyncio.wait([task],timeout=10)
    closed=not pending and not task.cancelled() and task.exception() is None
   except BaseException:closed=False
  if not closed:
   store.event('CLOSE_UNKNOWN_OWNER_RETAINED')
   # No reconnect or freeing an unresolved transport owner.
   while True:
    try:await asyncio.Event().wait()
    except BaseException:
     current=asyncio.current_task()
     if current is not None and hasattr(current,'uncancel'):
      while current.cancelling():current.uncancel()
  store.end_session(sid,status)

def checkpoint_error(exc):
 # Backup errors are local-only diagnostics; never arbitrary broker messages.
 # Retain full exception traceback in PRIVATE checkpoint diagnostic, not stdout.
 import traceback
 return {'class':type(exc).__name__,'errno':getattr(exc,'errno',None),
         'winerror':getattr(exc,'winerror',None),'traceback':''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))}
def checkpoint(store,rid,ordinal,kind):
 try:
  manifest=store.backup(rid,ordinal);emit(dict(event=kind,**manifest));return True
 except Exception as exc:
  # If recording fails on primary DB, that error propagates STOP. Never hide a
  # main DB failure as harmless checkpoint trouble.
  store.event('CHECKPOINT_FAILED',json.dumps(checkpoint_error(exc),sort_keys=True))
  emit({'event':'CHECKPOINT_FAILED','ordinal':ordinal,'class':type(exc).__name__,
        'errno':getattr(exc,'errno',None),'winerror':getattr(exc,'winerror',None),
        'primary_collection_continues':True})
  return False
def market_closed_verdict(obj,symbol=SYMBOL):
 # Veredito EXATO: so True se o symbol aparecer EXATAMENTE 1x e TODOS os
 # open/close forem '--'. Qualquer desvio (chave ausente, tipo errado,
 # duplicata, rede) e False - fechado nunca se presume.
 try:markets=obj['trading_times']['markets']
 except (KeyError,TypeError):return False
 if type(markets) is not list:return False
 found=0
 for market in markets:
  if type(market) is not dict:return False
  subs=market.get('submarkets')
  if type(subs) is not list:return False
  for sub in subs:
   if type(sub) is not dict:return False
   syms=sub.get('symbols')
   if type(syms) is not list:return False
   for s in syms:
    if type(s) is not dict:return False
    under=s.get('underlying_symbol');plain=s.get('symbol')
    if under is not None and plain is not None and under!=plain:return False
    if (under if under is not None else plain)!=symbol:continue
    times=s.get('times')
    if type(times) is not dict:return False
    opens=times.get('open');closes=times.get('close')
    if type(opens) is not list or type(closes) is not list or not opens or not closes:return False
    if any(type(x) is not str for x in opens+closes):return False
    if all(x=='--' for x in opens) and all(x=='--' for x in closes):found+=1
    else:return False
 return found==1
def _hms_ascii(x):
 # 'HH:MM:SS' ASCII EXATO -> segundos do dia; '--' -> '--'; resto -> None.
 if x=='--':return '--'
 if type(x) is not str or len(x)!=8 or x[2] !=':' or x[5] !=':':return None
 if not all(c in '0123456789' for c in (x[0:2]+x[3:5]+x[6:8])):return None
 h=int(x[0:2]);m=int(x[3:5]);s=int(x[6:8])
 if h>23 or m>59 or s>59:return None
 return h*3600+m*60+s
def next_opening_from_trading_times(obj,day_midnight,now_epoch,symbol=SYMBOL):
 # ('open_at', epoch) | ('open_now', None) | ('closed', None) |
 # ('invalid', None). Pares open/close validados INTEIROS: cardinalidade
 # igual, HH:MM:SS ASCII exato, '--' so no par completo ['--']/['--'],
 # open<close em cada par, sem sobreposicao (open >= close anterior).
 # symbol EXATAMENTE 1x; nada se presume.
 try:markets=obj['trading_times']['markets']
 except (KeyError,TypeError):return ('invalid',None)
 if type(markets) is not list:return ('invalid',None)
 found=0;intervals=[]
 for market in markets:
  if type(market) is not dict:return ('invalid',None)
  subs=market.get('submarkets')
  if type(subs) is not list:return ('invalid',None)
  for sub in subs:
   if type(sub) is not dict:return ('invalid',None)
   syms=sub.get('symbols')
   if type(syms) is not list:return ('invalid',None)
   for s in syms:
    if type(s) is not dict:return ('invalid',None)
    under=s.get('underlying_symbol');plain=s.get('symbol')
    if under is not None and plain is not None and under!=plain:return ('invalid',None)
    if (under if under is not None else plain)!=symbol:continue
    found+=1
    times=s.get('times')
    if type(times) is not dict:return ('invalid',None)
    opens=times.get('open');closes=times.get('close')
    if type(opens) is not list or type(closes) is not list or not opens or not closes:return ('invalid',None)
    if len(opens)!=len(closes):return ('invalid',None)
    if any(type(x) is not str for x in opens+closes):return ('invalid',None)
    oo=[_hms_ascii(x) for x in opens];cc=[_hms_ascii(x) for x in closes]
    if oo==['--'] and cc==['--']:continue
    if '--' in oo or '--' in cc:return ('invalid',None)
    if any(v is None for v in oo+cc):return ('invalid',None)
    prev_close=-1
    for o,c in zip(oo,cc):
     if o>=c:return ('invalid',None)
     if o<prev_close:return ('invalid',None)
     prev_close=c
     intervals.append((o,c))
 if found!=1:return ('invalid',None)
 now_off=now_epoch-day_midnight
 for o,c in intervals:
  if o<=now_off<c:return ('open_now',None)
 fut=[o for o,c in intervals if o>now_off]
 if fut:return ('open_at',day_midnight+min(fut))
 return ('closed',None)
async def probe_next_opening(store,now_epoch):
 # ('open_at', epoch) | ('open_now', None) | (None, None) = sem veredito.
 # Ate OPEN_PROBE_MAX_DAYS dias a frente (so leitura publica).
 for off in range(OPEN_PROBE_MAX_DAYS):
  day=now_epoch+off*86400
  obj=await _probe_trading_times_obj(store,time.strftime('%Y-%m-%d',time.gmtime(day)))
  if obj is None:return (None,None)
  st,ep=next_opening_from_trading_times(obj,day-(day%86400),now_epoch)
  if st=='open_at':return ('open_at',ep)
  if st=='open_now':return ('open_now',None)
  if st=='invalid':return (None,None)
 return (None,None)
async def _probe_trading_times_obj(store,date_str):
 # Conexao publica curta SEPARADA (read-only, ping desligado, bound 131072).
 # Regras : cancelamento/STOP PROPAGAM; falha de prova = None, mas
 # so DEPOIS de fechamento confirmado; close incerto RETEM o dono (parque
 # infinito, como session) - nenhum transporte seguinte com probe por fechar.
 from websockets.asyncio.client import connect
 class NoRedirect(connect):
  def process_redirect(self,exc):return exc
 logger=logging.Logger('public_data_probe',level=logging.CRITICAL+1);logger.addHandler(logging.NullHandler());logger.propagate=False
 ws=None;obj_out=None
 try:
  ws=await NoRedirect(ENDPOINT,proxy=None,additional_headers=None,compression=None,ssl=ssl.create_default_context(),open_timeout=15,close_timeout=5,max_size=131072,max_queue=4,write_limit=16384,ping_interval=None,logger=logger)
  req={'trading_times':date_str,'req_id':3}
  await asyncio.wait_for(ws.send(json.dumps(req)),10)
  for _ in range(4):
   raw=await asyncio.wait_for(ws.recv(),15)
   obj=decode(raw,bound=131072)
   if obj.get('msg_type')!='trading_times':continue
   demand(set(obj)=={'trading_times','msg_type','req_id','echo_req'} and type(obj['req_id']) is int and obj['req_id']==req['req_id'] and identical(obj['echo_req'],req),'TRADING_TIMES_CORRELATION')
   obj_out=obj;break
 except (KeyboardInterrupt,asyncio.CancelledError):raise
 except SessionRefused as exc:
  # Recusa do PROVEDOR no probe: NUNCA vira veredito; classificada pelo
  # chamador (fora da allowlist = latch imediato). Propaga APOS o close.
  code=exc.args[0] if exc.args and type(exc.args[0]) is str else 'UNSPECIFIED'
  raise ProbeRefused(code) from None
 except BaseException:obj_out=None
 finally:
  if ws is not None:
   closed=True
   task=asyncio.create_task(ws.close())
   try:
    done,pending=await asyncio.wait([task],timeout=10)
    closed=not pending and not task.cancelled() and task.exception() is None
   except BaseException:closed=False
   if not closed:
    store.event('PROBE_CLOSE_UNKNOWN_OWNER_RETAINED')
    # Sem transporte seguinte com dono incerto: retem como session.
    while True:
     try:await asyncio.Event().wait()
     except (GeneratorExit,RuntimeError):
      # Loop/tarefa destruidos (teardown do processo): nada mais a reter.
      return
     except BaseException:
      current=asyncio.current_task()
      if current is not None and hasattr(current,'uncancel'):
       while current.cancelling():current.uncancel()
 return obj_out
async def probe_market_closed(store,now_epoch):
 obj=await _probe_trading_times_obj(store,time.strftime('%Y-%m-%d',time.gmtime(now_epoch)))
 return market_closed_verdict(obj) if obj is not None else False
def reconnect_delay():
 # bounded jitter: neverexceed30s, avoids synchronizedfixedretries.
 return random.uniform(25.0,30.0)
async def calendar_wait(store,target_epoch,sleep=asyncio.sleep,
                        epoch=lambda:int(time.time()),mono=time.monotonic,
                        stop=owner_stop_requested):
 # Espera DURAVEL ate a abertura verificada (+margem), FORA do orcamento de
 # coleta: o deadline de coleta (1..12h) NAO corre enquanto o mercado esta
 # fechado - o chamador desloca o deadline pelo tempo dormido, de forma
 # EXPLICITA (eventos BEGIN/END no log e no store; nada silencioso). Sem
 # conexao ao broker durante a espera; ao acordar a sessao e RE-PROVADA pelo
 # loop do run(). Cancelamento/STOP propagam (fail-closed).
 emit({'event':'CALENDAR_WAIT_BEGIN','target_epoch':target_epoch,
       'block_s':CALENDAR_WAIT_BLOCK_S,'paper_rearmed':False})
 store.event('CALENDAR_WAIT_BEGIN',json.dumps({'target_epoch':target_epoch},sort_keys=True))
 start=mono()
 while True:
  rem=target_epoch-epoch()
  if rem<=0:break
  if stop():
   emit({'event':'CALENDAR_WAIT_STOPPED_BY_OWNER','target_epoch':target_epoch,'paper_rearmed':False})
   store.event('CALENDAR_WAIT_STOPPED_BY_OWNER')
   raise OwnerStop
  # Bloco de 5 min em fatias leves: sentinela STOP lida a cada <=5s.
  block_end=mono()+min(CALENDAR_WAIT_BLOCK_S,rem)
  saude_coletor(True,estado='CALENDAR_WAIT',intervalo=0)
  while mono()<block_end and target_epoch-epoch()>0:
   if stop():
    emit({'event':'CALENDAR_WAIT_STOPPED_BY_OWNER','target_epoch':target_epoch,'paper_rearmed':False})
    store.event('CALENDAR_WAIT_STOPPED_BY_OWNER')
    raise OwnerStop
   await sleep(min(STOP_POLL_S,block_end-mono()))
  left=target_epoch-epoch()
  if left>0:
   emit({'event':'CALENDAR_WAIT_HEARTBEAT','remaining_s':left,
         'target_epoch':target_epoch,'paper_rearmed':False})
 slept=mono()-start
 emit({'event':'CALENDAR_WAIT_END','slept_s':slept,'deadline_shift_s':slept,
       'paper_rearmed':False})
 store.event('CALENDAR_WAIT_END',json.dumps({'slept_s':slept},sort_keys=True))
 return slept

async def run(store,deadline,ladder):
 rid=uuid.uuid4().hex;store.begin_run(rid)
 next_snapshot=time.monotonic()+900;next_status=0;ordinal=0;reconnects=0;consecutive_failures=0;status='STOPPED'
 def progress():
  nonlocal next_status,next_snapshot,ordinal,consecutive_failures
  consecutive_failures=0  # only a validated, durably recorded tick resets streak
  now=time.monotonic()
  if now>=next_status:
   demand(shutil.disk_usage(STATE).free>=MIN_DISK,'DISK_LOW')
   emit(dict(event='LIVE_PUBLIC_DATA_ONLY',**store.summary()));next_status=now+60
  if now>=next_snapshot:
   ordinal+=1;checkpoint(store,rid,ordinal,'CONSISTENT_LOCAL_CHECKPOINT');next_snapshot=now+900
 try:
  while time.monotonic()<deadline:
   try:await session(store,rid,deadline,progress);status='BOUNDED_COMPLETE';break
   except TransportLost:
    reconnects+=1;consecutive_failures+=1
    store.event('TRANSPORT_GAP',json.dumps({'total_reconnects':reconnects,'consecutive_failures':consecutive_failures}))
    if consecutive_failures>=MAX_CONSECUTIVE_FAILURES or reconnects>=MAX_TOTAL_RECONNECTS:raise Refused('RECONNECT_CAP')
    delay=reconnect_delay()
    if consecutive_failures==10:
     store.event('TRANSPORT_ALERT_10_CONSECUTIVE_FAILURES')
     emit({'event':'TRANSPORT_ALERT_10_CONSECUTIVE_FAILURES','consecutive_failures':10,'paper_rearmed':False})
    emit({'event':'DATA_ONLY_RECONNECT_WAIT','delay_seconds':delay,'attempt':reconnects,'consecutive_failures':consecutive_failures,'alert':False,'paper_rearmed':False})
    if time.monotonic()+delay>=deadline:status='BOUNDED_GAP_END';break
    await asyncio.sleep(delay)
   except SessionRefused as exc:
    # Recusa de SESSAO: escada duravel propria, fora dos caps de transporte.
    code=exc.args[0] if exc.args and type(exc.args[0]) is str else 'UNSPECIFIED'
    now_epoch=int(time.time())
    try:csha=hashlib.sha256(code.encode('ascii')).hexdigest()
    except UnicodeEncodeError:csha=''
    closed_proven=False;next_opening_epoch=None
    if code in TRANSIENT_CODES:
     try:res=await probe_next_opening(store,now_epoch)
     except ProbeRefused as pexc:
      # Recusa do PROVEDOR no probe: fora da allowlist = latch IMEDIATO (o
      # erro mais restritivo vence o cooldown transiente da sessao).
      pcode=pexc.args[0] if pexc.args and type(pexc.args[0]) is str else 'UNSPECIFIED'
      if pcode not in TRANSIENT_CODES:
       store.event('SESSION_REFUSAL_CLASSIFIED',json.dumps({'code_in_allowlist':False,'code_sha256':hashlib.sha256(pcode.encode('ascii')).hexdigest(),'ladder_wait':-1,'source':'probe'},sort_keys=True))
       ladder.latch_now(now_epoch)
       raise Refused('SESSION_REFUSAL_LATCH')
      res=(None,None)
     if res[0]=='open_at':
      # Fechado com abertura verificada: dorme ATE a abertura (+margem),
      # SEM consumir a escada; ao acordar a sessao e re-provada pelo loop.
      closed_proven=True;next_opening_epoch=res[1]+OPEN_MARGIN_S
      wait=ladder.record_market_closed_until(now_epoch,next_opening_epoch)
     else:wait=ladder.record(now_epoch)
    elif csha==MARKET_CLOSED_REFUSAL_SHA256:
     # MarketIsClosed do broker: FORA dos 6 transientes (allowlist intacta),
     # mas candidato a prova publica. Proxima abertura VERIFICADA via
     # trading_times (ate OPEN_PROBE_MAX_DAYS dias, so leitura publica):
     # achada = espera duravel ATE ELA (+OPEN_MARGIN_S) SEM consumir a
     # escada, e ao acordar a sessao e re-provada pelo loop; nao achada
     # (ou probe recusado fora da allowlist) = latch permanente.
     try:res=await probe_next_opening(store,now_epoch)
     except ProbeRefused as pexc:
      pcode=pexc.args[0] if pexc.args and type(pexc.args[0]) is str else 'UNSPECIFIED'
      if pcode not in TRANSIENT_CODES:
       store.event('SESSION_REFUSAL_CLASSIFIED',json.dumps({'code_in_allowlist':False,'code_sha256':csha,'ladder_wait':-1,'source':'probe_market_closed'},sort_keys=True))
       ladder.latch_now(now_epoch)
       raise Refused('SESSION_REFUSAL_LATCH')
      res=(None,None)
     if res[0]=='open_at':
      closed_proven=True;next_opening_epoch=res[1]+OPEN_MARGIN_S
      wait=ladder.record_market_closed_until(now_epoch,next_opening_epoch)
     else:wait=ladder.latch_now(now_epoch)
     # 'open_now' = trading_times diz ABERTO agora: divergencia com o erro
     # MarketIsClosed (NAO e folga de calendario) = sem prova = latch.
     # (None,None) = sem abertura verificavel = latch.
    else:wait=ladder.latch_now(now_epoch)
    store.event('SESSION_REFUSAL_CLASSIFIED',json.dumps({'code_in_allowlist':code in TRANSIENT_CODES,'code_sha256':hashlib.sha256(code.encode('ascii')).hexdigest(),'ladder_wait':wait},sort_keys=True))
    if wait<0:raise Refused('SESSION_REFUSAL_LATCH')
    emit({'event':'SESSION_REFUSAL_COOLDOWN','wait_seconds':wait,'market_closed_proven':closed_proven,'next_opening_epoch':next_opening_epoch,'paper_rearmed':False})
    if closed_proven and next_opening_epoch is not None:
     # v9: abertura VERIFICADA = espera de calendario FORA do orcamento de
     # coleta (o deadline so corre com mercado aberto; o deslocamento e
     # explicito, registrado em CALENDAR_WAIT_END). NUNCA BOUNDED_GAP_END por
     # espera de calendario; ao acordar a sessao e re-provada pelo loop.
     deadline+=await calendar_wait(store,next_opening_epoch)
     continue
    if time.monotonic()+wait>=deadline:status='BOUNDED_GAP_END';break
    await asyncio.sleep(wait)
  return rid
 finally:
  store.end_run(rid,status)
  ordinal+=1;checkpoint(store,rid,ordinal,'FINAL_LOCAL_CHECKPOINT')
def wait_ladder_boot(ladder,deadline,now=time.monotonic,sleep=time.sleep,
                     epoch=lambda:int(time.time()),stop=owner_stop_requested):
 # Dois tipos de espera no boot (v9):
 # - espera de CALENDARIO duravel (market_closed_until de abertura VERIFICADA):
 #   FORA do orcamento de coleta - o deadline devolvido anda junto com o
 #   tempo dormido (explicito; reboot honra o alvo restante via status());
 # - cooldown transiente da escada: prazo UNICO , CONSOME o mesmo
 #   deadline do run(); nada de orcamento novo de horas depois da espera.
 # O deadline e monotonico; o restante (rem) vem do relogio de parede da
 # escada - comparacao em duracao, valida entre os dois relogios.
 while True:
  st,rem=ladder.status(epoch())
  if st=='ok':return deadline
  if st=='latched':raise Refused('SESSION_REFUSAL_LATCH')
  mc=ladder.state.get('market_closed_until')
  ep=epoch()
  if type(mc) is int and ep<mc and rem==mc-ep:
   # Blocos de 5 min com heartbeat (CPU ~zero, sem broker); o deadline so
   # anda pelo tempo REALMENTE dormido.
   emit({'event':'CALENDAR_WAIT_BOOT_HEARTBEAT','wait_seconds':rem,'target_epoch':mc,'paper_rearmed':False})
   block_end=now()+min(rem,CALENDAR_WAIT_BLOCK_S)
   saude_coletor(True,estado='CALENDAR_WAIT',intervalo=0)
   while now()<block_end and epoch()<mc:
    if stop():
     emit({'event':'CALENDAR_WAIT_BOOT_STOPPED_BY_OWNER','paper_rearmed':False})
     raise OwnerStop
    t0=now();sleep(min(STOP_POLL_S,block_end-now()));deadline+=now()-t0
   continue
  if now()+rem>=deadline:raise Refused('SESSION_REFUSAL_WINDOW_EXHAUSTED')
  emit({'event':'SESSION_REFUSAL_WAIT_AT_BOOT','wait_seconds':rem,'paper_rearmed':False})
  sleep(min(rem,60))
def main():
 parser=argparse.ArgumentParser(description='Public data-only overnight collection, never orders')
 parser.add_argument('--initialize',action='store_true',help='exclusive one-time DB creation, NO NETWORK')
 parser.add_argument('--hours',type=int,default=8,choices=range(1,13))
 parser.add_argument('--root',default=os.environ.get('ODT_COLETA_ROOT'))
 args=parser.parse_args();store=None
 configura_root(args.root)
 try:
  logging.disable(sys.maxsize);no_reparse(Path(__file__));preflight()
  with Lock():
   store=Store(initialize=args.initialize)
   if args.initialize:emit({'event':'TEST_INITIALIZED_NO_NETWORK','mode':MODE,'paper_state':PAPER_STATE});return 0
   ladder_state=STATE/'public-frxEURUSD-900-data-v1.refusals.json'
   no_reparse(ladder_state);no_reparse(Path(str(ladder_state)+'.latch'))
   ladder=RefusalLadder(str(ladder_state))
   deadline=time.monotonic()+args.hours*3600
   try:deadline=wait_ladder_boot(ladder,deadline)
   except Refused as exc:
    if exc.args==('SESSION_REFUSAL_LATCH',):
     store.event('SESSION_REFUSAL_LATCH_AT_BOOT')
     emit({'event':'SESSION_REFUSAL_LATCH_AT_BOOT','restart_eligible':False,'paper_rearmed':False})
    raise
   with asyncio.Runner() as runner:runner.run(run(store,deadline,ladder))
   saude_coletor(True,estado='PARADO',intervalo=0)
   return 0
 except OwnerStop:
  saude_coletor(True,estado='PARADO',intervalo=0)
  emit({'event':'PUBLIC_DATA_STOP_OWNER_SENTINEL','mode':MODE,'paper_state':PAPER_STATE})
  return 0
 except BaseException as exc:
  if store is not None:
   try:
    category='TRANSPORT_RECONNECT_CAP' if type(exc) is Refused and exc.args==('RECONNECT_CAP',) else 'REVIEW_REQUIRED'
    last_run=store.db.execute('SELECT id FROM runs ORDER BY started DESC LIMIT 1').fetchone()
    store.event('PROCESS_TERMINAL',json.dumps({'run_id':last_run[0] if last_run else None,'category':category,'restart_eligible':category=='TRANSPORT_RECONNECT_CAP'}))
    saude_coletor(False,category)
   except BaseException:pass
  emit({'event':'PUBLIC_DATA_STOP_REVIEW_REQUIRED','mode':MODE,'paper_state':PAPER_STATE});return 1
 finally:
  if store is not None:store.close()
if __name__=='__main__':sys.exit(main())
