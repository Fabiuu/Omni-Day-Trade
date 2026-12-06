import ast,inspect,sqlite3
from decimal import Decimal
import pytest
from engine.execution.executor import _tx,install_intent_schema
from engine.risk.forex_control import install_control,read_control
from engine.risk.forex_streak import install_streak,read_streak
from engine.risk.forex_settlement import observe_forex_settlement_in_tx as observe
from test_forex_session_net_risk import risk
from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.manager import RiskManager, RiskLimits
from test_forex_intent_exposure import PAIRS
DAY=86_400_000
DIGEST='a'*64

@pytest.fixture
def conn(tmp_path):
    c=sqlite3.connect(tmp_path/'settle.sqlite',isolation_level=None)
    install_intent_schema(c);install_control(c,'s',DAY+1000);install_streak(c,'s')
    yield c;c.close()

def bought(c,key='e',symbol='frxEURUSD',cid=1):
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id) VALUES(?,?,1,'p',1,?,'bought',?)",(key,PAIRS[symbol],DAY+1000,cid))

def obs(c,key='e',symbol='frxEURUSD',cid=1,epoch=DAY//1000+3,risk_override=None,**changes):
    args=dict(control_session_id='s',pair_scopes=PAIRS,session_start_ms=DAY+1000,day_start_ms=DAY,symbol=symbol,idempotency_key=key,contract_id=cid,digest=DIGEST,observed_ms=epoch*1000)
    args.update(changes);return observe(c,risk_override or risk(),**args)

def update(c,key,profit,epoch):
    c.execute("UPDATE order_intents SET state='settled',settle_profit=?,settle_epoch=?,settle_status=?,settle_digest=? WHERE idempotency_key=?",(str(profit),epoch,'won' if profit>0 else 'lost',DIGEST,key))

def settle(c,key='e',profit=-1,symbol='frxEURUSD',cid=1,epoch=DAY//1000+3,risk_override=None):
    with _tx(c):
        update(c,key,profit,epoch)
        return obs(c,key,symbol,cid,epoch,risk_override=risk_override)

def control(c):
    with _tx(c):return read_control(c,'s',DAY+60000)

def test_loss_latch_before_recovery_no_reserve_reopen(conn):
    limited_risk = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                               forex_cfg=ForexCfg(Decimal("1"), Decimal("10"), Decimal("10")))
    bought(conn,'prior',cid=99)
    with _tx(conn):update(conn,'prior',-9,DAY//1000+2)
    bought(conn,'loss',cid=1);bought(conn,'gain','frxGBPUSD',2)
    out=settle(conn,'loss',-1,cid=1,risk_override=limited_risk)
    assert out['net_pnl_usd']=='-10' and out['control']['loss_latched']
    out=settle(conn,'gain',2,'frxGBPUSD',2,DAY//1000+4,risk_override=limited_risk)
    assert out['net_pnl_usd']=='-8' and out['control']['loss_latched']
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    c=sqlite3.connect(path,isolation_level=None)
    try:assert control(c)['loss_latched']
    finally:c.close()
    assert conn.execute("SELECT count(*) FROM forex_streak_events").fetchone()[0]==2


def test_five_losses_three_pairs_no_pause_ever_armed(conn):
    # v22x36q (o dono + assistente): na DEMO NAO ha pausa por
    # streak - 5 perdas contam a streak e pause_until_ms fica ZERO;
    # o ganho reseta a streak e a pausa segue ZERO (nunca existiu).
    for i in range(5):
        symbol=tuple(PAIRS)[i%3];bought(conn,str(i),symbol,i+1)
        out=settle(conn,str(i),-1,symbol,i+1,DAY//1000+3+i)
    assert out['streak']==dict(streak=5,pause_until_ms=0)
    bought(conn,'win',cid=10)
    out=settle(conn,'win',1,cid=10,epoch=DAY//1000+8)
    assert out['streak']==dict(streak=0,pause_until_ms=0)


def test_replay_same_evidence_no_double_count(conn):
    bought(conn);settle(conn)
    with _tx(conn):out=obs(conn)
    assert out['streak']['streak']==1
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==1


def test_trigger_abort_rolls_back_f16_latch_counter(conn):
    bought(conn,'prior',cid=99)
    with _tx(conn):update(conn,'prior',-9,DAY//1000+2)
    bought(conn)
    conn.execute("CREATE TRIGGER reject_streak BEFORE INSERT ON forex_streak_events BEGIN SELECT RAISE(ABORT,'injected'); END")
    with pytest.raises(sqlite3.IntegrityError):settle(conn)
    assert conn.execute("SELECT state,settle_profit FROM order_intents WHERE idempotency_key='e'").fetchone()==('bought',None)
    assert not control(conn)['loss_latched']
    assert read_streak(conn,'s',DAY+60000)['streak']==0
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==0
    assert not conn.in_transaction

@pytest.mark.parametrize('changes',[dict(contract_id=2),dict(digest='b'*64),dict(symbol='frxGBPUSD'),dict(control_session_id='missing'),dict(observed_ms=DAY+1000),dict(observed_ms=2*DAY+3000,day_start_ms=2*DAY)])
def test_bad_binding_rolls_back_caller_settlement(conn,changes):
    bought(conn)
    with pytest.raises(ValueError):
        with _tx(conn):
            update(conn,'e',-1,DAY//1000+3)
            obs(conn,**changes)
    assert conn.execute("SELECT state FROM order_intents WHERE idempotency_key='e'").fetchone()[0]=='bought'
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==0


def test_requires_transaction_and_never_writes_f16():
    tree=ast.parse(inspect.getsource(observe))
    assert not any(isinstance(n,ast.Attribute) and n.attr in ('commit','rollback','executescript') for n in ast.walk(tree))
    sql=[n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and 'order_intents' in n.value]
    assert len(sql)==1 and sql[0].startswith('SELECT ')
    c=sqlite3.connect(':memory:',isolation_level=None)
    try:
        with pytest.raises(RuntimeError):obs(c)
    finally:c.close()
