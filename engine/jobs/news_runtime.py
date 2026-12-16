"""Independent, bounded RSS runtime. Approved sources only; no trades or models."""
import asyncio
import os
from datetime import datetime,timezone
import json
from pathlib import Path
try:
    import resource
except ImportError:
    # v22q2 (gate Driver 21:59): Windows nao tem 'resource'. O nome segue
    # existindo como objeto com getrusage (shim de resource_guard), para o
    # monkeypatch do teste pinado achar o atributo; o RSS vem do working
    # set via WindowsBackend (se falhar, 0 e o guard nao dispara).
    from engine.relay.resource_guard import resource_compat as resource
import shutil
import sqlite3
import time
from urllib.parse import urlencode
from engine.ops.durable_json import (OwnerLease, StatusOwnerBusy, read_text_com_retry,  # noqa: F401
                                     lock_for, write_text_durable)
from engine.data.news_sentiment import _clean_title
from engine.data.rss_connector import parse_rss_xml
from engine.data.source_registry import APPROVED_SOURCES, DataSource

BATCH_TWO = (
    DataSource('agencia_brasil_economia','https://agenciabrasil.ebc.com.br/rss/economia/feed.xml','economia','xml','https://agenciabrasil.ebc.com.br/en/about','Agency-produced text with credit, no third-party media','Agência Brasil',900,'approved',False),
    DataSource('agencia_brasil_internacional','https://agenciabrasil.ebc.com.br/rss/internacional/feed.xml','internacional','xml','https://agenciabrasil.ebc.com.br/en/about','Agency-produced text with credit, no third-party media','Agência Brasil',900,'approved',False),
)

GDELT = DataSource('gdelt_geopolitics','https://api.gdeltproject.org/api/v2/doc/doc?'+urlencode(dict(query='(geopolitics OR sanctions OR ceasefire OR conflict)',mode='artlist',format='rss',maxrecords=25,timespan='6h',sort='datedesc')),'geopolitics','rss','https://gdeltproject.org/about.html','GDELT datasets unrestricted free analysis; index metadata only, no third-party article bodies','GDELT Project',900,'approved',False)

_ESPERA_429_GDELT_S=6.5

def _link_https_mesmo_host(link,source_url):
    """decisão registrada (BOJ): o feed lista links http:// do proprio host (que serve https).
    Promove http->https SO quando o host do link e o da fonte; outro host segue descartado."""
    try:
        from urllib.parse import urlsplit
        if isinstance(link,str) and link.startswith('http://'):
            a=urlsplit(link);b=urlsplit(source_url)
            if a.hostname and a.hostname.lower()==(b.hostname or '').lower():
                return 'https://'+link[len('http://'):]
    except Exception:
        pass
    return link

def _rss_kb_windows():
    # Pico de working set do processo em KiB, sem dep nova (psapi via ctypes).
    # Driver gate f140fbf (Windows 64 bits): SEM restype/argtypes o HANDLE de
    # GetCurrentProcess e truncado para int 32 bits e GetProcessMemoryInfo
    # falha com OSError. Assinaturas explicitas nos 2 lados da chamada.
    import ctypes
    from ctypes import wintypes

    class _PMC(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD),
                    ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t)]

    get_current = ctypes.windll.kernel32.GetCurrentProcess
    get_info = ctypes.windll.psapi.GetProcessMemoryInfo
    # windll e COMPARTILHADO: restaura as assinaturas ao sair (outros
    # modulos usam o mesmo objeto, ex. SetPriorityClass do launcher).
    antes = [(f, f.restype, f.argtypes) for f in (get_current, get_info)]
    try:
        get_current.restype = wintypes.HANDLE
        get_current.argtypes = []
        get_info.restype = wintypes.BOOL
        get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        counters = _PMC()
        counters.cb = ctypes.sizeof(_PMC)
        ok = get_info(get_current(), ctypes.byref(counters), counters.cb)
    finally:
        for f, r, at in antes:
            f.restype = r
            f.argtypes = at
    if not ok:
        raise OSError('GetProcessMemoryInfo failed')
    return counters.PeakWorkingSetSize // 1024


