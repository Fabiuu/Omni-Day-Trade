"""Espelho JSON local por operação; não substitui ledger nem autoriza ordens."""
import json
from engine.ops.linkguard import is_link
import hashlib
import os
import tempfile
import math
import re
from pathlib import Path

_FOREX_SYMBOLS = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')


def _valid_extra_symbols(extra):
    # Opt-in Driver v15 (ensaios em sintetico 24/7): simbolos extras ADITIVOS
    # em escopo proprio; default None mantem a persistencia forex-only
    # exatamente como antes (fail-closed).
    return (extra is None or (type(extra) is frozenset
            and all(type(s) is str and s not in _FOREX_SYMBOLS
                    and re.fullmatch(r'[A-Za-z0-9_]{1,32}', s) is not None
                    for s in extra)))


def normalize_operation(record, *, extra_symbols=None):
    fields={'schema_version','operation_id','conta','symbol','direction','decided_at',
            'result','profit','confidence','provenance','code_hash'}
    if type(record) is not dict or set(record)!=fields:
        raise ValueError('invalid_operation_fields')
    r=dict(record)
    if type(r['schema_version']) is not int or r['schema_version']!=1:
        raise ValueError('invalid_schema')
    if type(r['operation_id']) is not str or re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}',r['operation_id']) is None:
        raise ValueError('invalid_operation_id')
    if r['conta'] not in ('DEMO','REAL') or type(r['conta']) is not str:
        raise ValueError('invalid_conta')
    if not _valid_extra_symbols(extra_symbols):
        raise ValueError('invalid_extra_symbols')
    if (r['symbol'] not in _FOREX_SYMBOLS
            and not (type(extra_symbols) is frozenset
                     and r['symbol'] in extra_symbols)):
        raise ValueError('invalid_symbol')
    if r['direction'] not in ('CALL','PUT'):
        raise ValueError('invalid_direction')
    if type(r['decided_at']) is not int or not 0<r['decided_at']<=2**53:
        raise ValueError('invalid_decided_at')
    if r['result'] not in ('pending','win','loss','neutral','unavailable'):
        raise ValueError('invalid_result')
    for key,lo,hi in [('confidence',0,1),('profit',-1000000,1000000)]:
        value=r[key]
        if value is None:continue  # confiança ausente não é inventada; resultado valida lucro abaixo
        if type(value) not in (int,float):raise ValueError('invalid_'+key)
        try:valid=math.isfinite(value) and lo<=value<=hi
        except OverflowError:valid=False
        if not valid:raise ValueError('invalid_'+key)
    # confiança pode ser None para settlement source sem confiança; não inventar 0.5
    # validação de profit pending/final permanece inalterada
    if r['result'] in ('pending','unavailable') and r['profit'] is not None:
        raise ValueError('unverified_profit')
    if r['result'] in ('win','loss','neutral') and r['profit'] is None:
        raise ValueError('missing_profit')
    if r['provenance'] not in ('demo_verified','historical_import','hypothetical','real_verified'):
        raise ValueError('invalid_provenance')
    if r['conta']=='REAL' and r['provenance'] not in ('historical_import','real_verified'):
        raise ValueError('real_history_only')
    # v22x37zl (decisão registrada, A): real_verified so existe na conta REAL
    if r['provenance']=='real_verified' and r['conta']!='REAL':
        raise ValueError('invalid_provenance')
    if type(r['code_hash']) is not str or re.fullmatch(r'[0-9a-f]{40}',r['code_hash']) is None:
        raise ValueError('invalid_code_hash')
    return json.loads(json.dumps(r,allow_nan=False))


def load_operation(directory, *, conta, operation_id, extra_symbols=None):
    if type(conta) is not str or conta not in ('DEMO','REAL'):
        raise ValueError('invalid_conta')
    if type(operation_id) is not str or re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}',operation_id) is None:
        raise ValueError('invalid_operation_id')
    root=Path(directory)
    part=root/conta
    name=hashlib.sha256(operation_id.encode('utf-8')).hexdigest()+'.json'
    path=part/name
    if is_link(root) or is_link(part) or is_link(path):
        raise ValueError('symlink_forbidden')
    try:
        with path.open('rb') as source:
            data=source.read(32769)
    except FileNotFoundError:
        return None
    if len(data)>32768:raise ValueError('operation_too_large')
    record=normalize_operation(json.loads(data), extra_symbols=extra_symbols)
    if record['conta']!=conta or record['operation_id']!=operation_id:
        raise ValueError('operation_identity_mismatch')
    return record


def save_operation(directory, record, *, extra_symbols=None):
    normalized=normalize_operation(record, extra_symbols=extra_symbols)
    root=Path(directory)
    part=root/normalized['conta']
    if is_link(root) or is_link(part):raise ValueError('symlink_forbidden')
    part.mkdir(parents=True,exist_ok=True)
    path=part/(hashlib.sha256(normalized['operation_id'].encode('utf-8')).hexdigest()+'.json')
    existing=load_operation(root,conta=normalized['conta'],operation_id=normalized['operation_id'],extra_symbols=extra_symbols)
    if existing is not None:
        if existing!=normalized:raise ValueError('operation_conflict')
        return path
    payload=(json.dumps(normalized,sort_keys=True,ensure_ascii=False,allow_nan=False)+'\n').encode('utf-8')
    fd,temp=tempfile.mkstemp(prefix='.operation-',suffix='.tmp',dir=part)
    try:
        with os.fdopen(fd,'wb') as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        try:
            os.link(temp,path)
        except FileExistsError:
            winner=load_operation(root,conta=normalized['conta'],operation_id=normalized['operation_id'])
            if winner!=normalized:raise ValueError('operation_conflict')
        if os.name!='nt':
            directory_fd=os.open(part,os.O_RDONLY)
            try:os.fsync(directory_fd)
            finally:os.close(directory_fd)
    finally:
        try:os.unlink(temp)
        except FileNotFoundError:pass
    return path
