from fastapi.testclient import TestClient
import pytest
from engine.api.forex_readonly import create_app
from test_forex_host_operation_json import seed,host


def test_display_api_has_no_control_or_order_routes(tmp_path,monkeypatch):
    monkeypatch.delenv('OMNIDAYT_DB',raising=False);monkeypatch.delenv('OMNIDAYT_FOREX_ROOT',raising=False)
    app=create_app();client=TestClient(app)
    assert {r.path for r in app.routes}=={'/forex/status','/forex/history'}
    for path in ['/start','/stop','/mode','/limits','/buy','/proposal','/authorize','/forex/status','/forex/history']:
        assert client.post(path,json={'mode':'real'}).status_code in (404,405)
    assert client.get('/forex/status').status_code==503
    assert client.get('/forex/history').status_code==503
    assert list(tmp_path.iterdir())==[]


@pytest.mark.asyncio
async def test_display_only_reads_explicit_host(tmp_path):
    seed(tmp_path,settled=True);await host(tmp_path,operation_json_enabled=True)
    client=TestClient(create_app(database_path=tmp_path/'forex_demo.sqlite',host_root=tmp_path))
    response=client.get('/forex/history');assert response.status_code==200
    assert response.json()['restored'] and response.json()['conta']=='DEMO'
    assert client.get('/forex/status').json()['status']=='unavailable'
    assert client.get('/forex/status?symbol=REAL').status_code==422
    assert client.post('/forex/history').status_code==405
