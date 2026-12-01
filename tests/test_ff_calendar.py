import asyncio
import json
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from engine.data.ff_calendar import FFCalendarRuntime, FF_CALENDAR_URL, high_impact_window, parse_ff_calendar


def epoch(s):
    return datetime.fromisoformat(s).timestamp()


NOW = epoch('2026-11-19T12:00:00+00:00')


def row(**updates):
    return dict(title='CPI', country='USD', date='2026-11-19T07:00:00.125-05:00',
                impact='High', forecast='2', previous='1', **{}) | updates


def parsed(**updates):
    return parse_ff_calendar(json.dumps([row(**updates)]), NOW)


class Clock:
    def __init__(self):
        self.mono, self.utc = 0., NOW
    def advance(self, seconds):
        self.mono += seconds
        self.utc += seconds


class Client:
    def __init__(self):
        self.calls, self.body, self.error = [], json.dumps([row()]), None
        self.release = None
    async def get(self, url):
        self.calls.append(url)
        if self.release is not None:
            await self.release.wait()
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.body, raise_for_status=lambda: None)


def runtime(ttl=3600, timeout=1):
    c, h = Clock(), Client()
    r = FFCalendarRuntime(h, ttl_s=ttl, timeout_s=timeout,
                          clock=lambda: c.mono, utc_clock=lambda: c.utc)
    return r, c, h


def test_offset_and_fraction():
    data = parsed()
    assert data[0]['epoch'] == epoch('2026-11-19T12:00:00.125+00:00')
    assert data[0]['source'] == 'forex_factory'
    assert data[0]['sourceURL'] == FF_CALENDAR_URL


@pytest.mark.parametrize('asof,date,expected', [
    ('2026-11-01T12:00:00+00:00','2026-11-01T01:30:00-04:00','2026-11-01T05:30:00+00:00'),
    ('2026-11-01T12:00:00+00:00','2026-11-01T01:30:00-05:00','2026-11-01T06:30:00+00:00'),
    ('2026-03-08T12:00:00+00:00','2026-03-08T01:30:00-05:00','2026-03-08T06:30:00+00:00'),
    ('2026-03-08T12:00:00+00:00','2026-03-08T03:30:00-04:00','2026-03-08T07:30:00+00:00'),
])
def test_sunday_and_dst(asof, date, expected):
    result = parse_ff_calendar(json.dumps([row(date=date)]), epoch(asof))
    assert result[0]['epoch'] == epoch(expected)


@pytest.mark.parametrize('payload', [None, 0, True, [], {}, b'\xff', '<html>429</html>', '[]', '{}', '[null]', 'x'*1048577])
def test_malformed_payload_unavailable(payload):
    assert parse_ff_calendar(payload, NOW) is None


@pytest.mark.parametrize('key', ['title','country','date','impact','forecast','previous'])
def test_required_keys(key):
    data = row()
    del data[key]
    assert parse_ff_calendar(json.dumps([data]), NOW) is None


@pytest.mark.parametrize('updates', [dict(title=' '),dict(country='ZZZ'),dict(impact='???'),
    dict(forecast=None),dict(previous=1),dict(date='2026-11-19T12:00:00'),dict(date='2026-10-01T00:00:00Z')])
def test_invalid_rows(updates):
    assert parsed(**updates) is None


@pytest.mark.parametrize('now', [True, float('nan'), float('inf'), 10**1000])
def test_invalid_epoch(now):
    assert parse_ff_calendar(json.dumps([row()]), now) is None


def test_all_or_nothing_and_event_limit():
    assert parse_ff_calendar(json.dumps([row(), row(country='bad')]), NOW) is None
    assert parse_ff_calendar(json.dumps([row()]*2001), NOW) is None


@pytest.mark.parametrize('ttl,timeout', [(3599,1),(True,1),(float('inf'),1),(3600,0),(3600,61),(3600,True)])
def test_configuration(ttl,timeout):
    with pytest.raises((TypeError,ValueError)):
        runtime(ttl,timeout)


@pytest.mark.asyncio
async def test_throttle_exact_hour_and_copy():
    r,c,h = runtime()
    data = await r.refresh()
    data[0]['title'] = 'mutated'
    assert r.get()[0]['title'] == 'CPI'
    c.advance(3599.999)
    await r.refresh()
    assert h.calls == [FF_CALENDAR_URL]
    c.advance(.001)
    await r.refresh()
    assert len(h.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['html','invalid','429'])
