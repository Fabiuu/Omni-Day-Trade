import sqlite3
import pytest
from engine.execution.executor import install_intent_schema
from engine.risk.forex_persistent_session import load_or_create_risk_context

PAIRS={p:'dot-'+'d'*32+':forex:'+p for p in ('frxEURUSD','frxGBPUSD','frxUSDJPY')}


def test_missing_session_row_not_recreated_when_ready(tmp_path):
    c=sqlite3.connect(tmp_path/'state.db',isolation_level=None);install_intent_schema(c)
    load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=1000)
    c.execute('DELETE FROM forex_risk_sessions')
    with pytest.raises(ValueError,match='context_missing_manual_review'):
        load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=2000)
    assert c.execute('SELECT count(*) FROM forex_risk_sessions').fetchone()[0]==0
    c.close()


def test_changed_local_key_or_account_cannot_create_new_window_same_db(tmp_path):
    c=sqlite3.connect(tmp_path/'state.db',isolation_level=None);install_intent_schema(c)
    ctx=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=1000)
    other={p:scope.replace('d'*32,'e'*32) for p,scope in PAIRS.items()}
    with pytest.raises(ValueError,match='binding_changed_manual_review'):
        load_or_create_risk_context(c,pair_scopes=other,now_ms=2000)
    assert c.execute('SELECT session_start_ms FROM forex_risk_sessions').fetchall()==[(1000,)]
    assert load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=2000)==ctx
    c.close()
