from dataclasses import FrozenInstanceError
from datetime import datetime
import hashlib,json
from types import SimpleNamespace
import pytest
from engine.data.forex_observed_calendar import ObservedCalendar
from test_ff_calendar import Client,Clock,row


def setup(ttl=3600):
    clock=Clock();http=Client()
    owner=ObservedCalendar(http,ttl_s=ttl,timeout_s=1,clock=lambda:clock.mono,utc_clock=lambda:clock.utc)
    return owner,clock,http


@pytest.mark.asyncio
async def test_successful_ingress_hash_and_original_cache_clocks():
    owner,clock,http=setup();first=await owner.refresh();data=json.loads(first.canonical_json)
    assert len(http.calls)==1 and data['received_ms']==int(clock.utc*1000) and data['received_mono']==0
    assert data['raw_response_digest']==hashlib.sha256(http.body.encode()).hexdigest()
    assert first.digest==hashlib.sha256(first.canonical_json.encode()).hexdigest()
    assert data['events']==owner.runtime.get() and data['research_only'] is True
    assert data['source_authenticity_verified'] is first.purchase_allowed is False
    clock.advance(100);second=json.loads((await owner.refresh()).canonical_json)
    assert len(http.calls)==1 and second['received_ms']==data['received_ms']
    assert second['valid_until_ms']==data['valid_until_ms'] and second['checked_ms']>data['checked_ms']
    with pytest.raises(FrozenInstanceError):first.digest='changed'


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['error','parse','empty','oversize'])
async def test_failed_first_ingress_is_unavailable(mode):
    owner,clock,http=setup()
    if mode=='error':http.error=RuntimeError('fixture')
    elif mode=='parse':http.body='invalid'
    elif mode=='empty':http.body='[]'
    else:http.body='x'*1048577
    with pytest.raises(ValueError,match='unavailable'):await owner.refresh()
    assert owner.runtime.get() is None and len(http.calls)==1


@pytest.mark.asyncio
async def test_failed_refresh_retains_diagnostic_cache_but_no_usable_receipt():
    owner,clock,http=setup();before=json.loads((await owner.refresh()).canonical_json)
    clock.advance(3600);http.error=RuntimeError('fixture')
    with pytest.raises(ValueError,match='unavailable'):await owner.refresh()
    assert owner.runtime.get()[0]['source']=='stale_cache'
    assert owner._receipt['received_ms']==before['received_ms'] and len(http.calls)==2


@pytest.mark.asyncio
async def test_successful_refresh_moves_receipt_only_after_new_http_return():
    owner,clock,http=setup();first=json.loads((await owner.refresh()).canonical_json)
    clock.advance(3600);original=http.get
    async def delayed(url):
        response=await original(url);clock.advance(7);return response
    http.get=delayed
    second=json.loads((await owner.refresh()).canonical_json)
    assert second['received_ms']==first['received_ms']+3607000
    assert second['received_mono']==3607 and len(http.calls)==2


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['utc','mono','ttl','events'])
async def test_clock_regression_staleness_or_changed_runtime_input_rejected(mode):
    owner,clock,http=setup();await owner.refresh()
    if mode=='utc':clock.utc-=1
    elif mode=='mono':clock.mono-=1
    elif mode=='ttl':clock.advance(3600)
    else:owner.runtime._data[0]['title']='changed'
    with pytest.raises(ValueError):owner.snapshot()


@pytest.mark.asyncio
async def test_week_rollover_cannot_reuse_previous_week_receipt():
    owner,clock,http=setup(ttl=86400)
    clock.utc=datetime.fromisoformat('2026-11-21T23:59:59-05:00').timestamp()
    await owner.refresh();clock.advance(2)
    with pytest.raises(ValueError):owner.snapshot()
