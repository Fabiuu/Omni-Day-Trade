"""Bounded typed public-data adapters, disabled until host explicitly selects.

No sockets on import, no keys, no orders. Prepared does not mean termsapproved.
"""
from dataclasses import dataclass
import math
from datetime import datetime,timezone

@dataclass(frozen=True)
class Metric:
    source:str
    symbol:str
    metric:str
    value:float
    unit:str
    observed_at:int
    fetched_at:int
    attribution:str
    research_only:bool=True

def number(v,low,high):
    if isinstance(v,bool):raise ValueError('not boolean')
    n=float(v)
    if not math.isfinite(n) or not low<=n<=high:raise ValueError('invalid range')
    return n

def epoch(v,now,*,ms=False,max_age=172800):
    n=number(v,0,1e16)
    if n!=int(n):raise ValueError('integer timestamp required')
    n=int(n)//1000 if ms else int(n)
    if n>now or now-n>max_age:raise ValueError('stale/future observation')
    return n

class PublicMetricAdapter:
    """One finite request, no retries, stops on denial; status contains no body."""
    def __init__(self,url,parser,*,terms_verified=False,ttl_s=21600):
        if not isinstance(url,str) or not url.startswith('https://'):raise ValueError('HTTPS required')
        if type(ttl_s) is not int or not 900<=ttl_s<=86400:raise ValueError('bounded cadence')
        self.url=url;self.parser=parser;self.terms_verified=terms_verified;self.ttl_s=ttl_s
        self.last=None;self.cache=[];self.status='prepared_disabled'
    async def refresh(self,client,*,now):
        import asyncio,json
        if not self.terms_verified:raise ValueError('provider terms review required')
        if self.status.startswith('latched_'):return []
        if self.last is not None:
            if now<self.last:raise ValueError('clock reversed')
            if now-self.last<self.ttl_s:return list(self.cache)
        try:
            async with asyncio.timeout(25):
                async with client.stream('GET',self.url,headers={'User-Agent':'OmniDayT/1.0 personal demo public research'}) as r:
                    if r.status_code!=200:self.status='latched_http_'+str(r.status_code);return []
                    body=bytearray()
                    async for chunk in r.aiter_bytes():
                        if len(body)+len(chunk)>65536:raise ValueError('response cap')
                        body.extend(chunk)
                values=self.parser(json.loads(body),now)
                if not isinstance(values,list) or not 1<=len(values)<=20 or not all(isinstance(x,Metric) for x in values):raise ValueError('bounded typed metrics')
                self.cache=values;self.last=now;self.status='ok';return list(values)
        except asyncio.CancelledError:raise
        except Exception as exc:self.status='latched_'+type(exc).__name__;return []
