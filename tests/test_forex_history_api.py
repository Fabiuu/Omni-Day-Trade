import pytest
from fastapi.testclient import TestClient
from engine.api import main
from test_forex_host_operation_json import seed, host


def test_history_unconfigured_does_not_guess_or_create_database(tmp_path,monkeypatch):
    monkeypatch.delenv('OMNIDAYT_FOREX_ROOT',raising=False)
    monkeypatch.setattr(main,'DB_PATH',str(tmp_path/'not-host.db'))
    response=TestClient(main.app).get('/forex/history')
    assert response.status_code==503
    assert list(tmp_path.iterdir())==[]


@pytest.mark.asyncio
async def test_history_explicit_host_survives_new_api_clients(tmp_path,monkeypatch):
    event_id=seed(tmp_path,settled=True)
    await host(tmp_path,operation_json_enabled=True)
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT',str(tmp_path))
    one=TestClient(main.app).get('/forex/history')
    two=TestClient(main.app).get('/forex/history')
    assert one.status_code==two.status_code==200
    assert one.json()==two.json()
    value=one.json()
    assert value['restored'] and not value['live'] and value['read_only'] and not value['execution_allowed']
    assert value['conta']=='DEMO' and value['operations'][0]['operation_id']==event_id+':team'
    assert value['operations'][0]['provenance']=='hypothetical'


def test_history_invalid_root_does_not_reveal_path(tmp_path,monkeypatch):
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT',str(tmp_path/'private-nonexistent'))
    response=TestClient(main.app).get('/forex/history')
    assert response.status_code==503 and 'private' not in response.text
    assert list(tmp_path.iterdir())==[]
