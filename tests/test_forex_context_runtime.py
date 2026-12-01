"""Opt-in component lifecycle, no HTTP, background task or legacy collector."""
from types import SimpleNamespace
import asyncio
import pytest
from engine.data.context_runtime import start_context_collectors
from engine.data.market_domain import MarketDomain
from engine.data.local_source_context import LocalSourceContext
from engine.data.official_calendar_runtime import OfficialCalendarRuntime


class NoHttp:
    async def get(self,*args,**kwargs):
        raise AssertionError('unexpected network')


@pytest.mark.asyncio
@pytest.mark.parametrize('fail',[False,True])
async def test_components_and_cleanup(tmp_path,monkeypatch,fail):
    import engine.data.context_runtime as m
    def forbidden(*args,**kwargs):raise AssertionError('legacy collector started')
    for name in ('NewsSentimentCollector','EconomicCalendarCollector'):
        monkeypatch.setattr(m,name,forbidden)
    old=object();orch=SimpleNamespace(market_domain=MarketDomain.BINARY,forex_news_context=old)
    before=set(asyncio.all_tasks())
    async def use():
        async with start_context_collectors(None,NoHttp(),orch,profile='forex_v1',
                source_db=tmp_path/'news.sqlite',calendar_ttl_s=60,calendar_timeout_s=10) as c:
            assert isinstance(c['news'],LocalSourceContext)
            assert isinstance(c['calendar'],OfficialCalendarRuntime)
            assert c['news'].asset_class=='forex'
            assert orch.forex_news_context is c['news']
            assert orch.official_calendar_runtime is c['calendar']
            assert c['calendar'].get('FOMC') is None
            assert set(asyncio.all_tasks())==before
            if fail:raise RuntimeError('fixture')
    if fail:
        with pytest.raises(RuntimeError):await use()
    else:await use()
    assert vars(orch)==dict(market_domain=MarketDomain.BINARY,forex_news_context=old)


@pytest.mark.asyncio
@pytest.mark.parametrize('changes',[
    dict(profile='bad'),dict(source_db=None),dict(calendar_ttl_s=None),
    dict(calendar_ttl_s=True),dict(calendar_ttl_s=0),dict(calendar_ttl_s=float('inf')),
    dict(calendar_timeout_s=None),dict(calendar_timeout_s=61),dict(calendar_timeout_s='10'),
    dict(enable_market=True),dict(feeds=[('x','url')]),
])
async def test_invalid_config_rejected(tmp_path,changes):
    args=dict(profile='forex_v1',source_db=tmp_path/'news.sqlite',calendar_ttl_s=60,calendar_timeout_s=10)
    args.update(changes);orch=SimpleNamespace(market_domain=MarketDomain.BINARY)
    with pytest.raises((ValueError,TypeError)):
        async with start_context_collectors(None,NoHttp(),orch,**args):pass
    assert vars(orch)==dict(market_domain=MarketDomain.BINARY)


@pytest.mark.asyncio
async def test_legacy_binary_remains_empty():
    orch=SimpleNamespace(market_domain=MarketDomain.BINARY)
    async with start_context_collectors(None,NoHttp(),orch,enable_calendar=True) as c:
        assert c=={}
    assert vars(orch)==dict(market_domain=MarketDomain.BINARY)
