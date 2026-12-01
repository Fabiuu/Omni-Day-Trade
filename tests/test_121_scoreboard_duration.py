import json
from engine.storage.db import connect
from engine.agents.scoreboard import Scoreboard, EvaluationScope
from engine.models import Regime
from test_19_promocao_sombra import evidence


def test_one_minute_scope_does_not_count_two_minute_contracts(tmp_path):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=1,correct=1) # 120s
    scope=EvaluationScope('deriv','synthetic_index','options','rise_fall','R_100','demo')
    row=conn.execute("SELECT id,payload FROM journal WHERE kind='result'").fetchone()
    payload=json.loads(row['payload']);payload['evaluation_scope']=scope.as_dict()
    conn.execute('UPDATE journal SET payload=? WHERE id=?',(json.dumps(payload),row['id']));conn.commit()
    board=Scoreboard(conn,scope=scope)
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0)
    conn.execute('UPDATE decisions SET duration_s=60');conn.commit()
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0) # order still120
    conn.execute('UPDATE orders SET duration_s=60');conn.commit()
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(1,1,1.0)
    conn.close()


def test_window_also_rejects_duration_mismatch(tmp_path,monkeypatch):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=1,correct=1)
    scope=EvaluationScope('deriv','synthetic_index','options','rise_fall','R_100','demo')
    import engine.agents.scoreboard as module
    monkeypatch.setattr(module.time,'time',lambda:2000000000)
    row=conn.execute("SELECT id,payload FROM journal WHERE kind='result'").fetchone()
    p=json.loads(row['payload']);p.update(epoch_close=1999999999,evaluation_scope=scope.as_dict())
    conn.execute('UPDATE journal SET payload=? WHERE id=?',(json.dumps(p),row['id']));conn.commit()
    board=Scoreboard(conn,scope=scope)
    assert board.accuracy_stats_window('shadow:analyst',Regime.TREND,7)==(0,0,0.0)
    conn.close()
