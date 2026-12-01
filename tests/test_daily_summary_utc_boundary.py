"""Fixed local SQLite boundary fixtures, not provider settlement evidence."""
import json
from datetime import datetime, timedelta, timezone
import pytest
from engine.storage.db import connect
from engine.agents.decision_logger import DecisionLogger

DAY=datetime(2026,11,10,tzinfo=timezone.utc)
END=DAY+timedelta(days=1)-timedelta(microseconds=1)
LAST=int((DAY+timedelta(days=1)).timestamp())-1

@pytest.fixture
def local(tmp_path):
    conn=connect(str(tmp_path/'boundary.sqlite'))
    yield conn,DecisionLogger(conn)
    conn.close()


def add(conn, *, close, won=True, profit=0.8, decision_ms=None):
    """Pin every time used by summary. No now()/SQLite time default dependency."""
    decision_ms=decision_ms if decision_ms is not None else int(DAY.timestamp()*1000)+1000
    signal=conn.execute('INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,?,?)',('frxEURUSD',decision_ms//1000,'trend','{}')).lastrowid
    decision=conn.execute('INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,?,?,?,?,?,?)',(signal,'CALL',0.8,900,1,1,'[]')).lastrowid
    contract=1000+decision
    conn.execute('INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,?,?,?,?)',(decision,contract,1,decision_ms//1000,900,'open'))
    conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',(decision_ms,'dl_decision',json.dumps(dict(decision_id=decision,signal_id=signal,final_result='approved',symbol='frxEURUSD',mode='autonomous_demo'))))
    result=dict(contract_id=contract,won=won,epoch_close=close)
    if profit is not None:result['profit']=profit
    conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',(decision_ms+1,'result',json.dumps(result)))
    conn.commit()


@pytest.mark.parametrize('won,profit',[(True,0.8),(False,-1.0)])
@pytest.mark.parametrize('close,measured',[(int(DAY.timestamp())-1,False),(int(DAY.timestamp()),True),(int(DAY.timestamp())+1,True),(LAST-1,True),(LAST,True),(LAST+1,False)])
def test_utc_whole_day_inclusive_boundaries(local,won,profit,close,measured):
    conn,logger=local;add(conn,close=close,won=won,profit=profit)
    before=conn.total_changes;summary=logger.daily_summary(DAY,END);counts=summary['counts']
    assert conn.total_changes==before
    assert counts['total_orders']==1
    assert counts['measured_orders']==int(measured)
    assert counts['unmeasured_orders']==int(not measured)
    assert counts['open_orders']==int(not measured)
    assert counts['won']==int(measured and won) and counts['lost']==int(measured and not won)
    assert counts['total_profit']==(profit if measured else None)
    assert counts['measured_orders']+counts['unmeasured_orders']==counts['total_orders']
    assert 'LOCAL' in summary['text']


@pytest.mark.parametrize('start,end,close,measured',[
    (DAY+timedelta(milliseconds=1),END,int(DAY.timestamp()),False),
    (DAY+timedelta(milliseconds=1),END,int(DAY.timestamp())+1,True),
    (DAY,DAY+timedelta(seconds=2),int(DAY.timestamp())+2,True),
    (DAY,DAY+timedelta(seconds=2,milliseconds=-1),int(DAY.timestamp())+2,False),
    (DAY+timedelta(seconds=1,milliseconds=1),END,int(DAY.timestamp())+1,False),
])
def test_fractional_start_end_exact_ms_and_coverage(local,start,end,close,measured):
    conn,logger=local;add(conn,close=close,decision_ms=int((start+timedelta(milliseconds=1)).timestamp()*1000))
    counts=logger.daily_summary(start,end)['counts']
    assert counts['total_orders']==1
    assert counts['measured_orders']==int(measured) and counts['unmeasured_orders']==int(not measured)
    assert counts['measured_orders']+counts['unmeasured_orders']==1


@pytest.mark.parametrize('offset',[-3,5.5,14,-12])
def test_equivalent_offsets_same_interval(local,offset):
    conn,logger=local;add(conn,close=LAST)
    utc=logger.daily_summary(DAY,END)
    zone=timezone(timedelta(hours=offset))
    converted=logger.daily_summary(DAY.astimezone(zone),END.astimezone(zone))
    assert converted['counts']==utc['counts'] and converted['by_symbol']==utc['by_symbol']
    assert converted['counts']['measured_orders']==1


@pytest.mark.parametrize('won',[True,False])
def test_missing_profit_is_none_not_zero(local,won):
    conn,logger=local;add(conn,close=LAST,won=won,profit=None)
    summary=logger.daily_summary(DAY,END)
    assert summary['counts']['measured_orders']==1 and summary['counts']['total_profit'] is None
    assert 'N/A' in summary['text'] and 'P&L LOCAL' in summary['text']


def test_invalid_boolean_remains_unmeasured(local):
    conn,logger=local;add(conn,close=LAST,won='false')
    counts=logger.daily_summary(DAY,END)['counts']
    assert counts['won']==counts['lost']==counts['measured_orders']==0
    assert counts['unmeasured_orders']==counts['open_orders']==1
    assert counts['total_profit'] is None


def test_epoch_zero_still_unsupported_and_covered(local):
    # Deliberately preserve the existing truthiness policy, no silent expansion.
    conn,logger=local;zero=datetime(1970,1,1,tzinfo=timezone.utc)
    add(conn,close=0,decision_ms=1)
    counts=logger.daily_summary(zero,zero+timedelta(days=1))['counts']
    assert counts['total_orders']==counts['open_orders']==counts['unmeasured_orders']==1
    assert counts['measured_orders']==0 and counts['total_profit'] is None


def test_next_day_decision_cohort_not_invented(local):
    conn,logger=local;add(conn,close=LAST+1)
    summary=logger.daily_summary(DAY+timedelta(days=1),DAY+timedelta(days=2))
    assert summary['counts']['total_orders']==0  # Existing decision cohort, not settlement-date ledger.


def test_caller_transaction_stays_owned_and_read_only(local):
    conn,logger=local;add(conn,close=LAST)
    conn.execute('BEGIN');conn.execute("INSERT INTO engine_state(key,value) VALUES('utc_caller_marker','1')")
    before=conn.total_changes;counts=logger.daily_summary(DAY,END)['counts']
    assert counts['measured_orders']==1 and conn.in_transaction and conn.total_changes==before
    conn.rollback();assert conn.execute("SELECT 1 FROM engine_state WHERE key='utc_caller_marker'").fetchone() is None
