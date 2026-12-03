"""Actual Orchestrator gates and offline execution sink, no network or calibration.

Synthetic historical rows below exercise branching only. Never measured accuracy.
"""
import copy,json
from datetime import datetime,timezone
import pytest
from engine.models import Mode,Vote
from engine.orchestrator import Orchestrator
from engine.jobs.demo_execution_harness import DemoExecutionHarness
from engine.risk.manager import RiskManager, RiskLimits, DayState
from engine.ops.demo_guard import RealModeBlocked
from test_10_orquestrador import setup_db
from test_234_demo_execution_harness import FakeDeriv

NOW=datetime(2026,11,6,12,tzinfo=timezone.utc)

class Spy:
    def __init__(self,name,shadow=False):self.name=name;self.shadow=shadow;self.contexts=[]
    async def analyze(self,candidate,context):
        self.contexts.append(copy.deepcopy(context))
        return Vote(self.name,True,.95,'ok')


class FixedFixtureStake(RiskManager):
    def size_stake(self,bankroll):return 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize('state',['fresh','history_absent','history_losing','stopped','real','observe','risk_stop'])
async def test_actual_orchestrator_to_fixture_sink_keeps_gates(tmp_path,state):
    conn=setup_db(tmp_path/'synthetic.sqlite',base_epoch=int(NOW.timestamp())-80*60)
    conn.execute("INSERT INTO engine_state(key,value) VALUES('isolated_fixture_db','true')")
    if state=='history_absent':conn.execute('DELETE FROM stats_regime_hour')
    if state=='history_losing':conn.execute('UPDATE stats_regime_hour SET wins=20')
    if state=='stopped':conn.execute("UPDATE engine_state SET value='0' WHERE key='running'")
    conn.commit()
    client=FakeDeriv()
    if state=='real':client.environment='real'
    limits=RiskLimits(max_stake_pct=.02,max_daily_loss_pct=.02,max_consecutive_losses=2,max_trades_per_day=3)
    harness=DemoExecutionHarness(conn,client,limits=limits,opening_bankroll=100.)
    if state=='risk_stop':
        conn.execute("INSERT INTO demo_fixture_cycles(decision_id,state,profit,contract_id) VALUES(-1,'settled',-2.,99)")
        conn.commit()
    orch=Orchestrator(Mode.OBSERVE if state=='observe' else Mode.AUTONOMOUS_DEMO,
                      conn=conn,symbols=['R_100'],agents=[Spy('active')],
                      payout_provider=lambda _: 1.9,clock=NOW,
                      risk_manager=FixedFixtureStake(limits,intent_conn=harness.risk.intent_conn,scope=harness.risk.scope),day_state=DayState(bankroll=100.),
                      fixture_execution_harness=harness,duration_s=60)
    try:
        if state=='real':
            with pytest.raises(RealModeBlocked):await orch.run_cycle()
        else:await orch.run_cycle()
        assert conn.execute('SELECT COUNT(*) FROM agent_scores').fetchone()[0]==0
        assert conn.execute("SELECT COUNT(*) FROM journal WHERE kind='cycle_result'").fetchone()[0]==0
        rows=conn.execute("SELECT payload FROM journal WHERE kind='fixture_cycle_result'").fetchall()
        if state in ('fresh','risk_stop'):
            assert len(rows)==1
            report=json.loads(rows[0][0])
            assert report['status']==('fixture_settled' if state=='fresh' else 'risk_stopped')
            assert report['profit'] is None and report['calibrated'] is False
            assert report['broker_settlement_verified'] is False
        else:assert not rows
        assert sum('buy' in r for r in client.calls)==int(state=='fresh')
        if state=='fresh':
            decision=conn.execute('SELECT approved,stake FROM decisions').fetchone()
            assert tuple(decision)==(1,1.)
            assert harness.day_state().daily_loss==1.
        elif state=='stopped':
            # Motor parado pula a fase ativa: sinal/votos shadow persistem, decisão não.
            assert conn.execute('SELECT COUNT(*) FROM decisions').fetchone()[0]==0
        elif state in ('history_absent','history_losing'):
            assert conn.execute('SELECT approved FROM decisions').fetchone()[0]==0
    finally:harness.close();conn.close()


def test_sink_cannot_mix_runtime_executor_or_other_database(tmp_path):
    conn=setup_db(tmp_path/'fixture');conn.execute("INSERT INTO engine_state VALUES('isolated_fixture_db','true')");conn.commit()
    other=setup_db(tmp_path/'other')
    try:
        h=DemoExecutionHarness(conn,FakeDeriv(),limits=RiskLimits(),opening_bankroll=100.)
        with pytest.raises(ValueError,match='fixture_handoff'):
            Orchestrator(conn=conn,fixture_execution_harness=h,executor=object())
        with pytest.raises(ValueError,match='fixture_handoff'):
            Orchestrator(conn=other,fixture_execution_harness=h)
    finally:
        if "h" in locals():h.close()
        conn.close();other.close()
