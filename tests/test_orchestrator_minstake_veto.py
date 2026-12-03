"""Unverified production sizing persists a veto, never invents broker facts.
Synthetic candles exercise control flow only, not measured trading performance.
"""
import json
import pytest
from engine.models import Mode
from engine.orchestrator import Orchestrator
from engine.risk.manager import DayState
from test_10_orquestrador import setup_db, FakeAgent, CANDLE_NOW

class ForbiddenRisk:
    def __init__(self):self.calls=[]
    def size_stake(self,*a,**kw):
        self.calls.append('size');raise AssertionError('must not size')
    def check(self,*a,**kw):
        self.calls.append('check');raise AssertionError('must not check')

class ForbiddenExecutor:
    def __init__(self):self.calls=[]
    async def execute(self,*a,**kw):
        self.calls.append('execute');raise AssertionError('must not execute')

@pytest.mark.asyncio
@pytest.mark.parametrize('mode',[Mode.OBSERVE,Mode.AUTONOMOUS_DEMO])
@pytest.mark.parametrize('day',['missing','zero','valid_unbound','invalid_object','mutated'])
async def test_unverified_sizing_veto_is_persisted_not_raised(tmp_path,mode,day):
    conn=setup_db(tmp_path/'case.sqlite')
    state={'missing':None,'zero':DayState(),'valid_unbound':DayState(bankroll=100),'invalid_object':object(),'mutated':DayState(bankroll=100)}[day]
    if day=='mutated':state.bankroll=float('nan')
    risk=ForbiddenRisk();executor=ForbiddenExecutor()
    try:
        orch=Orchestrator(mode,conn=conn,symbols=['R_100'],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=CANDLE_NOW,risk_manager=risk,day_state=state,executor=executor)
        await orch.run_cycle()
        row=conn.execute('SELECT approved,stake,reasons FROM decisions').fetchone()
        assert row is not None and tuple(row[:2])==(0,0.)
        assert json.loads(row[2])==['min_stake_unverified','account_day_state_unverified']
        assert risk.calls==executor.calls==[]
        cuts=[json.loads(r[0]) for r in conn.execute("SELECT payload FROM journal WHERE kind='dl_cut'")]
        assert any(c['stage']=='risco' and c['reason']=='min_stake_unverified' for c in cuts)
        vetoes=[json.loads(r[0]) for r in conn.execute("SELECT payload FROM journal WHERE kind='veto'")]
        assert any('min_stake_unverified' in v['reasons'] for v in vetoes)
        assert conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
    finally:conn.close()

@pytest.mark.asyncio
async def test_no_risk_manager_observe_unchanged(tmp_path):
    conn=setup_db(tmp_path/'observe.sqlite')
    try:
        orch=Orchestrator(Mode.OBSERVE,conn=conn,symbols=['R_100'],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=CANDLE_NOW)
        await orch.run_cycle()
        row=conn.execute('SELECT approved,stake,reasons FROM decisions').fetchone()
        assert tuple(row[:2])==(1,0.)
        assert 'min_stake_unverified' not in row[2]
    finally:conn.close()

@pytest.mark.asyncio
async def test_already_rejected_history_not_relabelled_minimum(tmp_path):
    conn=setup_db(tmp_path/'rejected.sqlite');conn.execute('DELETE FROM stats_regime_hour');conn.commit()
    risk=ForbiddenRisk()
    try:
        orch=Orchestrator(Mode.OBSERVE,conn=conn,symbols=['R_100'],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=CANDLE_NOW,risk_manager=risk)
        await orch.run_cycle()
        row=conn.execute('SELECT approved,reasons FROM decisions').fetchone()
        assert row[0]==0 and 'min_stake_unverified' not in row[1]
        assert not risk.calls
    finally:conn.close()

@pytest.mark.asyncio
async def test_autonomous_without_risk_still_vetoes_before_executor(tmp_path):
    conn=setup_db(tmp_path/"no-risk.sqlite")
    executor=ForbiddenExecutor()
    try:
        orch=Orchestrator(Mode.AUTONOMOUS_DEMO,conn=conn,symbols=["R_100"],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=CANDLE_NOW,executor=executor)
        await orch.run_cycle()
        row=conn.execute("SELECT approved,stake,reasons FROM decisions").fetchone()
        assert tuple(row[:2])==(0,0.)
        assert json.loads(row[2])==["min_stake_unverified","account_day_state_unverified"]
        assert executor.calls==[]
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]==0
    finally:conn.close()
