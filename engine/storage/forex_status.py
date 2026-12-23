"""Bounded read-only journal projection for eleven Forex roles. No execution."""
import json
import math
import sqlite3
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.ops.linkguard import is_link
from pathlib import Path
from urllib.parse import quote

ROSTER=(('favor','Hikari','vote'),('contra','Yami','vote'),('analyst_technical','Kairo','vote'),
        ('analyst_volatility','Raiden','vote'),('analyst_news','Fumi','vote'),
        ('entry_timer','Tokei','gate'),('timemachine','Azathoth','vote'),
        ('analyst_context_score','Atlas','confidence_modifier'),('synthesis','Fogueira','vote'),
        ('multiround_debate','Hibana','vote'),('risk_debate','Mamoru','vote'))


def read_forex_status(db_path, *, symbol, now_epoch):
    if symbol not in FOREX_UNIVERSE_20261112:
        raise ValueError('invalid_symbol')
    if type(now_epoch) not in (int,float) or not math.isfinite(now_epoch) or now_epoch<=0:
        raise ValueError('invalid_now')
    base=dict(schema_version=1,symbol=symbol,conta=None,execution_allowed=False,
              real_activation_available=False,source='local_journal',live=False,status='unavailable',
              age_s=None,agents=[dict(id=i,name=n,role=r,status='unavailable',direction=None,confidence=None) for i,n,r in ROSTER],
              tokei=dict(status='unavailable',block_new_entries=True,reason_code='unknown'),
              atlas=dict(status='unavailable',adjustment=None,confidence=None,calibrated=False))
    path=Path(db_path).absolute()
    if any(is_link(p) for p in (path,*path.parents)):
        raise ValueError('symlink_forbidden')
    if not path.is_file():
        return base
    conn=sqlite3.connect('file:'+quote(str(path),safe='/')+'?mode=ro',uri=True,timeout=2)
    try:
        conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
        # Latencia (decisão registrada): uma busca por kind usando o indice
        # aditivo idx_journal_kind_id, mesclada por id DESC: resultado
        # identico ao IN (...) unico, mas sem varrer o journal inteiro
        # quando os kinds de forex estao esparsos. Sem o indice (banco
        # legado ainda nao migrado) degrada para o mesmo custo de antes.
        _KINDS=('forex_directional_decision','forex_context_readings','forex_directional_hold')
        _por_id=[]
        for _kind in _KINDS:
            _por_id.extend(conn.execute("SELECT id,ts,kind,payload FROM journal WHERE kind=? ORDER BY id DESC LIMIT 256",(_kind,)).fetchall())
        _por_id.sort(key=lambda _r:-_r[0])
        rows=[(_ts,_kind,_payload) for _id,_ts,_kind,_payload in _por_id[:256]]
        parsed=[]
        for ts,kind,raw in rows:
            if type(raw) is not str or len(raw.encode())>32768:continue
            try:data=json.loads(raw)
            except (ValueError,TypeError):continue
            if type(data) is dict and type(ts) is int:parsed.append((ts,kind,data))
        chosen=None
        for ts,kind,data in parsed:
            scope=data.get('scope')
            if (kind in ('forex_directional_decision','forex_context_readings') and type(scope) is dict and scope.get('symbol')==symbol
                and scope.get('environment')=='demo' and scope.get('broker')=='deriv'
                and scope.get('asset_class')=='forex' and scope.get('product')=='options'
                and scope.get('contract_family')=='rise_fall' and scope.get('duration_s')==900
                and data.get('execution_allowed') is False):
                chosen=(ts,data);break
        if chosen is None:return base
        ts,anchor=chosen
        decision_id=anchor.get('decision_id')
        decision=next((data for _,kind,data in parsed if kind=='forex_directional_decision' and data.get('decision_id')==decision_id),{})
        age=now_epoch-ts/1000
        if age<0:return base
        fresh=age<=30
        base.update(conta='DEMO',status='observed' if fresh else 'stale',age_s=age,live=fresh)
        votes=decision.get('votes',[])
        if type(votes) is not list:raise ValueError('invalid_votes')
        lookup={}
        for row in votes:
            if type(row) is not dict or row.get('agent') in lookup:raise ValueError('invalid_votes')
            lookup[row.get('agent')]=row
        for item in base['agents']:
            if item['role']!='vote':continue
            row=lookup.get(item['id'],{})
            confidence=row.get('confidence')
            if (fresh and row.get('status')=='available' and row.get('action') in ('CALL','PUT')
                    and type(confidence) in (int,float) and math.isfinite(confidence) and 0<=confidence<=1):
                item.update(status='observed',direction=row['action'],confidence=confidence)
            elif not fresh:item['status']='stale'
        if not fresh:return base
        for _,kind,data in parsed:
            if data.get('decision_id')!=decision_id or data.get('execution_allowed') is not False:continue
            if kind=='forex_context_readings' and base['tokei']['status']=='unavailable':
                readings=data.get('readings',{})
                guard=readings.get('entry_timer',{}) if type(readings) is dict else {}
                if (type(guard) is dict and guard.get('enabled') is True
                        and type(guard.get('block_new_entries')) is bool
                        and guard.get('reason_code') in ('clear','market_closed','broker_unknown','calendar_unknown','high_impact_news','inconclusive','official_calendar','official_calendar_invalid','calendars_unavailable')):
                    base['tokei']=dict(status='observed',block_new_entries=guard['block_new_entries'],reason_code=guard['reason_code'])
                    if guard.get('aviso_calendario') is True:base['tokei']['aviso_calendario']=True
            if kind=='forex_directional_hold' and base['atlas']['status']=='unavailable':
                adjustment=data.get('atlas_adjustment');confidence=data.get('consolidated_confidence')
                if (type(adjustment) in (int,float) and math.isfinite(adjustment) and -.05<=adjustment<=.05
                        and type(confidence) in (int,float) and math.isfinite(confidence) and 0<=confidence<=1
                        and data.get('confidence_calibrated') is False):
                    base['atlas']=dict(status='observed',adjustment=adjustment,confidence=confidence,calibrated=False)
        for item in base['agents']:
            if item['role']=='gate':item['status']=base['tokei']['status']
            if item['role']=='confidence_modifier':item['status']=base['atlas']['status']
        return base
    finally:
        conn.close()