async def test_failure_fallback_and_retry_throttle(failure):
    r,c,h = runtime(ttl=7200)
    await r.refresh()
    c.advance(3600)
    if failure == '429':
        h.error = RuntimeError('HTTP429')
    else:
        h.body = '<html>Unavailable</html>' if failure == 'html' else '[]'
    result = await r.refresh()
    assert result[0]['source'] == 'stale_cache'
    result[0]['title'] = 'changed'
    assert r.get()[0]['title'] == 'CPI'
    c.advance(3599.999)
    assert (await r.refresh())[0]['source'] == 'stale_cache'
    assert len(h.calls) == 2
    c.advance(.001)
    await r.refresh()
    assert len(h.calls) == 3


@pytest.mark.asyncio
async def test_no_good_cache_no_fallback():
    r,c,h = runtime()
    h.body = '[]'
    assert await r.refresh() is None
    assert r.get() is None
    await r.refresh()
    assert len(h.calls) == 1


@pytest.mark.asyncio
async def test_24h_boundary_no_timestamp_renewal():
    r,c,h = runtime(ttl=172800)
    await r.refresh()
    c.advance(3600)
    h.body = 'bad'
    await r.refresh()
    c.advance(82799.999)
    assert r.get()[0]['source'] == 'stale_cache'
    c.advance(.001)
    assert r.get() is None


@pytest.mark.asyncio
async def test_week_rollover_and_ttl_expiry():
    r,c,h = runtime()
    await r.refresh()
    c.advance(3600)
    assert r.get()[0]['source'] == 'stale_cache'
    c.utc = epoch('2026-11-22T05:00:00Z')
    assert r.get() is None


@pytest.mark.asyncio
async def test_busy_timeout_one_attempt():
    r,c,h = runtime(timeout=.01)
    h.release = asyncio.Event()
    first = asyncio.create_task(r.refresh())
    await asyncio.sleep(0)
    assert await r.refresh() is None
    assert await first is None
    assert len(h.calls) == 1
    assert await r.refresh() is None
    assert len(h.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('invalid', [True, float('nan'), float('inf'), -1, 10**1000])
async def test_bad_clock_no_http(invalid):
    r,c,h = runtime()
    c.mono = invalid
    assert await r.refresh() is None
    assert r.get() is None
    assert h.calls == []


@pytest.mark.asyncio
async def test_backwards_clock():
    r,c,h = runtime()
    await r.refresh()
    c.advance(100)
    r.get()
    c.mono -= 1
    assert await r.refresh() is None
    assert r.get() is None
    assert len(h.calls) == 1


@pytest.mark.parametrize('delta,expected', [(-.5,True),(.5,True),(-.5001,False),(.5001,False)])
def test_fractional_inclusive_window(delta,expected):
    data = parsed()
    now = data[0]['epoch']+delta
    old = deepcopy(data)
    result = high_impact_window(data,'frxEURUSD',now,before_min=1/120,after_min=1/120)
    assert result['abstain'] is expected
    if result['matching_events']:
        result['matching_events'][0]['title'] = 'modified'
    assert data == old


@pytest.mark.parametrize('currency,impact,expected', [('EUR','High',True),('All','High',True),('JPY','High',False),('USD','Low',False)])
def test_relevant_currencies(currency,impact,expected):
    data = parsed(country=currency,impact=impact)
    assert high_impact_window(data,'frxEURUSD',NOW+.125,before_min=0,after_min=0)['abstain'] is expected


@pytest.mark.parametrize('events', [None, [], [None], [{'impact':'Low'}], [{'impact':'High','currency':'JPY'}]])
def test_invalid_window_feed(events):
    assert high_impact_window(events,'frxEURUSD',NOW,before_min=1,after_min=1) is None


@pytest.mark.parametrize('symbol', ['frxeurusd','frxEURZZZ','frxUSDUSD','EURUSD',None])
def test_invalid_symbol(symbol):
    assert high_impact_window(parsed(),symbol,NOW,before_min=1,after_min=1) is None
