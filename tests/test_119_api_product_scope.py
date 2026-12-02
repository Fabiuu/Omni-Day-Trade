import json
import pytest
from engine.api import main
from engine.agents.scoreboard import EvaluationScope
from test_20_api_acuracia_agentes import db,add_trade  # noqa: F401 - db = fixture pytest por import

SCOPE=EvaluationScope('deriv','synthetic_index','options','rise_fall','R_100','demo').as_dict()
def label(db,scope):
    for row in db.execute("SELECT id,payload FROM journal WHERE kind='result'").fetchall():
        data=json.loads(row['payload']);data['evaluation_scope']=scope
        db.execute('UPDATE journal SET payload=? WHERE id=?',(json.dumps(data),row['id']))
    db.commit()

def test_default_accuracy_excludes_legacy_paper_and_other_product(db):
    add_trade(db,'a','trend',1,'won',True,1);db.commit()
    for scope in [None,{**SCOPE,'environment':'paper'},{**SCOPE,'product':'cfd'},SCOPE]:
        label(db,scope)
        result=main.agents_accuracy('trend','a')
        assert result['agents'][0]['eligible']==int(scope==SCOPE)
        assert result['evaluation_scope']==SCOPE
        assert result['view']=='focused'

def test_default_transitions_and_report_exclude_legacy(db):
    event=dict(agent_name='a',regime='trend',eligible=30,correct=30,accuracy=1.)
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(1,'promotion',?)",(json.dumps(event),));db.commit()
    assert main.agents_promotions('a','trend')['events']==[]
    assert not any(x['agent_name']=='a' and x['state']=='active' for x in main.agents_relatorio_diario()['agents'])
    event['evaluation_scope']=SCOPE
    db.execute("INSERT INTO journal(ts,kind,payload) VALUES(2,'promotion',?)",(json.dumps(event),));db.commit()
    assert len(main.agents_promotions('a','trend')['events'])==1

def test_legacy_is_explicit_and_readonly(db):
    add_trade(db,'a','trend',1,'won',True,1);db.commit()
    before=db.execute('SELECT count(*) FROM journal').fetchone()[0]
    result=main.agents_accuracy('trend','a',view='legacy')
    assert result['agents'][0]['eligible']==1 and result['view']=='legacy'
    assert result['evaluation_scope'] is None
    assert db.execute('SELECT count(*) FROM journal').fetchone()[0]==before
    with pytest.raises(Exception):main.agents_accuracy(view='real')


def test_panel_scoreboard_ignores_unproven_aggregate(db):
    add_trade(db,'a','trend',1,'won',True,1)
    db.execute("INSERT INTO agent_scores VALUES('a','trend',999,0)");db.commit()
    result=main.scoreboard()
    assert result['view']=='focused'
    assert result['agents'][0]['wins']==0 and result['agents'][0]['weight']==.1
    label(db,SCOPE)
    assert main.scoreboard()['agents'][0]['wins']==1
    assert main.scoreboard(view='legacy')['agents'][0]['wins']==999
