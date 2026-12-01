import os

from fastapi.testclient import TestClient

from engine.api import main
from engine.storage.db import connect


def test_dashboard_endpoints(tmp_path, monkeypatch):
    path = str(tmp_path / "panel.db")
    monkeypatch.setattr(main, "DB_PATH", path)
    with connect(path) as db:
        db.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES('R_100',1700000000,'trend','{}')")
        sid = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?, 'CALL',.9,60,1,1,'[\"aprovado\"]')", (sid,))
        db.execute("INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?, 'analista',1,.8,'tendência')", (sid,))
        db.execute("INSERT INTO agent_scores(agent_name,regime,wins,losses) VALUES('analista','trend',3,1)")
    client = TestClient(main.app)
    assert client.get('/status').status_code == 200
    assert client.get('/live').json()['for'][0]['agent'] == 'analista'
    assert client.get('/scoreboard?view=legacy').json()['agents'][0]['weight'] == .75
    assert client.get('/curve').json()['points']
    assert client.post('/mode', json={'mode': 'suggest'}).json()['mode'] == 'suggest'
    assert client.post('/limits', json={'max_trades_per_day': 12}).json()['discipline_reminder'] is None
    assert client.post('/stop').json()['stopped'] is True
