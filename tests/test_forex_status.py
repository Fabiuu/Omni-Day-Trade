import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from engine.storage.forex_status import read_forex_status
from engine.storage.db import connect, log_journal
from engine.api import main
from test_forex_run_cycle_gate import enabled

NOW=1795089600
SCOPE=dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol='frxEURUSD',duration_s=900)


def seed(path, *, environment='demo', age=0):
    conn=connect(str(path))
    scope=dict(SCOPE,environment=environment)
    log_journal(conn,'forex_directional_decision',dict(decision_id='fixture-status',scope=scope,execution_allowed=False,
        votes=[dict(agent='favor',status='available',action='CALL',confidence=.7),
               dict(agent='entry_timer',status='available',action='PUT',confidence=.8),
               dict(agent='analyst_context_score',status='available',action='PUT',confidence=.8)]))
    log_journal(conn,'forex_context_readings',dict(decision_id='fixture-status',scope=scope,execution_allowed=False,
        readings={'entry_timer':dict(enabled=True,block_new_entries=True,reason_code='high_impact_news')}))
    log_journal(conn,'forex_directional_hold',dict(decision_id='fixture-status',execution_allowed=False,
        atlas_adjustment=-.05,consolidated_confidence=.65,confidence_calibrated=False))
    conn.execute('UPDATE journal SET ts=?',((NOW-age)*1000,));conn.commit();conn.close()


@pytest.mark.parametrize('age',[0,31])
def test_status_projects_existing_rows_and_keeps_guard_modifier_separate(tmp_path,age):
    db=tmp_path/'status.db';seed(db,age=age);before=db.read_bytes()
    result=read_forex_status(db,symbol='frxEURUSD',now_epoch=NOW)
    assert result['conta']=='DEMO' and not result['live'] and not result['execution_allowed']
    assert not result['real_activation_available'] and len(result['agents'])==11
    assert result['status']==('observed' if age==0 else 'stale')
    byid={r['id']:r for r in result['agents']}
    assert byid['multiround_debate']['name']=='Hibana' and byid['risk_debate']['name']=='Mamoru'
    assert byid['entry_timer']['role']=='gate' and byid['entry_timer']['direction'] is None
    assert byid['analyst_context_score']['role']=='confidence_modifier' and byid['analyst_context_score']['direction'] is None
    if age==0:
        assert byid['favor']['direction']=='CALL'
        assert result['tokei']['block_new_entries'] is True
        assert result['atlas']['adjustment']==-.05
    else:
        assert all(a['direction'] is None for a in result['agents'])
        assert result['tokei']['status']=='unavailable' and result['tokei']['block_new_entries'] is True
    assert db.read_bytes()==before
    assert 'rationale' not in json.dumps(result)


def test_missing_database_stays_missing_and_real_rows_not_demoted_to_demo(tmp_path):
    db=tmp_path/'missing.db'
    result=read_forex_status(db,symbol='frxEURUSD',now_epoch=NOW)
    assert result['conta'] is None and not db.exists()
    seed(db,environment='real')
    assert read_forex_status(db,symbol='frxEURUSD',now_epoch=NOW)['conta'] is None


@pytest.mark.asyncio
async def test_real_runner_blocked_gate_is_attributed_without_directional_calls(tmp_path):
    orch,client,fake=enabled()
    db=tmp_path/'runner.db';conn=connect(str(db));orch.conn=conn
    orch.clock=lambda:datetime.fromtimestamp(NOW,timezone.utc)
    orch.forex_context_roles_enabled=True
    orch.forex_context_role_provider=lambda symbol:dict(events=[],broker_market_open=False,usd_context=None,max_age_s=120)
    await orch.run_cycle()
    assert client.calls==[] and fake.buy.call_count==0
    result=read_forex_status(db,symbol='frxEURUSD',now_epoch=NOW)
    # Journal records use actual wall time; compare at their own recorded instant.
    stamp=conn.execute("SELECT ts FROM journal WHERE kind='forex_context_readings'").fetchone()[0]
    result=read_forex_status(db,symbol='frxEURUSD',now_epoch=stamp/1000)
    assert result['tokei']['reason_code']=='market_closed'
    assert result['tokei']['block_new_entries'] is True
    assert all(a['direction'] is None for a in result['agents'])
    assert read_forex_status(db,symbol='frxGBPUSD',now_epoch=stamp/1000)['status']=='unavailable'
    conn.close()


def test_api_missing_invalid_and_no_secret_error(tmp_path,monkeypatch):
    db=tmp_path/'api.db';monkeypatch.setattr(main,'DB_PATH',str(db))
    client=TestClient(main.app)
    assert client.get('/forex/status').json()['status']=='unavailable' and not db.exists()
    assert client.get('/forex/status?symbol=REAL').status_code==422
    db.write_text('private fixture junk')
    response=client.get('/forex/status')
    assert response.status_code==503 and 'private' not in response.text
