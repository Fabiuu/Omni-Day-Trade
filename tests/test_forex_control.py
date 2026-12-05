import json,sqlite3,subprocess,sys
from decimal import Decimal
import pytest
from engine.execution.executor import _tx,install_intent_schema
from engine.risk.forex_control import install_control,read_control,observe_net,set_kill,MS_PER_DAY

@pytest.fixture
def conn(tmp_path):
    c=sqlite3.connect(tmp_path/'control.sqlite',isolation_level=None)
    install_intent_schema(c);yield c;c.close()

def state(c,now=1000,sid='s'):
    with _tx(c):return read_control(c,sid,now)

def test_default_idempotent_persistence_and_utc(conn):
    ddl=conn.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='order_intents'").fetchall()
    install_control(conn,'s',1000)
    assert state(conn)==dict(kill=False,loss_latched=False,utc_day=0)
    set_kill(conn,'s',1000,True)
    with _tx(conn):assert observe_net(conn,'s',1000,Decimal('-10'),limite_perda_diaria_usd=Decimal("10"))['loss_latched']
    with _tx(conn):assert observe_net(conn,'s',1000,Decimal('99'),limite_perda_diaria_usd=Decimal("10"))['loss_latched']
    install_control(conn,'s',1000)
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None)
    try:
        assert state(other)['kill'] and state(other)['loss_latched']
        assert state(other,MS_PER_DAY-1)['loss_latched']
        assert state(other,MS_PER_DAY)==dict(kill=True,loss_latched=False,utc_day=1)
        with pytest.raises(ValueError,match='day_rewind'):state(other)
        set_kill(other,'s',MS_PER_DAY,False)
    finally:other.close()
    assert not state(conn,MS_PER_DAY)['kill']
    assert conn.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='order_intents'").fetchall()==ddl

def test_transaction_ownership_and_rollback(conn):
    install_control(conn,'s',1000)
    with pytest.raises(RuntimeError):read_control(conn,'s',1000)
    conn.execute('BEGIN IMMEDIATE')
    observe_net(conn,'s',1000,-10,limite_perda_diaria_usd=Decimal("10"))
    assert conn.in_transaction
    with pytest.raises(RuntimeError):set_kill(conn,'s',1000,True)
    assert conn.in_transaction;conn.rollback()
    assert state(conn)==dict(kill=False,loss_latched=False,utc_day=0)
    with pytest.raises(ValueError,match='missing_control_state'):state(conn,sid='absent')

@pytest.mark.parametrize('bad',[True,'-10',Decimal('NaN'),float('inf'),10**10])
def test_invalid_profit(conn,bad):
    install_control(conn,'s',1000)
    with _tx(conn):
        with pytest.raises(ValueError):observe_net(conn,'s',1000,bad)
    assert not state(conn)['loss_latched']

@pytest.mark.parametrize('bad',[0,-1,True,2**53+1])
def test_invalid_now(conn,bad):
    with pytest.raises(ValueError):install_control(conn,'s',bad)


def test_enabled_bool_and_control_corruption(conn):
    install_control(conn,'s',1000)
    for bad in (0,1,'yes',None):
        with pytest.raises(ValueError):set_kill(conn,'s',1000,bad)
    conn.execute("UPDATE forex_control SET utc_day=-1")
    with pytest.raises(ValueError,match='invalid_control_state'):state(conn)


def test_cli_real_processes_and_missing_file(conn,tmp_path):
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    def run(command,db=path):
        return subprocess.run([sys.executable,'-m','engine.risk.forex_control','--db',str(db),'--session','s','--now-ms','1000',command],text=True,capture_output=True)
    for command,enabled in [('init',False),('kill-on',True),('status',True),('kill-off',False)]:
        result=run(command);assert result.returncode==0,result.stderr+result.stdout
        assert json.loads(result.stdout)['kill'] is enabled
    missing=tmp_path/'missing.sqlite';result=run('init',missing)
    assert result.returncode!=0 and not missing.exists()
