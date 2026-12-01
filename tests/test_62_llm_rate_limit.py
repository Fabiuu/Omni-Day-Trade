import asyncio
from unittest.mock import AsyncMock,MagicMock
import pytest,httpx
from engine.agents.llm import HttpLlmClient,QuotaExceeded
class Clock:
    def __init__(self):self.now=0.;self.waits=[]
    def __call__(self):return self.now
    async def sleep(self,n):self.waits.append(n);self.now+=n;await asyncio.sleep(0)

def configure(monkeypatch,**kw):
    response=MagicMock();response.json.return_value={'choices':[{'message':{'content':'ok'}}]}
    http=MagicMock();http.post=AsyncMock(return_value=response)
    cm=MagicMock();cm.__aenter__=AsyncMock(return_value=http);cm.__aexit__=AsyncMock(return_value=False)
    monkeypatch.setattr(httpx,'AsyncClient',MagicMock(return_value=cm))
    clock=Clock();client=HttpLlmClient(provider='openai',api_key='test',_clock=clock,_sleep=clock.sleep,**kw)
    return client,clock,http,response

@pytest.mark.asyncio
async def test_41_requests_wait_rolling_window_and_cache(monkeypatch):
    client,clock,http,_=configure(monkeypatch,daily_call_limit=100)
    for i in range(41):await client.complete('s',str(i),'m')
    assert http.post.call_count==41;assert clock.waits==[60.0]
    for i in range(41):await client.complete('s',str(i),'m')
    assert http.post.call_count==41;assert client._limiter.count==41

@pytest.mark.asyncio
async def test_shared_clients_minimum_limit(monkeypatch):
    a,clock,http,_=configure(monkeypatch,daily_call_limit=100,rpm_limit=2)
    b=HttpLlmClient(provider='openai',api_key='test',daily_call_limit=100,_clock=clock,_sleep=clock.sleep)
    await a.complete('s','1','m');await b.complete('s','2','m');await b.complete('s','3','m')
    assert a._limiter is b._limiter;assert http.post.call_count==3;assert clock.waits==[60.0]

@pytest.mark.asyncio
async def test_concurrent_daily_reservation(monkeypatch):
    client,clock,http,_=configure(monkeypatch,daily_call_limit=2)
    results=await asyncio.gather(*(client.complete('s',str(i),'m') for i in range(10)),return_exceptions=True)
    assert http.post.call_count==2;assert sum(isinstance(x,QuotaExceeded) for x in results)==8

@pytest.mark.asyncio
async def test_error_counts_before_dispatch(monkeypatch):
    client,clock,http,response=configure(monkeypatch,daily_call_limit=1)
    response.raise_for_status.side_effect=RuntimeError('provider')
    with pytest.raises(RuntimeError):await client.complete('s','1','m')
    with pytest.raises(QuotaExceeded):await client.complete('s','2','m')
    assert http.post.call_count==1

@pytest.mark.asyncio
async def test_cancel_wait_does_not_reserve(monkeypatch):
    client,clock,http,_=configure(monkeypatch,daily_call_limit=100,rpm_limit=1)
    waiting=asyncio.Event()
    async def sleep(n):waiting.set();await asyncio.Event().wait()
    client._sleep=sleep
    await client.complete('s','1','m')
    task=asyncio.create_task(client.complete('s','2','m'));await waiting.wait();task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    assert http.post.call_count==1;assert client._limiter.count==1

@pytest.mark.asyncio
async def test_zero_daily_fails_closed(monkeypatch):
    client,clock,http,_=configure(monkeypatch,daily_call_limit=0)
    with pytest.raises(QuotaExceeded):await client.complete('s','1','m')
    assert http.post.call_count==0

@pytest.mark.parametrize('rpm',[0,41,-1])
def test_invalid_rpm(rpm):
    with pytest.raises(ValueError):HttpLlmClient(rpm_limit=rpm)
