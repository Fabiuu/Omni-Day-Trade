"""Restored host projection must not mutate databases or imply live trading."""
import sqlite3
from contextlib import closing
import pytest
from engine.storage.forex_demo_state import read_forex_demo_state
from test_forex_host_operation_json import seed, host
from engine.jobs.forex_shadow_queue import ForexShadowQueue
from engine.storage.db import connect
from test_forex_shadow_queue import ENTRY_MS, OPEN_ASOF_MS


@pytest.mark.asyncio
async def test_read_restored_acknowledged_history_and_pending_without_writes(tmp_path):
    event_id = seed(tmp_path, settled=True)
    await host(tmp_path, operation_json_enabled=True)
    conn=connect(str(tmp_path/'forex_demo.sqlite'))
    ForexShadowQueue(conn).enqueue(signal_id='second',pair='frxGBPUSD',entry_ms=ENTRY_MS,
        team_side='PUT',team_reason=None,payout_total_config='1.85',code_hash='a'*40,open_asof_ms=OPEN_ASOF_MS)
    conn.close()
    before=(tmp_path/'forex_demo.sqlite').read_bytes()
    one=read_forex_demo_state(tmp_path)
    two=read_forex_demo_state(tmp_path)
    assert one==two
    assert one['restored'] and one['read_only'] and not one['live'] and not one['execution_allowed']
    assert one['conta']=='DEMO' and one['source']=='local_shadow_history'
    assert one['settlement_event_count']==one['pending_count']==1
    assert one['operations'][0]['operation_id']==event_id+':team'
    assert one['operations'][0]['result']=='win'
    assert one['pending'][0]['symbol']=='frxGBPUSD'
    assert one['pending'][0]['status']=='pending'
    assert before==(tmp_path/'forex_demo.sqlite').read_bytes()
    # SQLite WAL readers may create SHM/WAL coordination sidecars, not business writes.
    with closing(sqlite3.connect('file:'+str(tmp_path/'forex_demo.sqlite')+'?mode=ro',uri=True)) as conn:
        assert conn.execute('SELECT delivered FROM forex_shadow_outbox').fetchall()==[(1,)]
        assert conn.execute('SELECT count(*) FROM forex_shadow_pending').fetchone()[0]==1
    assert not one['truncated']


@pytest.mark.parametrize('limit',[0,101,True,'50',None])
def test_invalid_limit_before_open(tmp_path,limit):
    with pytest.raises(ValueError,match='invalid_limit'):
        read_forex_demo_state(tmp_path,limit=limit)
    assert not list(tmp_path.iterdir())


def test_missing_and_foreign_database_are_not_created_or_migrated(tmp_path):
    with pytest.raises(ValueError,match='host_database_required'):
        read_forex_demo_state(tmp_path)
    assert not list(tmp_path.iterdir())
    db=tmp_path/'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE untouched(value)');conn.commit()
    before=db.read_bytes()
    with pytest.raises(ValueError,match='foreign_database'):
        read_forex_demo_state(tmp_path)
    assert db.read_bytes()==before


def test_symlink_root_rejected(tmp_path):
    actual=tmp_path/'actual';actual.mkdir();seed(actual,settled=True)
    alias=tmp_path/'alias';alias.symlink_to(actual,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink_forbidden'):
        read_forex_demo_state(alias)


def test_corrupt_payload_fails_closed_without_ack(tmp_path):
    seed(tmp_path,settled=True)
    db=tmp_path/'forex_demo.sqlite'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE forex_shadow_outbox SET payload='{}'");conn.commit()
    before=db.read_bytes()
    with pytest.raises(ValueError,match='demo_shadow_only'):
        read_forex_demo_state(tmp_path)
    assert db.read_bytes()==before