def _rss_kb_default(log=None):
    if resource is not None:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    try:
        return _rss_kb_windows()
    except OSError:
        # decisão registrada: medidor falhou -> loga e segue, NUNCA derruba o
        # runtime. Sem medicao = 0 (abaixo de qualquer limite), e o guard
        # rss_limit simplesmente nao dispara nesta rodada.
        if callable(log):
            log('rss_meter_unavailable')
        return 0


class NewsRuntime:
    def __init__(self,db,status_path,*,clock=time.time,monotonic=time.monotonic,include_batch_two=False,include_geopolitics=False,should_stop=None,rss_kb=None,exclusive=True):
        self.db=Path(db);self.status_path=Path(status_path);self.clock=clock;self.monotonic=monotonic
        # Dono único do status: um NewsRuntime vivo por arquivo de status.
        # Levanta StatusOwnerBusy (RuntimeError) se outro já é dono; solta em
        # close()/fim de run(). exclusive=False só para testes isolados.
        self._lease=OwnerLease(self.status_path).acquire() if exclusive else None
        try:
            self._setup(rss_kb,should_stop,include_batch_two,include_geopolitics,monotonic)
        except BaseException:
            self._release()
            raise

    def _release(self):
        lease=getattr(self,'_lease',None)
        if lease is not None:lease.release()

    def close(self):
        try:
            conn=getattr(self,'conn',None)
            if conn is not None:conn.close()
        finally:
            self._release()

    def _setup(self,rss_kb,should_stop,include_batch_two,include_geopolitics,monotonic):
        # Medidor de RSS injetável (testes): padrão lê o pico real do processo.
        # Sem injeção, a suíte inteira de testes pode estourar 128MiB e
        # derrubar o guard por estado global do processo (achado do dev A).
        self.rss_kb=rss_kb or _rss_kb_default
        # Parada controlada opcional (ex.: runner contínuo/arquivo-stop da bandeja):
        # predicate sem argumentos; checado entre fontes e rodadas, nunca durante um fetch.
        self.should_stop=should_stop
        self.sources=APPROVED_SOURCES+(BATCH_TWO if include_batch_two else ()) + ((GDELT,) if include_geopolitics else ())
        self.state={s.id:{'status':'not_started','requests':0,'items':0,'last_success':None} for s in self.sources}
        # Persist stop-on-denial across process restarts, not just within one run.
        if self.status_path.exists():
            try:
                _prev_doc=json.loads(read_text_com_retry(self.status_path))
                previous=_prev_doc['sources']
                self._prev_checked_at=_prev_doc.get('checked_at')
                for key,value in self.state.items():
                    old=previous.get(key,{})
                    if old.get('status','').startswith('latched_'):
                        value.update(old)
                    # Preserva o contador de destraves do rss_recovery entre
                    # reescritas do status. Sem isso, um crash entre o commit
                    # do espelho SQLite e a emissão do status ficaria
                    # indistinguível de um episódio novo (retry infinito).
                    count=old.get('unlatch_count')
                    if type(count) is int and count>=0:
                        value['unlatch_count']=count
            except (ValueError,KeyError,TypeError,AttributeError,OSError):
                raise ValueError('invalid previous status; require operator review')
        self.started=monotonic();self.active=False;self.stop_reason=None
        self.conn=sqlite3.connect(self.db)
        self.conn.execute('CREATE TABLE IF NOT EXISTS source_items(source TEXT,link TEXT,title TEXT,published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,PRIMARY KEY(source,link))')
        # v22q (decisão registrada): validadores condicionais por fonte (ETag/
        # Last-Modified) para revalidacao leve na cadencia de 45 min.
        self.conn.execute('CREATE TABLE IF NOT EXISTS source_state(source TEXT PRIMARY KEY,etag TEXT,last_modified TEXT)')
        self.conn.commit()
        pagesize=self.conn.execute('PRAGMA page_size').fetchone()[0]
        self.conn.execute('PRAGMA max_page_count='+str((32*1024*1024)//pagesize))
        # Latch HTTP herdado (status copiado de outro root): enriquece com o
        # marcador indisponivel + cache local, sem rede e sem request.
        for _sid,_st in self.state.items():
            if _st.get('status','').startswith('latched_http_') and not _st.get('indisponivel'):
                _desde=_st.get('last_attempt')
                if type(_desde) is not int:
                    _desde=getattr(self,'_prev_checked_at',None)
                if type(_desde) is not int:
                    _desde=int(self.clock())
                self._marca_indisponivel(_sid,_st,None,desde=_desde)
            elif _sid=='rba_media' and _st.get('status','').startswith('latched_http_'):
                # Marcador ja existente (migracao de versao anterior): so
                # reaplica a cobertura AUD (leitura local), sem request e
                # sem limpar o latch. Cobertura velha e removida antes.
                for _k in ('cobertura_alternativa','cobertura_eventos_aud','cobertura_eventos_aud_high','cobertura_fetched_utc','cobertura_nota'):
                    _st.pop(_k,None)
                self._cobertura_aud(_st)

    @staticmethod
    def _count(entry):
        v=entry.get('unlatch_count')
        return v if type(v) is int and v>=0 else 0

    def _merge_disk(self,disk_sources):
        """Mescla o estado do disco (escrito por rss_recovery ou por outra
        escrita) antes de gravar. Nunca sobrescreve unlatch_count maior nem
        apaga um latch que o disco tem e a memória não: o disco vence se tem
        unlatch_count maior ou latch que a memória não tem."""
        for key,mem in self.state.items():
            d=disk_sources.get(key)
            if not isinstance(d,dict):continue
            dstat=d.get('status','')
            dstat=dstat if isinstance(dstat,str) else ''
            mstat=mem.get('status','')
            if self._count(d)>self._count(mem) or (dstat.startswith('latched_') and not str(mstat).startswith('latched_')):
                self.state[key]=dict(d)

    def report(self):
        report=dict(active=self.active,stop_reason=self.stop_reason,checked_at=datetime.fromtimestamp(self.clock(),timezone.utc).isoformat(),
                    sources=self.state,db_bytes=self.db.stat().st_size,rows=self.conn.execute('SELECT COUNT(*) FROM source_items').fetchone()[0],
                    terms_scope='approved_registry_sources_only',orders=False,model_calls=False)
        with lock_for(self.status_path):
            extra={}
            if self.status_path.exists():
                try:
                    disk=json.loads(read_text_com_retry(self.status_path))
                    disk_sources=disk['sources']
                    if not isinstance(disk,dict) or not isinstance(disk_sources,dict):raise TypeError
                except (ValueError,KeyError,TypeError,OSError):
                    raise ValueError('status changed to invalid during run; require operator review')
                self._merge_disk(disk_sources)
                extra={k:v for k,v in disk.items() if k not in report}
            encoded=json.dumps({**extra,**report},indent=2)
            write_text_durable(self.status_path,encoded+'\n')
        return report

    def guard(self):
        if self.monotonic()-self.started>=7200:return 'two_hour_checkpoint'
        if self.rss_kb()>=128*1024:return 'rss_limit'
        if self.db.stat().st_size>=32*1024*1024:return 'db_limit'
        if self.conn.execute('SELECT COUNT(*) FROM source_items').fetchone()[0]>=10000:return 'row_limit'
        if shutil.disk_usage(self.db.parent).free<256*1024*1024:return 'disk_free_guard'
        return None

    def _validators(self,source_id):
        """If-None-Match/If-Modified-Since salvos da ultima resposta 200."""
        row=self.conn.execute('SELECT etag,last_modified FROM source_state WHERE source=?',(source_id,)).fetchone()
        out={}
        if row:
            if row[0]:out['If-None-Match']=row[0]
            if row[1]:out['If-Modified-Since']=row[1]
        return out

    def _store_validators(self,source_id,headers):
        # httpx.Headers e case-insensitive; fakes de teste usam dict simples.
        try:
            lowered={str(k).lower():v for k,v in dict(headers).items()}
        except (TypeError,ValueError):
            return
        etag=lowered.get('etag');lastmod=lowered.get('last-modified')
        if etag is None and lastmod is None:return
        self.conn.execute('INSERT INTO source_state VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET etag=excluded.etag,last_modified=excluded.last_modified',
                          (source_id,str(etag) if etag is not None else None,
                           str(lastmod) if lastmod is not None else None))

    async def collect(self,client,source):
        # decisão registrada: o GDELT limita a 1 pedido a cada 5 s por IP e devolve 429
        # mesmo no 1o pedido da rodada (outro consumidor no mesmo IP). So a fonte
        # GDELT repete UMA vez apos a espera; as demais seguem sem retry (latch).
        anterior=self.state[source.id]['status']
        await self._collect_uma(client,source)
        if source.id==GDELT.id and self.state[source.id]['status']=='latched_http_429':
            await asyncio.sleep(_ESPERA_429_GDELT_S)
            self.state[source.id]['status']=anterior
            await self._collect_uma(client,source)

    def _cobertura_aud(self,st):
        # Cobertura alternativa de AUD por LEITURA LOCAL do cache do
        # ff_calendar (arquivo ff-calendar-cache.json do work-root). Opt-in:
        # so com ODT_NEWS_FF_CACHE_PATH; sem a env nada muda. Zero rede, zero
        # cadencia nova. Termos de uso do feed faireconomy: NAO verificados.
        caminho=os.environ.get('ODT_NEWS_FF_CACHE_PATH','').strip()
        if not caminho:return
        try:
            from engine.data.ff_calendar import parse_ff_calendar
            raw=json.loads(Path(caminho).read_text(encoding='utf-8'))
            fetched=float(raw['fetched_utc']);now=float(self.clock())
            if not 0<=now-fetched<86400:return
            eventos=parse_ff_calendar(raw['payload'],now)
            if not eventos:return
            aud=[e for e in eventos if e['currency']=='AUD']
            if not aud:return
            st['cobertura_alternativa']='ff_calendar_AUD'
            st['cobertura_eventos_aud']=len(aud)
            st['cobertura_eventos_aud_high']=sum(1 for e in aud if e['impact']=='High')
            st['cobertura_fetched_utc']=int(fetched)
            st['cobertura_nota']='agenda/impacto, nao texto do RBA; termos de uso do feed nao verificados'
        except (OSError,ValueError,KeyError,TypeError,ImportError):
            self._falhas_cache=getattr(self,'_falhas_cache',0)+1

    def _marca_indisponivel(self,source_id,st,response,desde=None):
        # Marcador explicito (aditivo, so em negativa HTTP): a fonte esta
        # INDISPONIVEL, nunca neutra em silencio. O ultimo dado fica no SQLite
        # (cache); o status so informa idade/linhas e headers de diagnostico
        # (Server, CF-Ray etc.) para distinguir bloqueio de rede/WAF.
        st['indisponivel']=True
        st['indisponivel_motivo']=st['status']
        st['indisponivel_desde']=int(self.clock()) if desde is None else desde
        try:
            row=self.conn.execute('SELECT COUNT(*),MAX(fetched_at) FROM source_items WHERE source=?',(source_id,)).fetchone()
            st['cache_linhas']=int(row[0] or 0)
            st['cache_ultimo_fetched_at']=int(row[1]) if row[1] is not None else None
        except sqlite3.Error:
            self._falhas_cache=getattr(self,'_falhas_cache',0)+1
        if source_id=='rba_media':self._cobertura_aud(st)
        hdrs=getattr(response,'headers',None) or {}
        diag={}
        for k in ('server','cf-ray','x-cache','via','x-akamai-request-id','retry-after'):
            try:
                v=hdrs.get(k)
            except AttributeError:
                v=None
            if v is not None:diag[k]=str(v)[:200]
        if diag:st['resposta_headers']=diag

    async def _collect_uma(self,client,source):
        st=self.state[source.id]
        if st['status'].startswith('latched_'):return
        st['requests']+=1;st['last_attempt']=int(self.clock())
        try:
            headers={'User-Agent':'OmniDayT/1.0 personal research RSS (15-minute cadence)'}
            headers.update(self._validators(source.id))
            async with client.stream('GET',source.url,headers=headers) as response:
                st['http_status']=response.status_code
                if response.status_code==304:
                    # v22q (decisão registrada): 304 = conteudo inalterado; so
                    # bumpara fetched_at (vivacidade do coletor — o frescor
                    # do CONTEUDO segue pelo published <=6h). Sem regravar
                    # titulo/link e sem INSERT (nada duplica).
                    now=int(self.clock())
                    self.conn.execute('UPDATE source_items SET fetched_at=? WHERE source=?',(now,source.id))
                    self.conn.commit();st.update(status='ok',last_success=now)
                    return
                if response.status_code!=200:
                    st['status']='latched_http_'+str(response.status_code)
                    self._marca_indisponivel(source.id,st,response)
                    return
                self._store_validators(source.id,getattr(response,'headers',None) or {})
                body=bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body)+len(chunk)>1024*1024:
                        st['status']='latched_response_size';return
                    body.extend(chunk)
            # Parser unico das fontes aprovadas: rss_connector (RSS 2.0,
            # RDF/RSS 1.0 com dc:date e Atom; gratuito, sem chave). Os
            # filtros do runtime seguem valendo por cima: https (com
            # promocao http do mesmo host), data valida e nao futura,
            # titulo limpo e teto de 100 linhas por fonte/rodada.
            now=int(self.clock());rows=[]
            for entry in parse_rss_xml(bytes(body),source.id,source.url,now):
                title=_clean_title(entry.title)[:1000]
                link=_link_https_mesmo_host(entry.link,source.url)
                epoch=entry.published_at
                if not title or not link.startswith('https://') or len(link)>2048 or epoch<=0 or epoch>now:continue
                rows.append((source.id,link,title,epoch,now,source.attribution))
                if len(rows)>=100:break
            if not rows:st['status']='latched_no_valid_items';return
            if self.conn.execute('SELECT COUNT(*) FROM source_items').fetchone()[0]+len(rows)>10000:
                st['status']='latched_row_limit';return
            self.conn.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?) ON CONFLICT(source,link) DO UPDATE SET fetched_at=excluded.fetched_at',rows)
            self.conn.commit();st.update(status='ok',items=len(rows),last_success=now,response_bytes=len(body))
        except asyncio.CancelledError:raise
        except Exception as exc:st.update(status='latched_'+type(exc).__name__)

    async def collect_round(self,client,*,sleep=asyncio.sleep,context_output=None):
        """UMA rodada sobre todas as fontes (pacing por fonte + guards),
        com o context_output do run(). Aditivo para o servico de 45 min
        (v22q); o run() de checkpoint segue intacto."""
        self.active=True
        try:
            for source in self.sources:
                reason=self.guard()
                if reason:
                    self.stop_reason=reason;return
                if self.should_stop is not None and self.should_stop():
                    self.stop_reason='stop_requested';return
                try:
                    await asyncio.wait_for(self.collect(client,source),timeout=min(25,max(.001,7200-(self.monotonic()-self.started))))
                except asyncio.TimeoutError:
                    self.state[source.id]['status']='latched_deadline'
                self.report()
                await sleep(min(11,max(0,7200-(self.monotonic()-self.started)))) # ECB crawl-delay5s and Agência Brasil10s, no parallel burst.
            self.report()
            if context_output:
                from engine.jobs.source_context_cycle import consume_source_context
                await consume_source_context(self.db,context_output,now_epoch=int(self.clock()))
        finally:
            self.active=False

    async def run(self,client,*,sleep=asyncio.sleep,context_output=None):
        self.active=True
        try:
            while True:
                reason=self.guard()
                if reason:self.stop_reason=reason;break
                if self.should_stop is not None and self.should_stop():
                    self.stop_reason='stop_requested';break
                for source in self.sources:
                    reason=self.guard()
                    if reason:
                        self.stop_reason=reason;return
                    if self.should_stop is not None and self.should_stop():
                        self.stop_reason='stop_requested';return
                    try:
                        await asyncio.wait_for(self.collect(client,source),timeout=min(25,max(.001,7200-(self.monotonic()-self.started))))
                    except asyncio.TimeoutError:
                        self.state[source.id]['status']='latched_deadline'
                    self.report()
                    await sleep(min(11,max(0,7200-(self.monotonic()-self.started)))) # ECB crawl-delay5s and Agência Brasil10s, no parallel burst.
                self.report()
                if context_output:
                    from engine.jobs.source_context_cycle import consume_source_context
                    await consume_source_context(self.db,context_output,now_epoch=int(self.clock()))
                if all(s['status'].startswith('latched_') for s in self.state.values()):
                    self.stop_reason='all_sources_latched';break
                # Minimum15min after the preceding round, no burst catch-up.
                await sleep(min(900,max(0,7200-(self.monotonic()-self.started))))
        finally:
            self.active=False
            try:
                self.report()
            finally:
                self.close()

