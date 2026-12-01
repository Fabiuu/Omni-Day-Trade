"""Host-injected source refresh. No new cache, scheduler, or order authority."""
from copy import deepcopy
import inspect
from engine.data.local_source_context import LocalSourceContext
from engine.data.official_calendar_runtime import OfficialCalendarRuntime

class ForexPreparedContext:
    def __init__(self,base_provider,*,news_context,calendar_runtime,utc_clock,news_refetch):
        if not all(callable(x) for x in (base_provider,utc_clock,news_refetch)):raise ValueError('callable providers required')
        if not isinstance(news_context,LocalSourceContext) or news_context.asset_class!='forex':raise ValueError('forex news required')
        if not isinstance(calendar_runtime,OfficialCalendarRuntime):raise ValueError('official calendar required')
        self.base=base_provider;self.news=news_context;self.calendar=calendar_runtime
        self.clock=utc_clock;self.refetch=news_refetch
    def now(self):
        value=self.clock()
        if type(value) is not int or value<0:raise ValueError('integer UTC required')
        return value
    async def __call__(self):
        original=self.base();original=await original if inspect.isawaitable(original) else original
        if type(original) is not dict:raise ValueError('packet required')
        symbol=original.get('trusted_scope',{}).get('symbol');scope=original['trusted_scope']
        if (symbol not in ('frxEURUSD','frxGBPUSD','frxUSDJPY') or scope.get('environment')!='demo'
                or scope.get('duration_s')!=900 or getattr(getattr(original.get('candidate'),'signal',None),'symbol',None)!=symbol):
            raise ValueError('demo forex packet required')
        packet=dict(original);contexts=deepcopy(original['contexts'])
        if type(contexts) is not dict:raise ValueError('contexts required')
        expected=('federal_reserve','ecb') if symbol=='frxEURUSD' else ('federal_reserve',)
        news=self.news.forex_context(symbol,self.now())
        failed=set()
        for source in expected:
            if source in {r['source'] for r in news['news_items']}:continue
            try:await self.refetch(source)
            except Exception:failed.add(source)
            news=self.news.forex_context(symbol,self.now())
        if failed:
            news['news_items']=[r for r in news['news_items'] if r['source'] not in failed]
            news['agent_evidence']['accepted']=[r for r in news['agent_evidence']['accepted'] if r['source'] not in failed]
        calendar={}
        for source in (('ECB','FOMC','BEA') if symbol=='frxEURUSD' else ('FOMC','BEA')):
            data=self.calendar.get(source)
            if data is None:
                try:
                    await self.calendar.refresh(source)
                    data=self.calendar.get(source)
                except Exception:data=None
            if data:calendar[source]=data
        # Recheck after awaited refreshes, so one slow source cannot extend another TTL.
        news=self.news.forex_context(symbol,self.now())
        news['news_items']=[r for r in news['news_items'] if r['source'] not in failed]
        news['agent_evidence']['accepted']=[r for r in news['agent_evidence']['accepted'] if r['source'] not in failed]
        calendar={source:data for source in calendar if (data:=self.calendar.get(source))}
        # Calendar alone cannot stand in for news. Never retain caller's stale packet.
        ctx=contexts.setdefault('analyst_news',{});ctx.pop('forex_news_packet',None)
        ctx.pop('official_calendar_context',None)
        if news['news_items']:
            news['status']='available';ctx['forex_news_packet']=news
        if calendar:ctx['official_calendar_context']=calendar
        packet['contexts']=contexts
        return packet
