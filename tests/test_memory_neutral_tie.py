import sqlite3
import pytest
from engine.agents.memory_ledger import MemoryLedger,normalize_scope_key
from engine.agents.memory_context import MemoryContextBuilder

SCOPE=dict(broker='deriv',product='options',contract_family='rise_fall',asset_class='forex',symbol='frxEURUSD',environment='demo',duration_s=900,granularity_s=60,provenance_class='demo_analysis')


def build(proof_changes=None,link_changes=None):
    clock=[100];ledger=MemoryLedger(sqlite3.connect(':memory:'),clock=lambda:clock[0])
    ledger.capture_decision(operation_id='op1',scope=SCOPE,snapshot={'direction':'CALL'},votes=[],decided_ts=100)
    ledger.bind_operation_account(operation_id='op1',account_ref='fixture-account',environment='demo')
    clock[0]=1001
    proof=dict(won=None,result='TIE',profit=0,epoch_close=1000,currency='USD',signal_id='op1')
    proof.update(proof_changes or {})
    evidence=ledger.record_verified_outcome(account_id='fixture-account',contract_id=804,event_kind='settlement',payload=proof)
    link=dict(won=None,result='TIE',profit=0,epoch_close=1000,currency='USD',evidence=evidence)
    link.update(link_changes or {})
    ledger.link_operation_outcome(operation_id='op1',payload=link)
    return ledger,MemoryContextBuilder(ledger,account_ref='fixture-account')


def test_tie_zero_verified_neutral_visible_not_win_or_loss():
    ledger,builder=build();out=builder._latest_outcome('op1',1100)
    assert out['result']=='TIE' and out['won'] is None and out['profit']==0
    stats=builder._outcome_stats(normalize_scope_key(SCOPE),1100)
    assert stats==dict(settled=0,wins=0,losses=0,win_rate=None)
    assert ledger.conn.execute('SELECT count(*) FROM verified_outcomes').fetchone()[0]==1


@pytest.mark.parametrize('proof,link',[
    ({'profit':1},{}),({}, {'profit':-1}),({'won':False},{}),({}, {'won':True}),
    ({'result':'WIN'},{}),({}, {'result':'LOSS'}),({'profit':None},{}),({}, {'profit':True}),
    ({'epoch_close':999},{}),({'signal_id':'other'},{}),({'profit':'0'},{}),({}, {'won':'None'})])
def test_tie_incoherent_or_wrong_identity_stays_unavailable(proof,link):
    ledger,builder=build(proof,link)
    assert builder._latest_outcome('op1',1100) is None


def test_tie_never_visible_before_arrival_or_to_other_account():
    ledger,builder=build();assert builder._latest_outcome('op1',1000) is None
    other=MemoryContextBuilder(ledger,account_ref='other-fixture')
    assert other._latest_outcome('op1',1100) is None
