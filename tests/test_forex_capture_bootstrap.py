import builtins
from datetime import datetime,timezone
import json
import sqlite3
import pytest
from engine.jobs.forex_context_demo import run_context_demo
from engine.jobs.forex_demo_host import DisabledOrders
from test_ff_calendar import runtime,row
from test_forex_demo_host import fixture,NOW


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['clear','blocked','cold_error','stale_cache'])
async def test_bootstrap_explicit_capture_di_real_ff_runtime_and_missing_roles(tmp_path,monkeypatch,mode):
    calendar,clock,http=runtime();agents,client,original=fixture()
    if mode in ('clear','stale_cache'):
        http.body=json.dumps([row(date='2026-11-19T06:00:00-05:00')])
    if mode=='cold_error':http.error=RuntimeError('fixture upstream unavailable')
    if mode=='stale_cache':
        await calendar.refresh();clock.utc+=3601;clock.mono+=3601;http.error=RuntimeError('fixture upstream unavailable')
    def packet(symbol):
        p=original(symbol);p['timing']=dict(next_entry_ms=int(clock.utc*1000)+900000,candle_asof_ms=int(clock.utc*1000));return p
    def usd():
        return dict(available=True,label='PROXY',**{'return':.01},as_of_epoch=clock.utc,previous_epoch=clock.utc-60)
    async def forbid(*a,**kw):raise AssertionError('order attempted')
    monkeypatch.setattr(DisabledOrders,'execute',forbid)
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,roles_enabled=True,
        calendar_runtime=calendar,broker_status=lambda _:True,usd_context_provider=usd,
        clock=lambda:datetime.fromtimestamp(clock.utc,timezone.utc),monotonic=lambda:100.,
        payout_total_config='1.75',capture_observed_evidence=True)
    with sqlite3.connect(result['db_path']) as con:
        captures=[json.loads(p) for p, in con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'")]
        assert con.execute('SELECT count(*) FROM signals').fetchone()[0]==3
        assert con.execute('SELECT sum(approved) FROM decisions').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    if mode=='clear':
        assert len(client.calls)==18 and len(captures)==3
        for item in captures:
            assert set(item['missing_directional_roles'])=={'analyst_technical','analyst_volatility','timemachine','entry_timer','analyst_context_score'}  # frente 1
            assert item['context_readings_status']=='observed'
            assert set(item['role_readings'])=={'entry_timer','analyst_context_score'}
            assert all(value['direction'] is None for value in item['role_readings'].values())
            assert item['source_ttl_verified'] is False and item['purchase_allowed'] is False
    else:
        assert client.calls==[] and captures==[]
    assert result['execution_allowed'] is False


@pytest.mark.asyncio
async def test_bootstrap_capture_off_does_not_import_materializer(tmp_path,monkeypatch):
    original=builtins.__import__
    def guarded(name,*a,**kw):
        if name=='engine.application.forex_collection_materializer':raise AssertionError('off capture import')
        return original(name,*a,**kw)
    monkeypatch.setattr(builtins,'__import__',guarded)
    agents,client,packet=fixture()
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,payout_total_config='1.75')
    with sqlite3.connect(result['db_path']) as con:
        assert con.execute('SELECT count(*) FROM signals').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM decisions').fetchone()[0]==0
    assert len(client.calls)==18


@pytest.mark.asyncio
async def test_bootstrap_capture_requires_strict_boolean_before_filesystem(tmp_path):
    with pytest.raises(ValueError,match='strict_capture_boolean'):
        await run_context_demo(tmp_path/'missing',agents=[],packet_provider=lambda _:None,capture_observed_evidence=1)
    assert list(tmp_path.iterdir())==[]
