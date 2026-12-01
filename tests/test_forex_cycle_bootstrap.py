import builtins,json,sqlite3
from datetime import datetime,timezone
import pytest
from engine.jobs.forex_context_demo import run_context_demo
from test_forex_demo_host import fixture,NOW


def inputs():
    agents,client,original=fixture();clock=[NOW,100.];entry=(NOW+1800)*1000
    def packet(symbol):
        if symbol!='frxEURUSD':return None
        p=original(symbol);p['timing']=dict(next_entry_ms=entry,candle_asof_ms=int(clock[0]*1000));return p
    return agents,client,clock,packet


async def run(root,agents,clock,packet,**kw):
    return await run_context_demo(root,agents=agents,packet_provider=packet,
        clock=lambda:datetime.fromtimestamp(clock[0],timezone.utc),monotonic=lambda:clock[1],
        payout_total_config='1.75',capture_observed_evidence=True,**kw)


@pytest.mark.asyncio
async def test_default_off_does_not_import_cycle_module_or_create_cycle_tables(tmp_path,monkeypatch):
    original=builtins.__import__
    def guarded(name,*args,**kw):
        if name=='engine.application.forex_observed_cycle':raise AssertionError('cycle OFF import')
        return original(name,*args,**kw)
    monkeypatch.setattr(builtins,'__import__',guarded)
    agents,client,clock,packet=inputs();report=await run(tmp_path,agents,clock,packet)
    with sqlite3.connect(report['db_path']) as con:
        assert con.execute("SELECT count(*) FROM sqlite_master WHERE name='forex_observed_cycles'").fetchone()[0]==0
        assert con.execute("SELECT count(*) FROM journal WHERE kind='forex_observed_cycle'").fetchone()[0]==0
    assert len(client.calls)==6


@pytest.mark.asyncio
async def test_opt_in_links_real_capture_and_new_bootstrap_session_is_unverifiable(tmp_path):
    agents,client,clock,packet=inputs()
    first=await run(tmp_path,agents,clock,packet,observe_cycle_journal=True)
    with sqlite3.connect(first['db_path']) as con:
        record=json.loads(con.execute("SELECT payload FROM journal WHERE kind='forex_observed_cycle'").fetchone()[0])
        session=con.execute('SELECT session_id FROM forex_observed_cycles').fetchone()[0]
        linked=con.execute('SELECT decision_id,signal_id,collection_digest FROM forex_observed_cycle_receipts').fetchone()
        assert record['status']=='warming' and record['elapsed_observed_900s'] is False
        assert linked[:2]==(record['decision_id'],record['signal_id'])
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    clock[:]=[NOW+900,1.]
    agents,client,_,_=inputs()
    second=await run(tmp_path,agents,clock,packet,observe_cycle_journal=True)
    with sqlite3.connect(second['db_path']) as con:
        records=[json.loads(r[0]) for r in con.execute("SELECT payload FROM journal WHERE kind='forex_observed_cycle' ORDER BY rowid")]
        assert len(records)==2 and records[-1]['status']=='unverifiable'
        assert records[-1]['reason']=='cycle_session_unverifiable'
        assert records[-1]['elapsed_observed_900s'] is records[-1]['purchase_allowed'] is False
        assert con.execute('SELECT session_id FROM forex_observed_cycles').fetchone()[0]==session
        assert con.execute('SELECT count(*) FROM forex_observed_cycle_receipts').fetchone()[0]==1
        assert con.execute('SELECT sum(approved) FROM decisions').fetchone()[0]==0
        assert con.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    assert first['execution_allowed'] is second['execution_allowed'] is False


@pytest.mark.asyncio
async def test_same_process_collects_again_but_does_not_infer_coverage(tmp_path):
    agents,client,clock,packet=inputs();original=client.complete
    count=[0]
    async def model(*args,**kw):
        out=await original(*args,**kw);count[0]+=1
        if count[0]==6:clock[:]=[NOW+180,280.]
        return out
    client.complete=model
    report=await run(tmp_path,agents,clock,packet,observe_cycle_journal=True,max_cycles=2)
    with sqlite3.connect(report['db_path']) as con:
        records=[json.loads(r[0]) for r in con.execute("SELECT payload FROM journal WHERE kind='forex_observed_cycle'")]
        assert len(records)==2 and len({r['cycle_id'] for r in records})==1
        assert all(r['continuous_analysis_verified'] is r['source_coverage_verified'] is r['purchase_allowed'] is False for r in records)
        assert con.execute('SELECT count(*) FROM forex_observed_cycle_receipts').fetchone()[0]==2
        assert con.execute('SELECT sum(approved) FROM decisions').fetchone()[0]==0


@pytest.mark.asyncio
@pytest.mark.parametrize('value',[1,None,'yes'])
async def test_cycle_flag_strict_and_requires_capture_before_filesystem(tmp_path,value):
    with pytest.raises(ValueError):
        await run_context_demo(tmp_path,agents=[],packet_provider=lambda _:None,observe_cycle_journal=value)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_cycle_cannot_be_enabled_without_explicit_capture(tmp_path):
    with pytest.raises(ValueError,match='requires_explicit_capture'):
        await run_context_demo(tmp_path,agents=[],packet_provider=lambda _:None,observe_cycle_journal=True)
    assert not list(tmp_path.iterdir())
