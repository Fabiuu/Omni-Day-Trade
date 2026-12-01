import json
from engine.agents.scoreboard import Scoreboard, MIN_WEIGHT
from engine.agents.scoreboard import EvaluationScope

def focused_board(conn):
    return Scoreboard(conn,scope=SCOPE)
from engine.models import Regime
from engine.storage.db import connect, log_journal
from test_19_promocao_sombra import evidence

SCOPE = EvaluationScope(broker='deriv', asset_class='synthetic_index',
                        product='options', contract_family='rise_fall',
                        symbol='R_100', environment='demo')

def label_results(conn, scope):
    conn.execute('UPDATE decisions SET duration_s=60')
    conn.execute('UPDATE orders SET duration_s=60')
    for row in conn.execute("SELECT id,payload FROM journal WHERE kind='result'").fetchall():
        data = json.loads(row['payload'])
        data['evaluation_scope'] = scope
        conn.execute('UPDATE journal SET payload=? WHERE id=?',(json.dumps(data),row['id']))
    conn.commit()

def test_legacy_evidence_cannot_promote_focused_product(tmp_path):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=30,correct=30)
    board=focused_board(conn)
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0)
    assert board.weight('shadow:analyst',Regime.TREND)==MIN_WEIGHT
    assert not board.is_active('shadow:analyst',Regime.TREND)
    conn.close()

def test_other_symbol_or_paper_never_counts(tmp_path):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=30,correct=30)
    board=focused_board(conn)
    for key,value in [('symbol','R_75'),('environment','paper'),('product','cfd'),('asset_class','forex')]:
        metadata=SCOPE.as_dict();metadata[key]=value;label_results(conn,metadata)
        assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0)
    # Even a matching result label cannot relabel a different signal symbol.
    label_results(conn,SCOPE.as_dict())
    conn.execute("UPDATE signals SET symbol='R_75'");conn.commit()
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0)
    conn.close()

def test_matching_scope_and_promotion_namespace(tmp_path):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=30,correct=30)
    log_journal(conn,'promotion',{'agent_name':'shadow:analyst','regime':'trend'})
    board=focused_board(conn)
    assert not board.promotion_status('shadow:analyst',Regime.TREND)['active']
    label_results(conn,SCOPE.as_dict())
    assert board.accuracy_stats('shadow:analyst',Regime.TREND)==(30,30,1.0)
    assert board.is_active('shadow:analyst',Regime.TREND)
    payload=json.loads(conn.execute("SELECT payload FROM journal WHERE kind='promotion' ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert payload['evaluation_scope']==SCOPE.as_dict()
    conn.close()


def test_scoped_window_matches_but_rejects_paper_and_legacy(tmp_path,monkeypatch):
    conn=connect(str(tmp_path/'db'));evidence(conn,count=1,correct=1)
    import engine.agents.scoreboard as module
    monkeypatch.setattr(module.time,'time',lambda:2000000000)
    row=conn.execute("SELECT id,payload FROM journal WHERE kind='result'").fetchone()
    data=json.loads(row['payload']);data['epoch_close']=1999999999
    conn.execute('UPDATE decisions SET duration_s=60')
    conn.execute('UPDATE orders SET duration_s=60')
    board=focused_board(conn)
    for scope,expected in [(None,0),(SCOPE.as_dict(),1),({**SCOPE.as_dict(),'environment':'paper'},0)]:
        data['evaluation_scope']=scope
        conn.execute('UPDATE journal SET payload=? WHERE id=?',(json.dumps(data),row['id']));conn.commit()
        assert board.accuracy_stats_window('shadow:analyst',Regime.TREND,7)[0]==expected
    conn.close()


import pytest

@pytest.mark.asyncio
async def test_default_runtime_uses_scoped_evidence_not_legacy(tmp_path):
    from engine.orchestrator import Orchestrator
    from test_10_orquestrador import setup_db, CANDLE_NOW
    conn=setup_db(tmp_path/'runtime')
    evidence(conn,count=30,correct=30)
    orch=Orchestrator(conn=conn,symbols=['R_100'],clock=CANDLE_NOW,duration_s=60)
    await orch.run_cycle()
    assert orch.scoreboard.scope == SCOPE
    assert orch.scoreboard.accuracy_stats('shadow:analyst',Regime.TREND)==(0,0,0.0)
    assert not orch.scoreboard.is_active('shadow:analyst',Regime.TREND)
    conn.close()
