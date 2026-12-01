import json
import sqlite3
from datetime import datetime,timezone
import pytest
from engine.agents.memory_ledger import MemoryLedger
from engine.jobs.forex_context_demo import run_context_demo
from engine.jobs.forex_demo_host import FOREX_HOST_APP_ID
from engine.storage.db import connect
from test_forex_demo_host import fixture,NOW

SCOPE=dict(broker='deriv',product='options',contract_family='rise_fall',asset_class='forex',symbol='frxEURUSD',environment='demo',duration_s=900,granularity_s=60,provenance_class='demo_analysis')


def seed(root):
    conn=connect(str(root/'forex_demo.sqlite'))
    conn.execute(f'PRAGMA application_id={FOREX_HOST_APP_ID}');conn.commit()
    ledger=MemoryLedger(conn,clock=lambda:NOW-50)
    ids={}
    for name,account,scope in [('eligible','fixture_partition',SCOPE),('other','other_partition',SCOPE),
            ('wrong_scope','fixture_partition',dict(SCOPE,symbol='R_100',asset_class='synthetic_index'))]:
        ids[name]=ledger.capture_decision(operation_id=name,scope=scope,snapshot={'direction':'CALL','marker':name},votes=[],decided_ts=NOW-100)
        ledger.bind_operation_account(operation_id=name,account_ref=account,environment='demo',source='offline_test')
    conn.close();return ids


async def run(root,account):
    agents,client,packet=fixture()
    for agent in agents:
        if hasattr(agent,'memory_enabled'):agent.memory_enabled=True
    result=await run_context_demo(root,agents=agents,packet_provider=packet,memory_account_ref=account,
        clock=lambda:datetime.fromtimestamp(NOW,timezone.utc),monotonic=lambda:100.,code_hash='b'*40,
        payout_total_config='1.75')
    assert result['execution_allowed'] is False
    return client.calls


@pytest.mark.asyncio
@pytest.mark.parametrize('account',[None,'empty_partition','fixture_partition'])
async def test_composed_host_partition_survives_reopen_without_cross_account(tmp_path,account):
    ids=seed(tmp_path)
    first=await run(tmp_path,account)
    second=await run(tmp_path,account)
    assert len(first)==len(second)==18
    for calls in (first,second):
        prompts='\n'.join(c[1] for c in calls)
        assert ids['other'] not in prompts and ids['wrong_scope'] not in prompts
        assert (ids['eligible'] in prompts) is (account=='fixture_partition')
        assert 'fixture_partition' not in prompts
    with sqlite3.connect(tmp_path/'forex_demo.sqlite') as con:
        assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        starts=[json.loads(p) for p, in con.execute("SELECT payload FROM journal WHERE kind='forex_demo_host_start'")]
        assert len(starts)==2 and all(p['orders'] is False for p in starts)
        assert 'fixture_partition' not in json.dumps(starts)


@pytest.mark.asyncio
@pytest.mark.parametrize('account',['',1,True,{},'a'*129,'bad partition','token@value','á'])
async def test_invalid_partition_rejected_without_filesystem(tmp_path,account):
    with pytest.raises(ValueError,match='opaque memory partition'):
        await run_context_demo(tmp_path/'missing',agents=[],packet_provider=lambda _:None,memory_account_ref=account)
    assert list(tmp_path.iterdir())==[]
