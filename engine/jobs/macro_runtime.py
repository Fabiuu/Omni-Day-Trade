"""Bounded public BCB/Selic research collector. No signals, models or orders."""
import asyncio,json,sqlite3,time,math
from datetime import datetime,timezone
from pathlib import Path
from contextlib import closing
from engine.ops.durable_json import write_text_durable
BCB_URL='https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/20?formato=json'
POLICY='https://dadosabertos.bcb.gov.br/dataset/11-taxa-de-juros---selic/resource/b73edc07-bbac-430c-a2cb-b1639e605fa8'

def parse_selic(raw,now):
    if not isinstance(raw,list) or not 1<=len(raw)<=20:raise ValueError('bounded BCB list required')
    items=[]
    for x in raw:
        if not isinstance(x,dict) or type(x.get('valor')) is not str:raise ValueError('invalid BCB row')
        d=datetime.strptime(x['data'],'%d/%m/%Y').date()
        if d>datetime.fromtimestamp(now,timezone.utc).date():raise ValueError('future date')
        value=float(x['valor'])
        if not math.isfinite(value) or value<0 or value>100:raise ValueError('invalid daily percent')
        items.append(dict(series=11,date=d.isoformat(),value=value,unit='percent_per_day',source='Banco Central do Brasil - SGS11',fetched_at=now,policy_url=POLICY,license='ODbL',asset_scope='BRL_macro_research_only',calibrated=False))
    dates=[x['date'] for x in items]
    if dates!=sorted(set(dates)):raise ValueError('duplicate or unordered dates')
    return items

async def collect(client,db,output):
    async with client.stream('GET',BCB_URL,headers={'User-Agent':'OmniDayT/1.0 personal demo macro research hourly'}) as r:
        if r.status_code!=200:raise RuntimeError('latched_http_'+str(r.status_code))
        body=bytearray()
        async for chunk in r.aiter_bytes():
            if len(body)+len(chunk)>65536:raise ValueError('response size')
            body.extend(chunk)
    now=int(time.time());items=parse_selic(json.loads(body),now)
    with closing(sqlite3.connect(db)) as c, c:
        c.execute('PRAGMA max_page_count=8192')
        c.execute('CREATE TABLE IF NOT EXISTS macro_research(source TEXT,date TEXT,value REAL,fetched_at INTEGER,PRIMARY KEY(source,date))')
        c.executemany('INSERT INTO macro_research VALUES(?,?,?,?) ON CONFLICT(source,date) DO UPDATE SET fetched_at=excluded.fetched_at,value=excluded.value',[(x['source'],x['date'],x['value'],now) for x in items])
    payload=dict(schema='omnidayt.macro_research.v1',generated_at=now,items=items,orders=False,signals=False,model_calls=False)
    write_text_durable(Path(output),json.dumps(payload,indent=2))
    return payload

async def run(db,output):
    import httpx
    # Two measured hourly reads, no indefinite service, no retry after any error.
    async with httpx.AsyncClient(timeout=20,follow_redirects=False,trust_env=False) as client:
        for i in range(2):
            await asyncio.wait_for(collect(client,db,output),timeout=25)
            if i==0:await asyncio.sleep(3600)
