import sqlite3
import pytest
from engine.execution.executor import install_intent_schema
from test_forex_session_net_risk import risk

PAIRS={'frxEURUSD':'eur','frxGBPUSD':'gbp','frxUSDJPY':'jpy'}


@pytest.fixture
def conn(tmp_path):
    c=sqlite3.connect(tmp_path/'intent.sqlite',isolation_level=None)
    install_intent_schema(c)
    yield c
    c.close()


def seed(c,key,scope='eur',state='intent',ask=1,created=2000,profit=None,epoch=None):
    c.execute('INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,\'p\',?,?,?,?,?,\'digest\',\'won\')',(key,scope,ask,created,state,profit,epoch))


def project(c,**kwargs):
    args=dict(pair_scopes=PAIRS,session_start_ms=1000,day_start_ms=1000);args.update(kwargs)
    return risk().forex_intent_exposure(c,**args)


def test_f16_empilha_ativas_no_mesmo_scope(conn):
    # Empilhar mesma direcao: 2 ativas no mesmo scope coexistem e a
    # projecao conta cada uma.
    seed(conn,'first');seed(conn,'second')
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==2
    conn.execute('BEGIN IMMEDIATE')
    assert project(conn)==dict(net_pnl_usd='0',reserved_count=2,
                                active_pairs=('frxEURUSD',))
    conn.rollback()


def test_one_active_projection_readonly_and_caller_rollback(conn):
    seed(conn,'first',created=500)
    conn.execute('BEGIN IMMEDIATE')
    assert project(conn)==dict(net_pnl_usd='0',reserved_count=1,active_pairs=('frxEURUSD',))
    assert conn.in_transaction
    conn.rollback()
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    with pytest.raises(ValueError):project(conn)


def test_three_pairs_and_session_net_window(conn):
    for i,s in enumerate(PAIRS.values()):seed(conn,'active'+str(i),scope=s)
    seed(conn,'profit',state='settled',profit='2',epoch=3)
    seed(conn,'loss',state='settled',profit='-1',epoch=4)
    seed(conn,'prior-session',state='settled',profit='-9',created=500,epoch=5)
    seed(conn,'prior-day',state='settled',profit='-8',epoch=1)
    seed(conn,'other',scope='other',state='settled',profit='-99',epoch=4)
    conn.execute('BEGIN IMMEDIATE')
    assert project(conn,day_start_ms=2000)==dict(net_pnl_usd='1',reserved_count=3,active_pairs=tuple(PAIRS))
    conn.rollback()


@pytest.mark.parametrize('changes',[{'ask':2},{'state':'settled','profit':'NaN','epoch':3},{'state':'settled','profit':'Infinity','epoch':3},{'state':'settled','profit':None,'epoch':3}])
def test_malformed_intent_fails_closed(conn,changes):
    seed(conn,'bad',**changes);conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError):project(conn)
    assert conn.in_transaction;conn.rollback()


def test_bad_scope_and_window(conn):
    conn.execute('BEGIN IMMEDIATE')
    for kwargs in ({'pair_scopes':{}},{'session_start_ms':True},{'day_start_ms':0}):
        with pytest.raises(ValueError):project(conn,**kwargs)
    conn.rollback()
