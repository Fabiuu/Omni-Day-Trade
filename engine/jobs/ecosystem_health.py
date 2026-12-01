"""Local evidence-only readiness. No source calls, model starts or orders."""
import json,math
from pathlib import Path
from datetime import datetime,timezone

def _read(path):
    if path is None:return None,'not_configured'
    p=Path(path)
    try:
        if p.is_symlink() or p.stat().st_size>1024*1024:return None,'invalid'
        data=json.loads(p.read_text())
        if not isinstance(data,dict):return None,'invalid'
        return data,'read'
    except FileNotFoundError:return None,'missing'
    except (OSError,ValueError,UnicodeError):return None,'invalid'

def _age(now,value):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):return None
    return now-value if value<=now else None

def ecosystem_health(*,news_path=None,context_path=None,macro_path=None,symbol='R_100',now):
    if type(now) is not int:raise ValueError('UTC integer clock required')
    if symbol not in ('R_100','R_75','R_50'):raise ValueError('explicit supported symbol required')
    report=dict(schema='omnidayt.ecosystem_health.v1',checked_at=now,symbol=symbol,orders_enabled=False,calibrated=False)
    data,status=_read(news_path);sources=[]
    if data:
        try:
            stamp=datetime.fromisoformat(data['checked_at'])
            age=_age(now,stamp.timestamp()) if stamp.tzinfo is not None else None
        except (KeyError,TypeError,ValueError):age=None
        for name,row in (data.get('sources',{}) if isinstance(data.get('sources'),dict) else {}).items():
            if not isinstance(row,dict):continue
            successage=_age(now,row.get('last_success'))
            state=row.get('status','invalid')
            fresh=state=='ok' and successage is not None and successage<=1800 and age is not None and age<=1800 and data.get('active') is True
            sources.append(dict(source=name,state=state,collection_fresh=fresh,last_success_age_s=successage))
        status='measured' if age is not None and age<=1800 else 'stale_or_invalid'
    report['news']=dict(status=status,sources=sources,active_fresh_count=sum(x['collection_fresh'] for x in sources))
    context,cstatus=_read(context_path)
    age=_age(now,context.get('generated_at')) if context else None
    expiry=context.get('valid_until') if context else None
    expiry_ok=(type(expiry) is int and expiry>now and age is not None
               and type(context.get('generated_at')) is int
               and 0 < expiry-context['generated_at'] <= 900)
    report['source_context']=dict(status=('fresh' if age is not None and age<900 and expiry_ok else 'stale') if context else cstatus,
                                  age_s=age,signal_news_not_applicable=symbol.startswith('R_'),
                                  prepared_context_is_not_model_consumption=True)
    macro,mstatus=_read(macro_path);age=_age(now,macro.get('generated_at')) if macro else None
    report['macro']=dict(status=('fresh_collection' if age is not None and age<=7200 else 'stale') if macro else mstatus,
                        age_s=age,research_only=True,applies_to_r100=False)
    report['fully_integrated']=False # Runtime/settlement/deployment evidence not supplied by this read.
    return report
