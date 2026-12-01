"""Independent fixture archives only. No sender/outbox, live state or permission.
Markers are retrospective; process-crash tests do not prove power-loss durability.
Hash chains do not detect restoration of a valid old copy without an external head.
"""
from contextlib import closing
from dataclasses import dataclass, field, fields
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid
from urllib.parse import quote
from engine.agents import pipeline_trace as pt, directional_adapter as ad, directional_scoreboard as sb

PROFILE = 'ARCHIVAL_FIXTURE_ONLY_V1'
SCHEMA = 'omnidayt_fixture_archive_v1'
APP_ID = 1330463814
MAX_REQUEST = 4*1024*1024
MAX_RESULT = 4*1024*1024  # Potential 8MiB/commit before physical duplication.
MAX_AGGREGATE = 32*1024*1024
MAX_DB = 64*1024*1024
MAX_COMMITS = 1000
GENESIS = ''
CLASSES = {c.__name__: c for c in (pt.Expected, pt.EconomicFixture, pt.Result, pt.State, pt.Intent, ad.Receipt, ad.Bundle, ad.ReplayBundle, sb.Replay, sb.Sample)}

class LedgerError(ValueError):
    pass

@dataclass(frozen=True)
class Reply:
    status: str
    sequence: int = 0
    commit_hash: str = ''
    request_hash: str = ''
    result_hash: str = ''
    admission_blocked: bool = field(default=True, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)
    rollback_detection: str = field(default='ROLLBACK_DETECTION_UNSUPPORTED', init=False)


def _public(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except LedgerError:
            raise
        except sqlite3.OperationalError as e:
            if 'locked' in str(e).lower() or 'busy' in str(e).lower():
                return Reply('BLOCKED_BUSY')
            raise LedgerError('IO_ERROR') from None
        except (sqlite3.DatabaseError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, UnicodeError):
            raise LedgerError('CORRUPT_ARCHIVE' if fn.__name__ == 'recover' else 'INVALID_INPUT') from None
        except OSError:
            raise LedgerError('IO_ERROR') from None
    return call


def _id(v):
    if type(v) is not str or not v or len(v.encode('utf8')) > 128:
        raise LedgerError('INVALID_INPUT')


def _profile(value):
    if type(value) is not str or value!=PROFILE:
        raise LedgerError('UNSUPPORTED_PROFILE')


def _uuid(v):
    _id(v)
    if str(uuid.UUID(v))!=v:
        raise LedgerError('INVALID_INPUT')


def _integer(v):
    if type(v) is not int or not 0 <= v <= 2**53:
        raise LedgerError('INVALID_INPUT')


def _encode(obj, stack=frozenset(), depth=0, budget=None):
    if budget is None:budget=[0]
    budget[0]+=1
    if budget[0]>400000:
        raise LedgerError('LIMIT_EXCEEDED')
    if depth > 40:
        raise LedgerError('LIMIT_EXCEEDED')
    t = type(obj)
    if t in (str, int, bool, type(None)):
        if t is str and len(obj.encode('utf8')) > MAX_REQUEST:
            raise LedgerError('LIMIT_EXCEEDED')
        if t is int and not -2**53 <= obj <= 2**53:
            raise LedgerError('INVALID_INPUT')
        return obj
    if id(obj) in stack:
        raise LedgerError('INVALID_INPUT')
    parents = stack | {id(obj)}
    if t in (tuple, list):
        if len(obj) > 20000:
            raise LedgerError('LIMIT_EXCEEDED')
        return {'@tuple': [_encode(x, parents, depth+1, budget) for x in obj]} if t is tuple else [_encode(x, parents, depth+1, budget) for x in obj]
    if t is dict:
        if len(obj) > 4000 or any(type(k) is not str or k.startswith('@') for k in obj):
            raise LedgerError('INVALID_INPUT')
        return {k: _encode(v, parents, depth+1, budget) for k, v in obj.items()}
    if t in CLASSES.values():
        values = {}
        for f in fields(obj):
            value = getattr(obj, f.name)
            if f.name in ad.FLAGS and value is not False:
                raise LedgerError('INVALID_INPUT')
            values[f.name] = _encode(value, parents, depth+1, budget)
        return {'@class': t.__name__, 'fields': values}
    raise LedgerError('INVALID_INPUT')


def _decode(obj, depth=0):
    if depth > 40:
        raise LedgerError('LIMIT_EXCEEDED')
    if type(obj) is list:
        return [_decode(x, depth+1) for x in obj]
    if type(obj) is dict:
        if set(obj) == {'@tuple'} and type(obj['@tuple']) is list:
            return tuple(_decode(x, depth+1) for x in obj['@tuple'])
        if set(obj) == {'@class', 'fields'}:
            cls = CLASSES.get(obj['@class'])
            values = obj['fields']
            if cls is None or type(values) is not dict or set(values) != {f.name for f in fields(cls)}:
                raise LedgerError('INVALID_INPUT')
            decoded = {k: _decode(v, depth+1) for k, v in values.items()}
            for f in fields(cls):
                if not f.init and decoded[f.name] != f.default:
                    raise LedgerError('INVALID_INPUT')
            return cls(**{f.name: decoded[f.name] for f in fields(cls) if f.init})
        if any(k.startswith('@') for k in obj):
            raise LedgerError('INVALID_INPUT')
        return {k: _decode(v, depth+1) for k, v in obj.items()}
    if type(obj) not in (str, int, bool, type(None)):
        raise LedgerError('INVALID_INPUT')
    return obj


def _dump(obj, limit):
    encoder=json.JSONEncoder(sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',', ':'))
    chunks=[];size=0
    for chunk in encoder.iterencode(_encode(obj)):
        size+=len(chunk.encode('utf8'))
        if size>limit:
            raise LedgerError('LIMIT_EXCEEDED')
        chunks.append(chunk)
    return ''.join(chunks)


