"""Offline adversarial lifecycle checks. Fake contracts, never broker evidence."""
import asyncio
import unittest
from engine.jobs.demo_execution_harness import DemoExecutionHarness
from test_234_demo_execution_harness import HarnessTests as _FixtureSetup
_setup, _teardown, _decision = _FixtureSetup.setUp, _FixtureSetup.tearDown, _FixtureSetup.decision
del _FixtureSetup


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    setUp = _setup
    tearDown = _teardown
    decision = _decision
    async def test_crash_after_buy_reservation_survives_restart(self):
        class FixtureCrash(BaseException):pass
        original=self.client.call
        async def crash(r):
            if 'buy' in r:
                self.client.calls.append(r)
                raise FixtureCrash()
            return await original(r)
        self.client.call=crash
        d=await self.decision(1)
        with self.assertRaises(FixtureCrash):await self.h.run(d)
        self.assertEqual(self.conn.execute('SELECT state FROM demo_fixture_cycles').fetchone()[0],'reserved')
        h=DemoExecutionHarness(self.conn,self.client,limits=self.limits,opening_bankroll=100.)
        try:
            self.assertEqual((await h.run(d))['status'],'no_replay')
            self.assertEqual((await h.run(await self.decision(2)))['status'],'blocked')
            self.assertEqual(sum('buy' in r for r in self.client.calls),1)
        finally:h.close()
    async def test_task_cancellation_leaves_reservation_not_a_loss(self):
        entered=asyncio.Event();release=asyncio.Event()
        original=self.client.call
        async def paused(r):
            if 'buy' in r:entered.set();await release.wait()
            return await original(r)
        self.client.call=paused;d=await self.decision(1)
        task=asyncio.create_task(self.h.run(d));await entered.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.conn.execute('SELECT state FROM demo_fixture_cycles').fetchone()[0],'reserved')
        self.assertEqual(self.h.day_state().trades_today,0)
        self.assertEqual((await self.h.run(d))['status'],'no_replay')
    async def overlap_while_first_reserved(self, first_decision, second_decision, second_harness=None):
        # Explicit scheduling barrier: never depend on implicit yields in a fake
        # response or asyncio.wait_for, which differ across Python versions.
        entered=asyncio.Event();release=asyncio.Event()
        original=self.client.call
        async def paused(r):
            if 'proposal' in r:
                entered.set()
                await release.wait()
            return await original(r)
        self.client.call=paused
        first=asyncio.create_task(self.h.run(first_decision))
        try:
            await asyncio.wait_for(entered.wait(),timeout=1.)
            self.assertEqual(self.conn.execute('SELECT state FROM demo_fixture_cycles').fetchone()[0],'reserved')
            second=await (second_harness or self.h).run(second_decision)
        finally:
            release.set()
            first_result=await first
            self.client.call=original
        return first_result,second
    async def test_parallel_different_decisions_only_one_can_buy(self):
        d1=await self.decision(1);d2=await self.decision(2)
        r1,r2=await self.overlap_while_first_reserved(d1,d2)
        self.assertEqual(r1['status'],'fixture_settled');self.assertEqual(r2['status'],'blocked')
        self.assertEqual(sum('buy' in r for r in self.client.calls),1)
    async def test_parallel_same_decision_idempotent(self):
        d=await self.decision(1)
        r1,r2=await self.overlap_while_first_reserved(d,d)
        self.assertEqual(r1['status'],'fixture_settled');self.assertEqual(r2['status'],'no_replay')
        self.assertEqual(sum('buy' in r for r in self.client.calls),1)
    async def test_remaining_loss_budget_blocks_next_stake(self):
        self.client.profit=-.6
        await self.h.run(await self.decision(1));await self.h.run(await self.decision(2))
        before=len(self.client.calls)
        r=await self.h.run(await self.decision(3))
        self.assertEqual(r['status'],'risk_stopped')
        self.assertIn('stake_exceeds_remaining_fixture_loss_budget',r['reasons'])
        self.assertEqual(len(self.client.calls),before)
    async def test_different_sqlite_connections_share_durable_latch(self):
        from engine.storage.db import connect
        from pathlib import Path
        other=connect(str(Path(self.tmp.name)/'fixture.sqlite'))
        try:
            second=DemoExecutionHarness(other,self.client,limits=self.limits,opening_bankroll=100.)
            d1=await self.decision(1);d2=await self.decision(2)
            r=await self.overlap_while_first_reserved(d1,d2,second)
            self.assertEqual({x['status'] for x in r},{'fixture_settled','blocked'})
            self.assertEqual(sum('buy' in x for x in self.client.calls),1)
        finally:
            if "second" in locals():second.close()
            other.close()


class ReportTests(unittest.IsolatedAsyncioTestCase):
    setUp = _setup
    tearDown = _teardown
    decision = _decision
    async def test_report_keeps_fixture_amounts_separate_and_db_unchanged(self):
        from engine.jobs.fixture_execution_report import fixture_execution_report
        self.client.profit=.8;await self.h.run(await self.decision(1))
        self.client.profit=-1.;await self.h.run(await self.decision(2))
        self.client.terminal={'profit':None};await self.h.run(await self.decision(3))
        before=self.conn.total_changes
        r=fixture_execution_report(self.conn)
        self.assertAlmostEqual(r['fixture_profit_total'],-.2)
        self.assertEqual(r['fixture_wins'],1);self.assertEqual(r['fixture_losses'],1)
        self.assertEqual(r['fixture_states'],dict(settled=2,uncertain=1,reserved=0))
        self.assertTrue(r['fixture_blocked']);self.assertIsNone(r['profit'])
        self.assertEqual(r['measured_trades'],0);self.assertFalse(r['calibrated'])
        self.assertFalse(r['broker_settlement_verified'])
        self.assertEqual(self.conn.total_changes,before)
    async def test_unmarked_database_refused(self):
        from engine.jobs.fixture_execution_report import fixture_execution_report
        self.conn.execute("DELETE FROM engine_state WHERE key='isolated_fixture_db'")
        with self.assertRaises(ValueError):fixture_execution_report(self.conn)
