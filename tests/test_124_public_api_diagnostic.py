from types import SimpleNamespace
import pytest
from engine.relay.public_api_diagnostic import diagnose_public_handshake, PUBLIC_OPTIONS_WS

@pytest.mark.asyncio
async def test_one_connect_no_send_recv_ping_or_fallback():
    calls=[]
    class Context:
        async def __aenter__(self):
            return SimpleNamespace(response=SimpleNamespace(headers={'Server':'fixture','CF-Ray':'ray','Set-Cookie':'secret'}))
        async def __aexit__(self,*args): calls.append('closed')
    def connector(url,**kwargs): calls.append((url,kwargs));return Context()
    r=await diagnose_public_handshake(connector=connector)
    assert r['connected'] and r['http_status']==101 and r['attempts']==1
    assert calls[0][0]==PUBLIC_OPTIONS_WS and len(calls)==2 and calls[1]=='closed'
    assert calls[0][1]['proxy'] is None and calls[0][1]['ping_interval'] is None
    assert calls[0][1]['open_timeout']==25
    assert 'secret' not in str(r) and 'Set-Cookie' not in str(r)

@pytest.mark.asyncio
async def test_failure520_is_not_retried_or_exception_dumped():
    calls=[]
    class InvalidStatus(Exception):
        response=SimpleNamespace(status_code=520,headers={'Server':'fixture','CF-Ray':'ray','Authorization':'secret'})
    class Context:
        async def __aenter__(self):raise InvalidStatus('token=secret')
        async def __aexit__(self,*args):pass
    def connector(url,**kwargs):calls.append(url);return Context()
    r=await diagnose_public_handshake(connector=connector)
    assert len(calls)==1 and not r['connected'] and r['http_status']==520
    assert r['error_class']=='InvalidStatus' and 'secret' not in str(r)

@pytest.mark.asyncio
async def test_timeout_is_single_failure():
    calls=[]
    def connector(url,**kwargs):calls.append(url);raise TimeoutError('sensitive')
    r=await diagnose_public_handshake(connector=connector)
    assert calls==[PUBLIC_OPTIONS_WS] and r['error_class']=='TimeoutError'
    assert not r['connected'] and r['http_status'] is None and 'sensitive' not in str(r)
