import sqlite3
import pytest
from engine.execution.executor import install_intent_schema
from engine.risk.forex_persistent_session import load_or_create_risk_context

PAIRS={p:'dot-'+'c'*32+':forex:'+p for p in ('frxEURUSD','frxGBPUSD','frxUSDJPY')}


@pytest.mark.parametrize('table',['forex_control','forex_streak_state'])
def test_completed_startup_never_recreates_deleted_controls(tmp_path,table):
    c=sqlite3.connect(tmp_path/'state.db',isolation_level=None);install_intent_schema(c)
    load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=1000)
    c.execute('DELETE FROM '+table)
    with pytest.raises(ValueError,match='state_missing_manual_review'):
        load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=2000)
    assert c.execute('SELECT count(*) FROM '+table).fetchone()[0]==0
    c.close()


def test_incomplete_startup_with_intent_refuses_initializer(tmp_path):
    c=sqlite3.connect(tmp_path/'state.db',isolation_level=None);install_intent_schema(c)
    load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=1000)
    c.execute('DELETE FROM forex_risk_ready')
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state) VALUES('pending',?,1,'fixture',1,1500,'unknown')",(PAIRS['frxEURUSD'],))
    with pytest.raises(ValueError,match='incomplete_risk_startup_with_intents'):
        load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=2000)
    assert c.execute('SELECT count(*) FROM forex_risk_ready').fetchone()[0]==0
    assert c.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    c.close()
