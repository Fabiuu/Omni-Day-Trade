import pytest
from engine.jobs.news_runtime import NewsRuntime
NOW=1794082800
class Response:
    def __init__(self,code=403,headers=None):
        self.status_code=code;self.headers=headers or {}
    async def __aenter__(self):return self
    async def __aexit__(self,*a):pass
    async def aiter_bytes(self):
        yield b''
class Client:
    def __init__(self,response):self.response=response;self.calls=0
    def stream(self,*a,**kw):
        self.calls+=1;return self.response
def _rt(tmp_path):
    return NewsRuntime(tmp_path/'rss.db',tmp_path/'status.json',clock=lambda:NOW)
@pytest.mark.asyncio
async def test_403_marca_indisponivel_com_cache_e_headers(tmp_path):
    r=_rt(tmp_path);s=[x for x in r.sources if x.id=='rba_media'][0]
    r.conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',('rba_media','https://x.test/1','t',NOW-9000,NOW-8000,'RBA'))
    r.conn.commit()
    c=Client(Response(403,{'server':'AkamaiGHost','cf-ray':'abc'}))
    await r.collect(c,s)
    st=r.state['rba_media']
    assert st['status']=='latched_http_403' and st['indisponivel'] is True
    assert st['indisponivel_motivo']=='latched_http_403' and st['indisponivel_desde']==NOW
    assert st['cache_linhas']==1 and st['cache_ultimo_fetched_at']==NOW-8000
    assert st['resposta_headers']=={'server':'AkamaiGHost','cf-ray':'abc'}
    assert r.conn.execute('SELECT COUNT(*) FROM source_items').fetchone()[0]==1
    await r.collect(c,s);assert c.calls==1
    r.conn.close()
@pytest.mark.asyncio
async def test_sem_cache_e_sem_headers(tmp_path):
    r=_rt(tmp_path);s=r.sources[0]
    await r.collect(Client(Response(429)),s)
    st=r.state[s.id]
    assert st['indisponivel'] is True and st['cache_linhas']==0 and st['cache_ultimo_fetched_at'] is None
    assert 'resposta_headers' not in st
    r.conn.close()
@pytest.mark.asyncio
async def test_fonte_ok_nao_ganha_campos(tmp_path):
    r=_rt(tmp_path);s=r.sources[0]
    class Ok(Response):
        async def aiter_bytes(self):
            yield b'<rss><channel><item><title>Rate</title><link>https://example.test/r</link><pubDate>Sat, 07 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>'
    await r.collect(Client(Ok(200)),s)
    assert r.state[s.id]['status']=='ok' and 'indisponivel' not in r.state[s.id]
    r.conn.close()
@pytest.mark.asyncio
async def test_latch_herdado_ganha_marcador_sem_request(tmp_path):
    import json,shutil
    old=tmp_path/'old';old.mkdir();new=tmp_path/'new';new.mkdir()
    r=NewsRuntime(old/'n.db',old/'s.json',clock=lambda:NOW)
    r.state['rba_media'].update(status='latched_http_403',http_status=403,requests=1,last_attempt=NOW-500)
    (old/'s.json').write_text(json.dumps(r.report()));r.close()
    shutil.copy(old/'s.json',new/'s.json')
    r2=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW+10)
    st=r2.state['rba_media']
    assert st['indisponivel'] is True and st['indisponivel_motivo']=='latched_http_403'
    assert st['indisponivel_desde']==NOW-500 and st['cache_linhas']==0 and st['cache_ultimo_fetched_at'] is None
    c=Client(Response(200));s=[x for x in r2.sources if x.id=='rba_media'][0]
    await r2.collect(c,s)
    assert c.calls==0 and st['status']=='latched_http_403'
    assert 'indisponivel' not in r2.state['federal_reserve']
    r2.close()
def _ff_cache(path,moeda,fetched=NOW-60):
    from datetime import datetime,timezone
    d=datetime.fromtimestamp(NOW,timezone.utc).isoformat()
    ev=[dict(title='Cash Rate',country=moeda,date=d,impact='High',forecast='',previous='')]
    path.write_text(json.dumps({'fetched_utc':fetched,'payload':json.dumps(ev)}))
import json
@pytest.mark.asyncio
async def test_cobertura_alternativa_ff_aud(tmp_path,monkeypatch):
    p=tmp_path/'ff.json';_ff_cache(p,'AUD')
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    r=_rt(tmp_path);s=[x for x in r.sources if x.id=='rba_media'][0]
    await r.collect(Client(Response(403)),s)
    st=r.state['rba_media']
    assert st['cobertura_alternativa']=='ff_calendar_AUD' and st['cobertura_eventos_aud']==1 and st['cobertura_eventos_aud_high']==1
    assert 'nao verificados' in st['cobertura_nota']
    # outra fonte negada nao ganha cobertura
    await r.collect(Client(Response(403)),r.sources[0])
    assert 'cobertura_alternativa' not in r.state[r.sources[0].id]
    r.conn.close()
@pytest.mark.asyncio
@pytest.mark.parametrize('moeda,env',[('USD',True),('AUD',False)])
async def test_sem_cobertura_quando_sem_aud_ou_sem_env(tmp_path,monkeypatch,moeda,env):
    p=tmp_path/'ff.json';_ff_cache(p,moeda)
    if env:monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    else:monkeypatch.delenv('ODT_NEWS_FF_CACHE_PATH',raising=False)
    r=_rt(tmp_path);s=[x for x in r.sources if x.id=='rba_media'][0]
    await r.collect(Client(Response(403)),s)
    assert 'cobertura_alternativa' not in r.state['rba_media'] and r.state['rba_media']['indisponivel'] is True
    r.conn.close()
