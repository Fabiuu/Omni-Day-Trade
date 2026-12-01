import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from engine.jobs.demo_execution_harness import DemoExecutionHarness
from engine.models import Candidate, Decision, Direction, Regime, SignalSet, Vote
from engine.risk.manager import RiskLimits
from engine.storage.db import connect
from engine.ops.demo_guard import RealModeBlocked
from engine.agents.debaters import FavorAgent, ContraAgent


class FakeLlm:
    async def complete(self,*a):return json.dumps(dict(approve=True,confidence=.7,rationale='fixture only'))


class FakeDeriv:
    fixture_only=True
    environment='demo'
    loginid='VRTC123456'
    def __init__(self):self.calls=[];self.profit=-1.;self.terminal={};self.cid=100
    def verify_session(self):return dict(authenticated=True,is_virtual=True,loginid=self.loginid,currency='USD')  # t1g: moeda obrigatoria na prova (Driver 04:10)
    async def call(self,r):
        self.calls.append(r)
        if 'proposal' in r:return {'proposal':dict(id='p1',ask_price=1.)}
        if 'buy' in r:
            self.cid+=1
            return {'buy':dict(contract_id=self.cid,buy_price=1.,start_time=1800000000)}
        if 'proposal_open_contract' in r:
            p=dict(contract_id=self.cid,is_sold=1,status='lost' if self.profit<=0 else 'won',profit=self.profit,sell_time=1800000060)
            p.update(self.terminal)
            return {'proposal_open_contract':p}
        if 'portfolio' in r:return {'portfolio':{'contracts':[]}}
        raise AssertionError(r)


class HarnessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.conn=connect(str(Path(self.tmp.name)/'fixture.sqlite'))
        self.conn.execute("INSERT INTO engine_state(key,value) VALUES('isolated_fixture_db','true')");self.conn.commit()
        self.client=FakeDeriv();self.limits=RiskLimits(max_stake_pct=.02,max_daily_loss_pct=.02,max_consecutive_losses=2,max_trades_per_day=3)
        self.h=DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=100.)
    def tearDown(self):self.h.close();self.conn.close();self.tmp.cleanup()
    async def decision(self,n):
        c=Candidate(SignalSet('R_100',1800000000+n*60,regime=Regime.TREND),Direction.CALL,.8,60)
        context=dict(symbol='R_100',direction='CALL',payout=.8,duration_s=60,regime='trend',indicators={})
        votes=[await a.analyze(c,context) for a in (FavorAgent(FakeLlm(),'fixture'),ContraAgent(FakeLlm(),'fixture'))]
        cur=self.conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,'trend','{}')",('R_100',c.signal.epoch))
        sid=cur.lastrowid
        self.conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.8,60,1,1.,'[]')",(sid,))
        self.conn.executemany('INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) VALUES(?,?,?,?,?)',[(sid,v.agent_name,int(v.approve),v.confidence,v.rationale) for v in votes]);self.conn.commit()
        # Fixture handoff only, not the production historical-accuracy gate.
        self.assertTrue(all(v.approve for v in votes))
        return Decision(c,votes,all(v.approve for v in votes),1.)
    async def test_agents_guard_order_settlement_accounting_risk_stop(self):
        for n in (1,2):
            r=await self.h.run(await self.decision(n));self.assertEqual(r['status'],'fixture_settled');self.assertIsNone(r['profit']);self.assertEqual(r['fixture_profit'],-1.)
        count=len(self.client.calls)
        r=await self.h.run(await self.decision(3));self.assertEqual(r['status'],'risk_stopped');self.assertEqual(len(self.client.calls),count)
        self.assertEqual(self.h.day_state().daily_loss,2.)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0],2)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM agent_scores').fetchone()[0],0)
    async def test_repeat_does_not_duplicate_money_or_order(self):
        d=await self.decision(1);await self.h.run(d);before=len(self.client.calls)
        self.assertEqual((await self.h.run(d))['status'],'no_replay');self.assertEqual(len(self.client.calls),before)
        restarted=DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=100.)
        try:
            self.assertEqual((await restarted.run(d))['status'],'no_replay');self.assertEqual(restarted.day_state().trades_today,1)
        finally:restarted.close()
    async def test_real_rejected_before_client_call(self):
        d=await self.decision(1)
        for attr,value in [('environment','real'),('loginid','CR123456')]:
            old=getattr(self.client,attr);setattr(self.client,attr,value)
            with self.assertRaises(RealModeBlocked):await self.h.run(d)
            setattr(self.client,attr,old)
        self.assertEqual(self.client.calls,[])
    async def test_missing_profit_unknown_not_zero(self):
        self.client.terminal={'profit':None};r=await self.h.run(await self.decision(1))
        self.assertEqual(r['status'],'uncertain');self.assertIsNone(r['profit']);self.assertEqual(self.h.day_state().trades_today,0)
        self.assertEqual(self.conn.execute("SELECT status FROM orders").fetchone()[0],'open')
        count=len(self.client.calls);self.assertEqual((await self.h.run(await self.decision(2)))['status'],'blocked');self.assertEqual(len(self.client.calls),count)
    async def test_wrong_contract_or_unsettled_expiry_unknown(self):
        for bad in ({'contract_id':999},{'is_sold':0,'is_expired':1},{'profit':float('nan')},{'profit':True}):
            with self.subTest(bad=bad):
                strict=__import__('engine.jobs.demo_execution_harness',fromlist=['_StrictFixtureClient'])._StrictFixtureClient(self.client,max_reads=2)
                strict.contract_id=self.client.cid;strict.epoch_open=1800000000;strict.buy_price=1.
                self.client.terminal=bad
                with self.assertRaises(ValueError):await strict.call(dict(proposal_open_contract=1))
    async def test_no_live_client_marker_or_database(self):
        self.client.fixture_only=False
        with self.assertRaises(ValueError):DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=100.)
    async def test_session_unverified_blocks_without_call(self):
        self.client.verify_session=lambda:dict(authenticated=True,is_virtual=False,loginid=self.client.loginid)
        with self.assertRaises(RealModeBlocked):await self.h.run(await self.decision(1))
        self.assertEqual(self.client.calls,[])
    async def test_switch_to_real_after_proposal_never_buys(self):
        original=self.client.call
        async def switch(r):
            out=await original(r)
            if 'proposal' in r:self.client.environment='real'
            return out
        self.client.call=switch
        self.assertEqual((await self.h.run(await self.decision(1)))['status'],'uncertain')
        self.assertFalse(any('buy' in x for x in self.client.calls))
    async def test_finite_reads_and_ambiguous_buy_never_retries(self):
        self.client.terminal=dict(is_sold=0,status='open')
        self.assertEqual((await self.h.run(await self.decision(1)))['status'],'uncertain')
        self.assertEqual(sum('proposal_open_contract' in x for x in self.client.calls),5)
        before=len(self.client.calls)
        self.assertEqual((await self.h.run(await self.decision(2)))['status'],'blocked')
        self.assertEqual(len(self.client.calls),before)
    async def test_buy_timeout_latches_unknown_not_profit(self):
        original=self.client.call
        async def lost_response(r):
            if 'buy' in r:
                self.client.calls.append(r)
                raise TimeoutError('fixture lost response')
            return await original(r)
        self.client.call=lost_response
        d=await self.decision(1)
        self.assertEqual((await self.h.run(d))['status'],'uncertain')
        self.assertEqual((await self.h.run(d))['status'],'no_replay')
        self.assertEqual(self.h.day_state().trades_today,0)
        self.assertEqual(sum('buy' in x for x in self.client.calls),1)
    async def test_wins_never_increase_risk_denominator_or_measured_score(self):
        self.client.profit=.8
        r=await self.h.run(await self.decision(1))
        self.assertEqual(r['fixture_profit'],.8);self.assertFalse(r['calibrated'])
        self.assertEqual(self.h.day_state().bankroll,100.)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM agent_scores').fetchone()[0],0)
    async def test_invalid_stake_and_db_mismatch_no_calls(self):
        d=await self.decision(1)
        for bad in (float('nan'),True,-1,0):
            d.stake=bad
            with self.assertRaises(ValueError):await self.h.run(d)
        d.stake=1.5
        with self.assertRaisesRegex(ValueError,'database_mismatch'):await self.h.run(d)
        self.assertEqual(self.client.calls,[])
    async def test_changed_virtual_account_refused_before_calls(self):
        self.client.loginid='VRTC999999'
        with self.assertRaises(RealModeBlocked):await self.h.run(await self.decision(1))
        self.assertEqual(self.client.calls,[])
    async def test_agent_veto_never_executes(self):
        d=await self.decision(1);d.votes[0].approve=False;d.approved=False
        with self.assertRaises(ValueError):await self.h.run(d)
        self.assertEqual(self.client.calls,[])
    async def test_database_marker_required(self):
        self.conn.execute("DELETE FROM engine_state WHERE key='isolated_fixture_db'");self.conn.commit()
        with self.assertRaisesRegex(ValueError,'isolated_fixture'):DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=100.)
    async def test_non_mapping_request_fails_closed(self):
        from engine.jobs.demo_execution_harness import _StrictFixtureClient
        strict=_StrictFixtureClient(self.client,max_reads=2)
        for bad in (None,1,[],True):
            with self.assertRaises(RealModeBlocked):await strict.call(bad)
        self.assertEqual(self.client.calls,[])
    async def test_measured_scoreboard_noop_accepts_keywords(self):
        from engine.jobs.demo_execution_harness import _NoMeasuredScoreboard
        self.assertIsNone(_NoMeasuredScoreboard().record_outcome(agent_name='favor',won=True))
    async def test_malformed_portfolio_rejected(self):
        from engine.jobs.demo_execution_harness import _StrictFixtureClient
        async def bad(r):return {'portfolio': {'contracts': None}}
        self.client.call=bad
        with self.assertRaisesRegex(ValueError,'portfolio'):
            await _StrictFixtureClient(self.client,max_reads=2).call({'portfolio':1})
    async def test_changed_risk_configuration_refused(self):
        with self.assertRaises(ValueError):DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=200.)

    async def test_risk_and_executor_share_real_intent_binding(self):
        from engine.execution.executor import Executor
        from unittest.mock import patch
        original = Executor._ic
        seen = []
        def checked(executor):
            ic = original(executor)
            seen.append(ic)
            self.assertIs(ic, self.h.risk.intent_conn)
            self.assertIsNone(ic.isolation_level)
            self.assertEqual(executor._session_context(), {"origin": "synthetic_fixture"})
            self.assertEqual(self.h.risk.scope, 'fixture')
            return ic
        with patch.object(Executor, '_ic', checked):
            result = await self.h.run(await self.decision(1))
        self.assertEqual(result['status'], 'fixture_settled')
        self.assertTrue(seen)

    async def test_active_intents_block_before_client_calls(self):
        for state in ('intent', 'unknown', 'bought_unrecorded', 'bought'):
            with self.subTest(state=state):
                self.h._intent_conn.execute('DELETE FROM order_intents')
                self.h._intent_conn.execute(
                    "INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state) "
                    "VALUES('prior','fixture',900,'p1',1.0,0,?)", (state,))
                result = await self.h.run(await self.decision(10))
                self.assertEqual(result['status'], 'risk_stopped')
                self.assertEqual(self.client.calls, [])

    async def test_mutated_risk_scope_fails_before_client_calls(self):
        self.h.risk.scope = 'other'
        with self.assertRaises(RuntimeError):
            await self.h.run(await self.decision(1))
        self.assertEqual(self.client.calls, [])

    async def test_harness_close_closes_only_owned_intent_connection(self):
        import sqlite3
        ic = self.h.risk.intent_conn
        self.h.close()
        self.h.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            ic.execute('SELECT 1')
        self.assertEqual(self.conn.execute('SELECT 1').fetchone()[0], 1)
        with self.assertRaisesRegex(RuntimeError, 'harness_closed'):
            await self.h.run(await self.decision(1))
        self.assertEqual(self.client.calls, [])

if __name__=='__main__':unittest.main()
