from datetime import datetime,timezone
import json
import sqlite3
import pytest
from engine.jobs.forex_context_demo import run_context_demo
from test_ff_calendar import runtime,row
from test_forex_demo_host import fixture


@pytest.mark.asyncio
@pytest.mark.parametrize('warm_cache',[False,True])
async def test_feed_down_blocks_and_logs_before_ia_or_orders(tmp_path,warm_cache):
    calendar,clock,http=runtime()
    http.body=json.dumps([row(date='2026-11-19T06:00:00-05:00')])
    if warm_cache:
        await calendar.refresh()
        assert calendar.get()[0]['source']=='forex_factory'
        clock.advance(3600)
    http.error=RuntimeError('private upstream detail')
    agents,client,original=fixture()
    def packet(symbol):
        p=original(symbol)
        p['timing']=dict(next_entry_ms=int(clock.utc*1000)+900000,candle_asof_ms=int(clock.utc*1000))
        return p
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        roles_enabled=True,calendar_runtime=calendar,broker_status=lambda _:True,
        usd_context_provider=lambda:None,clock=lambda:datetime.fromtimestamp(clock.utc,timezone.utc),
        monotonic=lambda:100.,code_hash='c'*40,payout_total_config='1.75')
    assert len(http.calls)==(2 if warm_cache else 1)
    assert client.calls==[] and result['execution_allowed'] is False
    data=calendar.get()
    assert (data[0]['source']=='stale_cache') if warm_cache else data is None
    with sqlite3.connect(result['db_path']) as conn:
        rows=[(k,json.loads(p)) for k,p in conn.execute('SELECT kind,payload FROM journal')]
    holds=[p for k,p in rows if k=='forex_directional_hold']
    readings=[p for k,p in rows if k=='forex_context_readings']
    assert len(holds)==len(readings)==3
    assert all(p['reason']=='tokei_blocked' and p['execution_allowed'] is False for p in holds)
    assert all(p['readings']['entry_timer']['block_new_entries'] is True
        and p['readings']['entry_timer']['reason_code']=='calendar_unknown' for p in readings)
    assert 'private upstream detail' not in json.dumps(rows)