@pytest.mark.asyncio
async def test_cache_velho_ou_ausente_nao_cobre(tmp_path,monkeypatch):
    p=tmp_path/'ff.json';_ff_cache(p,'AUD',fetched=NOW-90000)
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    r=_rt(tmp_path);s=[x for x in r.sources if x.id=='rba_media'][0]
    await r.collect(Client(Response(403)),s)
    assert 'cobertura_alternativa' not in r.state['rba_media']
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(tmp_path/'nao_existe.json'))
    r2=NewsRuntime(tmp_path/'r2.db',tmp_path/'s2.json',clock=lambda:NOW)
    await r2.collect(Client(Response(403)),[x for x in r2.sources if x.id=='rba_media'][0])
    assert 'cobertura_alternativa' not in r2.state['rba_media']
    r.conn.close();r2.conn.close()
@pytest.mark.asyncio
async def test_latch_herdado_tambem_ganha_cobertura(tmp_path,monkeypatch):
    p=tmp_path/'ff.json';_ff_cache(p,'AUD')
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    import shutil
    old=tmp_path/'old';old.mkdir();new=tmp_path/'new';new.mkdir()
    monkeypatch.delenv('ODT_NEWS_FF_CACHE_PATH')
    r=NewsRuntime(old/'n.db',old/'s.json',clock=lambda:NOW)
    r.state['rba_media'].update(status='latched_http_403',requests=1,last_attempt=NOW-500)
    (old/'s.json').write_text(json.dumps(r.report()));r.close()
    shutil.copy(old/'s.json',new/'s.json')
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    r2=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW)
    st=r2.state['rba_media']
    assert st['indisponivel'] is True and st['cobertura_alternativa']=='ff_calendar_AUD'
    c=Client(Response(200));await r2.collect(c,[x for x in r2.sources if x.id=='rba_media'][0])
    assert c.calls==0
    r2.close()
def _copia_status_preexistente(tmp_path,extra):
    import shutil
    old=tmp_path/'old';old.mkdir();new=tmp_path/'new';new.mkdir()
    r=NewsRuntime(old/'n.db',old/'s.json',clock=lambda:NOW)
    r.state['rba_media'].update(status='latched_http_403',requests=1,last_attempt=NOW-500,
        indisponivel=True,indisponivel_motivo='latched_http_403',indisponivel_desde=NOW-500,
        cache_linhas=0,cache_ultimo_fetched_at=None,**extra)
    (old/'s.json').write_text(json.dumps(r.report()));r.close()
    shutil.copy(old/'s.json',new/'s.json')
    return new
@pytest.mark.asyncio
async def test_migracao_marcador_preexistente_recebe_cobertura(tmp_path,monkeypatch):
    # status de versao anterior (70c9e20e): indisponivel ja true, sem cobertura
    p=tmp_path/'ff.json';_ff_cache(p,'AUD')
    new=_copia_status_preexistente(tmp_path,{})
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    r2=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW)
    st=r2.state['rba_media']
    assert st['status']=='latched_http_403' and st['indisponivel_desde']==NOW-500
    assert st['cobertura_alternativa']=='ff_calendar_AUD' and st['cobertura_eventos_aud']==1
    c=Client(Response(200));await r2.collect(c,[x for x in r2.sources if x.id=='rba_media'][0])
    assert c.calls==0 and st['status']=='latched_http_403'
    r2.close()
@pytest.mark.asyncio
async def test_cobertura_velha_some_quando_cache_deixa_de_cobrir(tmp_path,monkeypatch):
    p=tmp_path/'ff.json';_ff_cache(p,'USD')
    new=_copia_status_preexistente(tmp_path,dict(cobertura_alternativa='ff_calendar_AUD',cobertura_eventos_aud=9))
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    r2=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW)
    st=r2.state['rba_media']
    assert 'cobertura_alternativa' not in st and st['indisponivel'] is True
    r2.close()
@pytest.mark.asyncio
async def test_migracao_sem_env_nao_mexe(tmp_path,monkeypatch):
    monkeypatch.delenv('ODT_NEWS_FF_CACHE_PATH',raising=False)
    new=_copia_status_preexistente(tmp_path,{})
    r2=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW)
    assert 'cobertura_alternativa' not in r2.state['rba_media']
    r2.close()
@pytest.mark.asyncio
async def test_upgrade_estado_70c9_real_e_idempotente(tmp_path,monkeypatch):
    # Formato do 70c9e20e: indisponivel+cache+resposta_headers, SEM cobertura.
    import shutil
    p=tmp_path/'ff.json';_ff_cache(p,'AUD')
    monkeypatch.setenv('ODT_NEWS_FF_CACHE_PATH',str(p))
    new=_copia_status_preexistente(tmp_path,dict(http_status=403,resposta_headers={'server':'AkamaiGHost'}))
    snaps=[]
    for _ in range(3):  # 3 rodadas: abre, grava status, fecha
        r=NewsRuntime(new/'n.db',new/'s.json',clock=lambda:NOW)
        snaps.append(json.dumps(r.state['rba_media'],sort_keys=True))
        r.report();r.close()
    assert snaps[0]==snaps[1]==snaps[2]
    st=json.loads(snaps[0])
    assert st['cobertura_alternativa']=='ff_calendar_AUD' and st['indisponivel_desde']==NOW-500
    assert st['resposta_headers']=={'server':'AkamaiGHost'} and st['status']=='latched_http_403'
    disco=json.loads((new/'s.json').read_text())['sources']['rba_media']
    assert disco['cobertura_alternativa']=='ff_calendar_AUD' and disco['cobertura_eventos_aud']==1