def _load(text, limit):
    if type(text) is not str or len(text.encode('utf8')) > limit:
        raise LedgerError('LIMIT_EXCEEDED')
    def pairs(xs):
        out = {}
        for k,v in xs:
            if k in out:
                raise LedgerError('CORRUPT_ARCHIVE')
            out[k] = v
        return out
    def bad(_):
        raise LedgerError('CORRUPT_ARCHIVE')
    return _decode(json.loads(text, object_pairs_hook=pairs, parse_float=bad, parse_constant=bad))


def _hash(domain, text):
    return hashlib.sha256((domain+'\n'+text).encode('utf8')).hexdigest()


def _path(path, create=False):
    if type(path) is not str or not os.path.isabs(path) or path != os.path.normpath(path) or (os.name != 'nt' and '//' in path):
        raise LedgerError('INVALID_PATH')
    parts = Path(path).parts
    current = parts[0]  # '/' no POSIX, 'C:\\' no Windows
    for part in parts[1:-1]:
        current = os.path.join(current, part)
        s = os.lstat(current)
        if not stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode):
            raise LedgerError('INVALID_PATH')
    try:
        s = os.lstat(path)
    except FileNotFoundError:
        if create:
            return None
        raise LedgerError('MISSING_FILE') from None
    if create:
        raise LedgerError('EXISTING_PATH')
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise LedgerError('INVALID_PATH')
    if s.st_size > MAX_DB:
        raise LedgerError('LIMIT_EXCEEDED')
    return s.st_dev, s.st_ino


DDL = (
    "CREATE TABLE meta (singleton INTEGER PRIMARY KEY CHECK(singleton=1), ledger_uuid TEXT NOT NULL, account TEXT NOT NULL, profile TEXT NOT NULL, schema_id TEXT NOT NULL, calculation_version TEXT NOT NULL)",
    "CREATE TABLE commits (seq INTEGER PRIMARY KEY CHECK(seq>0), commit_id TEXT NOT NULL UNIQUE, previous_hash TEXT NOT NULL, request_hash TEXT NOT NULL, result_hash TEXT NOT NULL, commit_hash TEXT NOT NULL UNIQUE, request TEXT NOT NULL, result TEXT NOT NULL)",
    "CREATE TABLE decisions (account TEXT NOT NULL, decision_id TEXT NOT NULL, frozen TEXT NOT NULL, PRIMARY KEY(account,decision_id))",
    "CREATE TABLE contracts (account TEXT NOT NULL, contract_id TEXT NOT NULL, decision_id TEXT NOT NULL, frozen TEXT NOT NULL, PRIMARY KEY(account,contract_id), UNIQUE(account,decision_id))",
    "CREATE TABLE attempts (attempt_id TEXT PRIMARY KEY NOT NULL, account TEXT NOT NULL, decision_id TEXT NOT NULL, frozen TEXT NOT NULL, UNIQUE(account,decision_id))",
    "CREATE TABLE marker_refs (seq INTEGER NOT NULL REFERENCES commits(seq), attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id), PRIMARY KEY(seq,attempt_id))",
    "CREATE TABLE checkpoints (seq INTEGER PRIMARY KEY REFERENCES commits(seq), commit_hash TEXT NOT NULL, result_hash TEXT NOT NULL, body TEXT NOT NULL)",
)
TABLES = ('meta','commits','decisions','contracts','attempts','marker_refs','checkpoints')
TRIGGERS = tuple('CREATE TRIGGER '+table+'_'+operation.lower()+' BEFORE '+operation+' ON '+table+" BEGIN SELECT RAISE(ABORT,'append_only'); END" for table in TABLES for operation in ('UPDATE','DELETE'))


