import copy,json
import pytest
from engine.agents.research_observers import ResearchObservers
from engine.agents.llm import QuotaExceeded
from engine.models import Mode
from engine.orchestrator import Orchestrator
from test_10_orquestrador import setup_db, FakeAgent, CANDLE_NOW

class MutatingObserver:
    def __init__(self,conn,fail=False):self.conn=conn;self.calls=[];self.fail=fail
    async def observe(self,candidate,context):
        assert self.conn.execute('SELECT COUNT(*) FROM decisions').fetchone()[0]==1
        self.calls.append(copy.deepcopy(context))
        candidate.direction='CORRUPT'
        context['votes']=[{'agent':'risk_debate','approve':False,'confidence':1}]
        if self.fail:raise QuotaExceeded('PRIVATE-SOURCE')
        return [{'id':'risk_debate','status':'observed','approve':False,'confidence':1.,'calls_used':4,'raw_prompt':'PRIVATE-SOURCE'}]

@pytest.mark.asyncio
@pytest.mark.parametrize('failure',[False,True])
async def test_real_orchestrator_baseline_identical_after_observer_mutation(tmp_path,failure):
    decisions=[]
    for enabled in (False,True):
        conn=setup_db(tmp_path/str(enabled))
        runner=MutatingObserver(conn,failure) if enabled else None
        try:
            o=Orchestrator(Mode.OBSERVE,conn=conn,symbols=['R_100'],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=CANDLE_NOW,research_observer_runner=runner)
            await o.run_cycle()
            decisions.append(tuple(conn.execute('SELECT approved,stake,direction,reasons FROM decisions').fetchone()))
            assert conn.execute('SELECT count(*) FROM votes').fetchone()[0]==1
            if enabled:
                assert len(runner.calls)==1
                payload=conn.execute("SELECT payload FROM journal WHERE kind='research_shadow_comparison'").fetchone()[0]
                assert 'PRIVATE-SOURCE' not in payload
                evidence=json.loads(payload)
                assert evidence['baseline']['approved'] is True
                assert evidence['measured'] is False and evidence['order_influence'] is False
                assert len(evidence['observers'])==2
                assert o._research_frames==[]
                assert conn.execute("SELECT count(*) FROM agent_scores WHERE agent_name IN ('multiround_debate','risk_debate')").fetchone()[0]==0
        finally:conn.close()
    assert decisions[0]==decisions[1]

@pytest.mark.asyncio
async def test_fixture_order_identical_completed_before_observer(tmp_path):
    from datetime import datetime,timezone
    from engine.jobs.demo_execution_harness import DemoExecutionHarness
    from engine.risk.manager import RiskLimits,DayState
    from test_235_orchestrator_fixture_handoff import FixedFixtureStake
    from test_234_demo_execution_harness import FakeDeriv
    now=datetime(2026,11,6,12,tzinfo=timezone.utc)
    outputs=[]
    for enabled in (False,True):
        conn=setup_db(tmp_path/str(enabled),base_epoch=int(now.timestamp())-4800)
        conn.execute("INSERT INTO engine_state VALUES('isolated_fixture_db','true')");conn.commit()
        client=FakeDeriv();limits=RiskLimits(max_stake_pct=.02)
        harness=DemoExecutionHarness(conn,client,limits=limits,opening_bankroll=100.)
        class PostOrderObserver(MutatingObserver):
            async def observe(self,candidate,context):
                assert any('buy' in item for item in client.calls)
                return await super().observe(candidate,context)
        runner=PostOrderObserver(conn) if enabled else None
        try:
            o=Orchestrator(Mode.AUTONOMOUS_DEMO,conn=conn,symbols=['R_100'],agents=[FakeAgent()],payout_provider=lambda _: 1.9,clock=now,duration_s=60,fixture_execution_harness=harness,risk_manager=FixedFixtureStake(limits,intent_conn=harness.risk.intent_conn,scope=harness.risk.scope),day_state=DayState(bankroll=100.),research_observer_runner=runner)
            await o.run_cycle()
            outputs.append((tuple(conn.execute('SELECT approved,stake,direction FROM decisions').fetchone()),sum('buy' in item for item in client.calls)))
            if enabled:assert len(runner.calls)==1
        finally:harness.close();conn.close()
    assert outputs[0]==outputs[1] and outputs[0][1]==1

@pytest.mark.asyncio
async def test_real_modules_shared_finite_budget_no_raw_output():
    from engine.agents.llm import FakeLlmClient
    from test_134_debate_multiround import _candidate
    from test_134_debate_multiround import _context
    c=FakeLlmClient()
    result=await ResearchObservers(c,'fake').observe(_candidate(),_context())
    assert {i['id'] for i in result}=={'multiround_debate','risk_debate'}
    assert sum(i['calls_used'] for i in result)<=7
    assert all(set(i)=={'id','status','approve','confidence','calls_used'} for i in result)

def test_startup_not_silently_activating_and_baseline_nine_unchanged():
    from engine.agents.team import build_team
    from engine.agents.llm import FakeLlmClient
    team=build_team(FakeLlmClient(),'fake')
    assert len(team)==9
    assert not {'multiround_debate','risk_debate'}&{getattr(getattr(a,'inner',a),'name') for a in team}
