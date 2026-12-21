from datetime import datetime,timezone
import json
import sqlite3
import pytest
from engine.jobs.forex_context_demo import run_context_demo
from engine.jobs.forex_demo_host import DisabledOrders,MAJORS_PAIRS as PAIRS
from engine.storage.forex_operation_json import load_operation
from test_ff_calendar import runtime,row
from test_forex_demo_host import fixture
from test_forex_host_operation_json import seed


@pytest.mark.asyncio
@pytest.mark.parametrize('kwargs',[{'roles_enabled':1},{'operation_json_enabled':1},
    {'roles_enabled':True},{'max_age_s':True},{'max_age_s':float('nan')},
    {'max_age_s':float('inf')},{'max_age_s':0}])
async def test_composition_config_rejects_before_filesystem(tmp_path,kwargs):
    with pytest.raises(ValueError):
        await run_context_demo(tmp_path/'missing',agents=[],packet_provider=lambda _:None,**kwargs)
    assert list(tmp_path.iterdir())==[]


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['off','blocked','clear','broker_unknown'])
async def test_real_ff_provider_composed_with_finite_no_buy_host(tmp_path,monkeypatch,mode):
    calendar,clock,http=runtime()
    agents,client,original=fixture()
    calls=[]
    if mode=='clear':
        http.body=json.dumps([row(date='2026-11-19T06:00:00-05:00')])
    def packet(symbol):
        p=original(symbol)
        p['timing']=dict(next_entry_ms=int(clock.utc*1000)+900000,candle_asof_ms=int(clock.utc*1000))
        return p
    def broker(symbol):
        calls.append(symbol)
        return None if mode=='broker_unknown' else True
    def usd():
        return dict(available=True,label='PROXY',return_1=0,**{'return':.01},as_of_epoch=clock.utc,previous_epoch=clock.utc-60)
    async def forbidden(*args,**kwargs):raise AssertionError('order boundary reached')
    monkeypatch.setattr(DisabledOrders,'execute',forbidden)
    result=await run_context_demo(tmp_path,agents=agents,packet_provider=packet,
        roles_enabled=mode!='off',calendar_runtime=calendar,broker_status=broker,
        usd_context_provider=usd,clock=lambda:datetime.fromtimestamp(clock.utc,timezone.utc),
        monotonic=lambda:100.,code_hash='a'*40,payout_total_config='1.75')
    assert result['execution_allowed'] is False
    assert len(http.calls)==(0 if mode=='off' else 1)
    assert calls==([] if mode=='off' else list(PAIRS))
    assert len(client.calls)==(18 if mode in ('off','clear') else 0)
    with sqlite3.connect(result['db_path']) as con:
        holds=[json.loads(p) for p, in con.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
    assert len(holds)==3 and all(p['execution_allowed'] is False for p in holds)
    if mode in ('blocked','broker_unknown'):
        assert all(p['reason']=='tokei_blocked' for p in holds)


@pytest.mark.asyncio
async def test_composition_explicit_exporter_runs_before_ack_and_reopens(tmp_path):
    event=seed(tmp_path,settled=True)
    args=dict(agents=[],packet_provider=lambda _:None,operation_json_enabled=True,code_hash='b'*40)
    first=await run_context_demo(tmp_path,**args)
    record=load_operation(tmp_path/'operations',conta='DEMO',operation_id=event+':team')
    assert record['provenance']=='hypothetical' and record['result']=='win'
    before={p.relative_to(tmp_path):p.read_bytes() for p in (tmp_path/'operations').rglob('*.json')}
    second=await run_context_demo(tmp_path,**args)
    assert second['shadow_completed_count']==0
    assert before=={p.relative_to(tmp_path):p.read_bytes() for p in (tmp_path/'operations').rglob('*.json')}
    assert first['execution_allowed'] is second['execution_allowed'] is False
