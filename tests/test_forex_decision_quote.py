import sqlite3
import pytest
from decimal import Decimal
from engine.application.forex_decision_quote import prepare_decision_quote,QuotePreparationError
from test_deriv_new_demo_readonly import Harness


def database():
    con=sqlite3.connect(':memory:')
    con.executescript('''CREATE TABLE signals(id INTEGER PRIMARY KEY,symbol TEXT,epoch INTEGER);
        CREATE TABLE decisions(id INTEGER PRIMARY KEY,signal_id INTEGER,direction TEXT,payout REAL,
        duration_s INTEGER,approved INTEGER,stake REAL);
        INSERT INTO signals VALUES(1,'frxEURUSD',1700000000);
        INSERT INTO decisions VALUES(1,1,'CALL',0.8,900,1,1);
        INSERT INTO decisions VALUES(2,1,'PUT',0.8,900,1,1);''')
    return con


@pytest.mark.asyncio
async def test_off_does_not_read_database_port_or_ids():
    class Bomb:
        def __getattribute__(self,name):raise AssertionError('off touched')
    result=await prepare_decision_quote(conn=Bomb(),quote_port=Bomb(),decision_id=Bomb(),stake_usd=Decimal('1'))
    assert result==dict(status='disabled',execution_allowed=False,purchase_allowed=False,orders_sent=0,environment='demo')


@pytest.mark.asyncio
async def test_exact_id_not_symbol_epoch_match_and_no_buy():
    h=Harness();s=h.adapter();con=database()
    await s.connect_and_verify()
    try:
        first=await prepare_decision_quote(enabled=True,conn=con,decision_id=1,quote_port=s,stake_usd=Decimal('1'))
        second=await prepare_decision_quote(enabled=True,conn=con,decision_id=2,quote_port=s,stake_usd=Decimal('1'))
        assert (first['direction'],second['direction'])==('CALL','PUT')
        assert first['decision_digest']!=second['decision_digest']
        assert first['status']==second['status']=='quote_only_prepared'
        assert all(r['purchase_allowed'] is r['execution_allowed'] is False for r in (first,second))
        assert first['needs_execution_bridge'] and first['needs_source_and_risk_revalidation']
        assert all('proposal' in r and 'buy' not in r for r in h.sockets[0].sent)
        assert con.execute('SELECT count(*) FROM decisions').fetchone()[0]==2
    finally:await s.close();con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['id','stake','duration','symbol','direction','approved','missing'])
async def test_bad_persisted_scope_no_quote(change):
    h=Harness();s=h.adapter();con=database()
    if change=='stake':con.execute('UPDATE decisions SET stake=2')
    elif change=='duration':con.execute('UPDATE decisions SET duration_s=120')
    elif change=='symbol':con.execute("UPDATE signals SET symbol='R_100'")
    elif change=='direction':con.execute("UPDATE decisions SET direction='HOLD'")
    elif change=='approved':con.execute('UPDATE decisions SET approved=0')
    elif change=='missing':con.execute('DELETE FROM decisions')
    with pytest.raises(QuotePreparationError):
        await prepare_decision_quote(enabled=True,conn=con,decision_id=True if change=='id' else 1,quote_port=s,stake_usd=Decimal('1'))
    assert h.sockets==[] and h.rest==[]
    con.close()


@pytest.mark.asyncio
async def test_decision_mutated_while_quote_waited_is_rejected():
    h=Harness();s=h.adapter();con=database();await s.connect_and_verify()
    h.on_recv=lambda:con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    try:
        with pytest.raises(QuotePreparationError,match='decision_changed_during_quote'):
            await prepare_decision_quote(enabled=True,conn=con,decision_id=1,quote_port=s,stake_usd=Decimal('1'))
        assert len(h.sockets[0].sent)==1 and 'buy' not in h.sockets[0].sent[0]
    finally:await s.close();con.close()


@pytest.mark.asyncio
async def test_fake_quote_port_not_accepted_as_verified_session():
    with pytest.raises(QuotePreparationError,match='verified_readonly_port_required'):
        await prepare_decision_quote(enabled=True,conn=database(),decision_id=1,quote_port=object(),stake_usd=Decimal('1'))
