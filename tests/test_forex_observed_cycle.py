import json,sqlite3
from datetime import datetime,timezone
import pytest
from engine.application.forex_observed_cycle import ObservedCycleJournal
from engine.jobs.forex_context_demo import run_context_demo
from test_forex_demo_host import fixture,NOW


async def collected(tmp_path):
    agents,client,original=fixture()
    def provider(symbol):
        if symbol!='frxEURUSD':return None
        p=original(symbol);p['timing']=dict(next_entry_ms=(NOW+1800)*1000,candle_asof_ms=NOW*1000);return p
    report=await run_context_demo(tmp_path,agents=agents,packet_provider=provider,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,
        payout_total_config='1.75',capture_observed_evidence=True)
    conn=sqlite3.connect(report['db_path'])
    receipt=json.loads(conn.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection'").fetchone()[0])
    journal=ObservedCycleJournal(conn,session_id='local-monotonic-epoch-A')
    key=journal.begin(symbol='frxEURUSD',entry_ms=(NOW+1800)*1000,config_version=receipt['scope']['config_version'],now_ms=NOW*1000-1000,now_mono=99)
    args=dict(cycle_id=key,decision_id=int(receipt['scope']['decision_id']),signal_id=int(receipt['scope']['signal_id']),
        collection_digest=receipt['receipt_digest'],now_ms=NOW*1000,now_mono=100.)
    return conn,journal,key,args,receipt


@pytest.mark.asyncio
async def test_elapsed_boundary_uses_first_actual_collection_and_never_grants_readiness(tmp_path):
    conn,journal,key,args,receipt=await collected(tmp_path)
    result=journal.evaluate(cycle_id=key,now_ms=NOW*1000,now_mono=100)
    assert result['status']=='unverifiable' and result['reason']=='no_observed_collection'
    journal.append_collection(**args);journal.append_collection(**args)
    assert conn.execute('SELECT count(*) FROM forex_observed_cycle_receipts').fetchone()[0]==1
    early=journal.evaluate(cycle_id=key,now_ms=(NOW+900)*1000-1,now_mono=999.999)
    assert early['status']=='warming' and early['elapsed_observed_900s'] is False
    exact=journal.evaluate(cycle_id=key,now_ms=(NOW+900)*1000,now_mono=1000)
    assert exact['status']=='elapsed_observed' and exact['elapsed_observed_900s'] is True
    assert exact['continuous_analysis_verified'] is exact['source_coverage_verified'] is False
    assert exact['execution_allowed'] is exact['purchase_allowed'] is False
    assert conn.execute('SELECT approved FROM decisions').fetchone()[0]==0
    assert conn.execute('SELECT count(*) FROM orders').fetchone()[0]==0
    conn.close()


@pytest.mark.asyncio
async def test_restart_new_epoch_cannot_infer_elapsed_from_utc(tmp_path):
    conn,journal,key,args,receipt=await collected(tmp_path);journal.append_collection(**args)
    path=conn.execute('PRAGMA database_list').fetchone()[2];conn.close();conn=sqlite3.connect(path)
    restarted=ObservedCycleJournal(conn,session_id='new-monotonic-epoch-B')
    result=restarted.evaluate(cycle_id=key,now_ms=(NOW+9999)*1000,now_mono=1)
    assert result['status']=='unverifiable' and not result['elapsed_observed_900s']
    with pytest.raises(ValueError,match='session_unverifiable'):
        restarted.begin(symbol='frxEURUSD',entry_ms=(NOW+1800)*1000,config_version=receipt['scope']['config_version'],now_ms=NOW*1000,now_mono=1)
    assert conn.execute('SELECT session_id FROM forex_observed_cycles').fetchone()[0]=='local-monotonic-epoch-A'
    conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['digest','decision','signal','time','approved'])
async def test_collection_reference_must_match_persisted_no_buy_receipt(tmp_path,mode):
    conn,journal,key,args,receipt=await collected(tmp_path)
    if mode=='digest':args['collection_digest']='0'*64
    elif mode=='decision':args['decision_id']+=1
    elif mode=='signal':args['signal_id']+=1
    elif mode=='time':args['now_ms']+=1
    else:conn.execute('UPDATE decisions SET approved=1');conn.commit()
    with pytest.raises(ValueError):journal.append_collection(**args)
    assert conn.execute('SELECT count(*) FROM forex_observed_cycle_receipts').fetchone()[0]==0
    conn.close()


@pytest.mark.asyncio
async def test_utc_jump_cannot_replace_monotonic_elapsed_and_regression_rejected(tmp_path):
    conn,journal,key,args,receipt=await collected(tmp_path);journal.append_collection(**args)
    result=journal.evaluate(cycle_id=key,now_ms=(NOW+900)*1000,now_mono=101)
    assert result['status']=='warming' and not result['elapsed_observed_900s']
    with pytest.raises(ValueError,match='clock_regressed'):journal.evaluate(cycle_id=key,now_ms=NOW*1000,now_mono=1000)
    conn.close()


@pytest.mark.asyncio
async def test_pair_entry_config_distinct_and_session_required(tmp_path):
    conn,journal,key,args,receipt=await collected(tmp_path)
    keys={key}
    for kwargs in [dict(symbol='frxGBPUSD'),dict(entry_ms=(NOW+1900)*1000),dict(config_version='other-config')]:
        values=dict(symbol='frxEURUSD',entry_ms=(NOW+1800)*1000,config_version=receipt['scope']['config_version'],now_ms=NOW*1000,now_mono=100)
        values.update(kwargs);keys.add(journal.begin(**values))
    assert len(keys)==4
    with pytest.raises(ValueError):ObservedCycleJournal(conn,session_id='')
    conn.close()
