from datetime import datetime,timezone
import json,sqlite3
import pytest
from engine.data.forex_observed_calendar import ObservedCalendarContext,audit_observed_calendar
from engine.jobs.forex_context_demo import run_context_demo
from test_forex_demo_host import fixture
from test_forex_observed_calendar import setup
from test_ff_calendar import row


def wrapper(owner):
    agents,client,original=fixture()
    def base(symbol):
        if symbol!='frxEURUSD':return None
        return original(symbol)
    return agents,client,ObservedCalendarContext(base,calendar=owner)


@pytest.mark.asyncio
async def test_calendar_packet_binds_exact_role_input_and_rechecks_expiry():
    owner,clock,http=setup();_,_,provider=wrapper(owner)
    packet=await provider('frxEURUSD');ctx=packet['contexts']['entry_timer']
    roles=dict(events=owner.runtime.get())
    result=audit_observed_calendar(ctx,role_inputs=roles,symbol='frxEURUSD',now_ms=int(clock.utc*1000),now_mono=clock.mono)
    assert result['status']=='observed_research_calendar_bound'
    assert result['high_impact_window']['abstain'] is True
    assert result['research_only'] is True and result['purchase_allowed'] is False
    clock.advance(3600)
    result=audit_observed_calendar(ctx,role_inputs=roles,symbol='frxEURUSD',now_ms=int(clock.utc*1000),now_mono=clock.mono)
    assert result['status']=='unavailable'


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['digest','events','mono','utc','missing'])
async def test_calendar_audit_refuses_mutated_inputs_and_regression(mode):
    owner,clock,http=setup();_,_,provider=wrapper(owner)
    ctx=(await provider('frxEURUSD'))['contexts']['entry_timer'];roles=dict(events=owner.runtime.get())
    if mode=='digest':ctx['observed_calendar_receipt']['digest']='0'*64
    elif mode=='events':roles['events'][0]['title']='changed'
    elif mode=='mono':clock.mono-=1
    elif mode=='utc':clock.utc-=1
    else:roles=None
    result=audit_observed_calendar(ctx,role_inputs=roles,symbol='frxEURUSD',now_ms=int(clock.utc*1000),now_mono=clock.mono)
    assert result['status']=='unavailable' and not result['purchase_allowed']


@pytest.mark.asyncio
@pytest.mark.parametrize('slow',[False,True])
async def test_host_materializes_calendar_lineage_without_approving(tmp_path,slow):
    owner,clock,http=setup();http.body=json.dumps([row(date='2026-11-19T06:00:00-05:00')])
    agents,client,provider=wrapper(owner)
    original=provider.base
    def timed(symbol):
        p=original(symbol)
        if p is not None:p['timing']=dict(next_entry_ms=int(clock.utc*1000)+900000,candle_asof_ms=int(clock.utc*1000))
        return p
    provider.base=timed
    complete=client.complete
    async def model(*args,**kw):
        result=await complete(*args,**kw)
        if slow:clock.advance(3600)
        return result
    client.complete=model
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=provider,roles_enabled=True,
        calendar_runtime=owner.runtime,broker_status=lambda _:True,
        usd_context_provider=lambda:dict(available=True,label='PROXY',**{'return':.01},as_of_epoch=clock.utc,previous_epoch=clock.utc-60),
        clock=lambda:datetime.fromtimestamp(clock.utc,timezone.utc),monotonic=lambda:clock.mono,
        payout_total_config='1.75',capture_observed_evidence=True)
    with sqlite3.connect(result['db_path']) as con:
        captured=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
        expected='unavailable' if slow else 'observed_research_calendar_bound'
        assert captured['calendar_evidence_audit']['status']==expected
        assert captured['source_ttl_verified'] is captured['account_identity_verified'] is False
        assert con.execute('SELECT approved,payout FROM decisions').fetchone()==(0,0)
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    assert len(http.calls)==1 and result['execution_allowed'] is False


@pytest.mark.asyncio
async def test_unavailable_calendar_provider_does_not_fallback_or_invent_receipt():
    owner,clock,http=setup();http.error=RuntimeError('fixture offline');_,client,provider=wrapper(owner)
    with pytest.raises(ValueError,match='unavailable'):await provider('frxEURUSD')
    assert client.calls==[]