def _schema_snapshot(conn):
    objects = tuple(conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"))
    normalize = lambda row: tuple(' '.join(x.split()) if type(x) is str else x for x in row)
    pragma = []
    for table in TABLES:
        pragma.append((table,tuple(conn.execute('PRAGMA table_info('+table+')')),tuple(conn.execute('PRAGMA foreign_key_list('+table+')'))))
        for row in conn.execute('PRAGMA index_list('+table+')'):
            pragma.append((table,row,tuple(conn.execute('PRAGMA index_info('+row[1]+')'))))
    return tuple(map(normalize,objects)),tuple(pragma)


def _create_schema(conn):
    for sql in DDL+TRIGGERS:
        conn.execute(sql)
    conn.execute('PRAGMA application_id='+str(APP_ID))
    conn.execute('PRAGMA user_version=1')


def _expected_schema():
    with closing(sqlite3.connect(':memory:')) as c:
        _create_schema(c)
        return _schema_snapshot(c)
EXPECTED_SCHEMA = _expected_schema()
SCHEMA_FINGERPRINT = hashlib.sha256(json.dumps(EXPECTED_SCHEMA,separators=(',',':')).encode('utf8')).hexdigest()


def _settings(conn, writing):
    if writing:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA synchronous=FULL')
        conn.execute('PRAGMA busy_timeout=2000')
        # Never switch an existing database from a different journal profile.
    if str(conn.execute('PRAGMA journal_mode').fetchone()[0]).lower() != 'delete':
        raise LedgerError('SETTINGS_MISMATCH')
    if writing and (conn.execute('PRAGMA foreign_keys').fetchone()[0] != 1 or conn.execute('PRAGMA synchronous').fetchone()[0] != 2 or conn.execute('PRAGMA busy_timeout').fetchone()[0] != 2000):
        raise LedgerError('SETTINGS_MISMATCH')


def _uri(path):
    # POSIX mantem a forma original; Windows usa file:///C:/... via pathlib
    if os.name == 'nt':
        return Path(path).as_uri()
    return 'file:'+quote(path,safe='/')


def _open(path, ro=False):
    if os.path.lexists(path+'-wal') or os.path.lexists(path+'-shm'):
        raise LedgerError('SETTINGS_MISMATCH')
    identity = _path(path)
    conn = sqlite3.connect(_uri(path)+'?mode='+('ro' if ro else 'rw'), uri=True, isolation_level=None, timeout=2)
    try:
        if _path(path) != identity:
            raise LedgerError('IDENTITY_MISMATCH')
        _settings(conn,not ro)
        return conn
    except BaseException:
        conn.close(); raise


def _verify(conn, uuid, account):
    if conn.execute('PRAGMA application_id').fetchone()[0] != APP_ID or conn.execute('PRAGMA user_version').fetchone()[0] != 1 or _schema_snapshot(conn) != EXPECTED_SCHEMA:
        raise LedgerError('SCHEMA_MISMATCH')
    if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchall():
        raise LedgerError('CORRUPT_ARCHIVE')
    if conn.execute('SELECT count(*) FROM meta').fetchone()[0]!=1 or any(n is None or n>128 for n in conn.execute('SELECT max(length(CAST(ledger_uuid AS BLOB))),max(length(CAST(account AS BLOB))),max(length(CAST(profile AS BLOB))),max(length(CAST(schema_id AS BLOB))) FROM meta').fetchone()):
        raise LedgerError('LIMIT_EXCEEDED')
    if conn.execute('SELECT * FROM meta').fetchall() != [(1,uuid,account,PROFILE,SCHEMA,pt.VERSION+'|'+ad.VERSION)]:
        raise LedgerError('IDENTITY_MISMATCH')


def _limits(conn):
    row = conn.execute('SELECT count(*),COALESCE(sum(length(CAST(request AS BLOB))+length(CAST(result AS BLOB))),0),COALESCE(max(length(CAST(request AS BLOB))),0),COALESCE(max(length(CAST(result AS BLOB))),0) FROM commits').fetchone()
    if row[0] > MAX_COMMITS or row[1] > MAX_AGGREGATE or row[2] > MAX_REQUEST or row[3] > MAX_RESULT:
        raise LedgerError('LIMIT_EXCEEDED')
    for table in TABLES:
        if conn.execute('SELECT count(*) FROM '+table).fetchone()[0] > MAX_COMMITS*100:
            raise LedgerError('LIMIT_EXCEEDED')
    binding_bytes=0
    for table in TABLES:
        for col in conn.execute('PRAGMA table_info('+table+')'):
            if col[2]=='TEXT' and col[1] not in ('request','result','frozen','body'):
                if conn.execute('SELECT COALESCE(max(length(CAST('+col[1]+' AS BLOB))),0) FROM '+table).fetchone()[0]>256:
                    raise LedgerError('LIMIT_EXCEEDED')
    for table in ('decisions','contracts','attempts'):
        size,largest=conn.execute('SELECT COALESCE(sum(length(CAST(frozen AS BLOB))),0),COALESCE(max(length(CAST(frozen AS BLOB))),0) FROM '+table).fetchone()
        binding_bytes+=size
        if largest>MAX_REQUEST:
            raise LedgerError('LIMIT_EXCEEDED')
    checkpoints=conn.execute('SELECT COALESCE(sum(length(CAST(body AS BLOB))),0),COALESCE(max(length(CAST(body AS BLOB))),0) FROM checkpoints').fetchone()
    if checkpoints[1]>MAX_RESULT or row[1]+checkpoints[0]+binding_bytes>MAX_AGGREGATE or conn.execute('SELECT 1 FROM commits JOIN checkpoints USING(seq) WHERE length(CAST(result AS BLOB))+length(CAST(body AS BLOB))>? LIMIT 1',(MAX_RESULT,)).fetchone():
        raise LedgerError('LIMIT_EXCEEDED')
    return row[0],row[1]+checkpoints[0]+binding_bytes


def _request(uuid,account,commit_id,previous_sequence,previous_hash,events,manifest,expected):
    for v in (uuid,account,commit_id):
        _id(v)
    _uuid(uuid)
    _integer(previous_sequence)
    if type(previous_hash) is not str or (previous_hash and (len(previous_hash)!=64 or any(c not in '0123456789abcdef' for c in previous_hash))):
        raise LedgerError('INVALID_INPUT')
    if type(expected) is not pt.Expected or type(events) is not tuple:
        raise LedgerError('INVALID_INPUT')
    if len(events)>100 or any(type(getattr(expected,f.name)) is not tuple or len(getattr(expected,f.name))>100 for f in fields(expected) if f.name!='account'):
        raise LedgerError('LIMIT_EXCEEDED')
    return dict(profile=PROFILE,schema=SCHEMA,ledger_uuid=uuid,account=account,commit_id=commit_id,trace_id=ad.load_json(manifest)['trace_id'],previous_sequence=previous_sequence,previous_hash=previous_hash,events=events,manifest=manifest,expected=expected)


def _reduce_request(d):
    if type(d) is not dict or set(d) != {'profile','schema','ledger_uuid','account','commit_id','trace_id','previous_sequence','previous_hash','events','manifest','expected'} or d['profile'] != PROFILE or d['schema'] != SCHEMA:
        raise LedgerError('INVALID_INPUT')
    _id(d['commit_id']);_id(d['ledger_uuid']);_id(d['account']);_id(d['trace_id'])
    _uuid(d['ledger_uuid']);_integer(d['previous_sequence'])
    rebuilt=_request(d['ledger_uuid'],d['account'],d['commit_id'],d['previous_sequence'],d['previous_hash'],d['events'],d['manifest'],d['expected'])
    if rebuilt!=d:
        raise LedgerError('INVALID_INPUT')
    if ad.load_json(d['manifest'])['trace_id']!=d['trace_id']:
        raise LedgerError('INVALID_INPUT')
    if d['account'] != d['expected'].account:
        raise LedgerError('IDENTITY_MISMATCH')
    # Validate even unused economic fixtures, not only those selected by events.
    for fixture in d['expected'].economics:
        if type(fixture) is not pt.EconomicFixture:
            raise LedgerError('INVALID_INPUT')
        _id(fixture.fixture_id)
        ad.replay_set(fixture.bundles,expected_receipts=fixture.expected_receipts,expected_terminals=fixture.expected_terminals,outcomes=fixture.outcomes,initial_weights=fixture.initial_weights)
    return pt.run_trace(d['events'],manifest=d['manifest'],expected=d['expected'])


def _binding_rows(d,result):
    expected = d['expected'];account=d['account'];receipts={r.digest:ad.revalidate(r) for r in expected.receipts}
    decisions={};contracts={};attempts={}
    for intent in result.state.intents:
        scope=receipts[intent.receipt_digest]['inputs']['trusted']['scope']
        key=(account,scope['decision_id'])
        frozen=_dump(dict(receipt=intent.receipt_digest,scope=scope),MAX_REQUEST)
        if key in decisions and decisions[key]!=frozen:
            raise LedgerError('CORRUPT_ARCHIVE')
        decisions[key]=frozen
        attempts[intent.attempt_id]=(account,scope['decision_id'],_dump(dict(receipt=intent.receipt_digest,generation=intent.generation,intent_id=intent.intent_id,state='ATTEMPT_UNKNOWN'),MAX_REQUEST))
    # Reserved-but-not-attempted decisions also get immutable identity rows.
    for acc,decision in result.state.decisions:
        candidates=[r for r in expected.receipts if receipts[r.digest]['inputs']['trusted']['scope']['decision_id']==decision]
        if (acc,decision) not in decisions:
            admitted=[h[2].reserved_receipt for h in result.history if h[2].reserved_receipt in {r.digest for r in candidates}]
            if not admitted:
                raise LedgerError('CORRUPT_ARCHIVE')
            digest=admitted[0];scope=receipts[digest]['inputs']['trusted']['scope']
            decisions[(acc,decision)]=_dump(dict(receipt=digest,scope=scope),MAX_REQUEST)
    accepted_ids={ad.load_json(h[1])['payload']['fixture_id'] for h in result.history if ad.load_json(h[1])['kind']=='accepted' and h[2].reason=='OBSERVED'}
    for accept in expected.acceptances:
        if accept['fixture_id'] not in accepted_ids or accept['contract'] not in result.state.contracts:
            continue
        scope=receipts[accept['receipt_digest']]['inputs']['trusted']['scope']
        frozen=dict(decision_id=scope['decision_id'],receipt=accept['receipt_digest'],direction=accept['direction'],attempt_id=accept['attempt_id'])
        executions=[]
        for fixture in expected.economics:
            for bundle in fixture.bundles:
                if bundle.execution is None:
                    continue
                execution=ad.load_json(bundle.execution)
                if execution['contract']==accept['contract']:
                    # Terminal/correction provenance belongs to each trace, but
                    # the original execution/order is immutable across traces.
                    if execution['account']!=account or bundle.receipt.digest!=accept['receipt_digest']:
                        raise LedgerError('INVALID_INPUT')
                    executions.append(bundle.execution)
        if len(set(executions))>1:
            raise LedgerError('INVALID_INPUT')
        frozen['execution']=executions[0] if executions else None
        key=(account,accept['contract']);value=_dump(frozen,MAX_REQUEST)
        if key in contracts and contracts[key]!=value:
            raise LedgerError('CORRUPT_ARCHIVE')
        contracts[key]=value
    return decisions,contracts,attempts


def _commit_hash(req_hash,result_hash,seq,previous,uuid):
    return _hash('COMMIT_V1',_dump(dict(request_hash=req_hash,result_hash=result_hash,sequence=seq,previous_hash=previous,ledger_uuid=uuid,profile=PROFILE,schema=SCHEMA),MAX_REQUEST))


def _inspect(conn,uuid,account):
    _verify(conn,uuid,account);_limits(conn)
    previous='';sequence=0;decisions={};contracts={};attempts={};refs=set();checkpoints=[]
    # Bounds verified before loading the payload cells.
    for seq,cid,prev,rh,sh,ch,request,result_text in conn.execute('SELECT * FROM commits ORDER BY seq'):
        if seq != sequence+1 or prev != previous or _hash('REQUEST_V1',request)!=rh or _hash('RESULT_V1',result_text)!=sh:
            raise LedgerError('CORRUPT_ARCHIVE')
        d=_load(request,MAX_REQUEST)
        if d['previous_sequence']!=seq-1 or d['previous_hash']!=prev or d['ledger_uuid']!=uuid or d['account']!=account or d['commit_id']!=cid or _dump(d,MAX_REQUEST)!=request:
            raise LedgerError('CORRUPT_ARCHIVE')
        recomputed=_reduce_request(d)
        if _dump(recomputed,MAX_RESULT)!=result_text or _commit_hash(rh,sh,seq,prev,uuid)!=ch:
            raise LedgerError('CORRUPT_ARCHIVE')
        ds,cs,ats=_binding_rows(d,recomputed)
        for target,source in ((decisions,ds),(contracts,cs),(attempts,ats)):
            for key,value in source.items():
                if key in target and target[key]!=value:
                    raise LedgerError('CORRUPT_ARCHIVE')
                target[key]=value
        refs.update((seq,key) for key in ats)
        checkpoints.append((seq,ch,sh,_dump(recomputed.state,MAX_RESULT)));sequence=seq;previous=ch
    if dict(((a,b),c) for a,b,c in conn.execute('SELECT * FROM decisions'))!=decisions or dict(((a,b),(decision,c)) for a,b,decision,c in conn.execute('SELECT * FROM contracts'))!={key:(_load(value,MAX_REQUEST)['decision_id'],value) for key,value in contracts.items()} or dict((i,(a,b,f)) for i,a,b,f in conn.execute('SELECT * FROM attempts'))!=attempts or set(conn.execute('SELECT * FROM marker_refs'))!=refs or list(conn.execute('SELECT * FROM checkpoints ORDER BY seq'))!=checkpoints:
        raise LedgerError('CORRUPT_ARCHIVE')
    return sequence,previous


def _fault(hook,stage):
    if hook is not None:
        hook(stage)  # Private fault-injection only, never a sender/outbox callback.


@_public
def initialize(path, *, ledger_uuid, account, profile=PROFILE):
    _profile(profile)
    _uuid(ledger_uuid);_id(account);_path(path,True)
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
    os.close(fd)
    conn=None
    try:
        conn=_open(path);conn.execute('BEGIN IMMEDIATE');_create_schema(conn)
        conn.execute('INSERT INTO meta VALUES(1,?,?,?,?,?)',(ledger_uuid,account,PROFILE,SCHEMA,pt.VERSION+'|'+ad.VERSION));conn.execute('COMMIT')
        _verify(conn,ledger_uuid,account)
        return Reply('INIT_OK')
    finally:
        if conn is not None:conn.close()


@_public
def recover(path, *, ledger_uuid, account, expected_head=None, profile=PROFILE):
    _profile(profile)
    _uuid(ledger_uuid);_id(account)
    conn=_open(path,True)
    try:
        conn.execute('BEGIN')
        seq,head=_inspect(conn,ledger_uuid,account)
        if expected_head is not None and expected_head!=(seq,head):
            return Reply('BLOCKED_HEAD_CONFLICT',seq,head)
        return Reply('HISTORY_ONLY',seq,head)
    finally:
        conn.close()


@_public
def append(path, *, ledger_uuid, account, commit_id, previous_sequence, previous_hash, events, manifest, expected, profile=PROFILE, _test_fault=None):
    _profile(profile)
    d=_request(ledger_uuid,account,commit_id,previous_sequence,previous_hash,events,manifest,expected)
    request=_dump(d,MAX_REQUEST)  # Bound request before reduction.
    rh=_hash('REQUEST_V1',request)
    d=_load(request,MAX_REQUEST)  # Revalidate a canonical reloaded copy, no caller object aliases.
    conn=_open(path);committing=False
    try:
        _fault(_test_fault,'before_begin');conn.execute('BEGIN IMMEDIATE');_fault(_test_fault,'after_begin')
        headseq,head=_inspect(conn,ledger_uuid,account)
        old=conn.execute('SELECT seq,request_hash,result_hash,commit_hash,request FROM commits WHERE commit_id=?',(commit_id,)).fetchone()
        if old:
            if old[1]!=rh or old[4]!=request:
                raise LedgerError('COMMIT_ID_CONFLICT')
            return Reply('IDEMPOTENT_EXISTING',old[0],old[3],old[1],old[2])
        if (headseq,head)!=(previous_sequence,previous_hash):
            return Reply('BLOCKED_HEAD_CONFLICT',headseq,head)
        result=_reduce_request(d);result_text=_dump(result,MAX_RESULT);checkpoint=_dump(result.state,MAX_RESULT);sh=_hash('RESULT_V1',result_text)
        count,total=_limits(conn)
        combined=len(result_text.encode('utf8'))+len(checkpoint.encode('utf8'))
        if count>=MAX_COMMITS or combined>MAX_RESULT or total+len(request.encode('utf8'))+combined>MAX_AGGREGATE:
            raise LedgerError('LIMIT_EXCEEDED')
        seq=headseq+1;ch=_commit_hash(rh,sh,seq,head,ledger_uuid)
        conn.execute('INSERT INTO commits VALUES(?,?,?,?,?,?,?,?)',(seq,commit_id,head,rh,sh,ch,request,result_text));_fault(_test_fault,'after_commit_row')
        ds,cs,ats=_binding_rows(d,result)
        for table,mapping in (('decisions',ds),('contracts',cs)):
            cols=('account','decision_id') if table=='decisions' else ('account','contract_id')
            for key,value in mapping.items():
                oldrow=conn.execute('SELECT frozen FROM '+table+' WHERE '+cols[0]+'=? AND '+cols[1]+'=?',key).fetchone()
                if oldrow and oldrow[0]!=value:return Reply('BLOCKED_BINDING_CONFLICT')
                if not oldrow:
                    if table=='contracts':
                        decision=_load(value,MAX_REQUEST)['decision_id']
                        other=conn.execute('SELECT contract_id FROM contracts WHERE account=? AND decision_id=?',(key[0],decision)).fetchone()
                        if other and other[0]!=key[1]:return Reply('BLOCKED_BINDING_CONFLICT')
                        conn.execute('INSERT INTO contracts VALUES(?,?,?,?)',key+(decision,value))
                    else:
                        conn.execute('INSERT INTO decisions VALUES(?,?,?)',key+(value,))
        _fault(_test_fault,'after_bindings')
        for ident,(acc,decision,frozen) in ats.items():
            oldrow=conn.execute('SELECT account,decision_id,frozen FROM attempts WHERE attempt_id=?',(ident,)).fetchone()
            if oldrow and oldrow!=(acc,decision,frozen):return Reply('BLOCKED_BINDING_CONFLICT')
            if not oldrow:
                if conn.execute('SELECT 1 FROM attempts WHERE account=? AND decision_id=?',(acc,decision)).fetchone():return Reply('BLOCKED_BINDING_CONFLICT')
                conn.execute('INSERT INTO attempts VALUES(?,?,?,?)',(ident,acc,decision,frozen))
            conn.execute('INSERT INTO marker_refs VALUES(?,?)',(seq,ident))
        _fault(_test_fault,'after_markers')
        conn.execute('INSERT INTO checkpoints VALUES(?,?,?,?)',(seq,ch,sh,checkpoint));_fault(_test_fault,'after_checkpoint')
        _limits(conn)
        if conn.execute('PRAGMA page_count').fetchone()[0]*conn.execute('PRAGMA page_size').fetchone()[0]>MAX_DB:
            raise LedgerError('LIMIT_EXCEEDED')
        _fault(_test_fault,'before_commit');committing=True;conn.execute('COMMIT')
        _fault(_test_fault,'after_commit')
        conn.close();conn=None
        check=_open(path,True)
        try:
            check.execute('BEGIN');_inspect(check,ledger_uuid,account)
            row=check.execute('SELECT seq,commit_hash FROM commits WHERE commit_id=?',(commit_id,)).fetchone()
            if row!=(seq,ch):return Reply('UNCONFIRMED_LOCAL_COMMIT')
        finally:check.close()
        return Reply('APPEND_OK',seq,ch,rh,sh)
    except Exception:
        if committing:
            return Reply('UNCONFIRMED_LOCAL_COMMIT')
        raise
    finally:
        if conn is not None:
            if conn.in_transaction:conn.execute('ROLLBACK')
            conn.close()
