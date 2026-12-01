"""Offline-only DEMO execution harness using injected fixture clients.

Reuses Executor/RiskManager/demo guard. Must use an isolated fixture database,
never the runtime trading DB. This module has no network/client factory/CLI.
Fixture profit is NOT broker settlement, measured profit or calibration.
"""
from __future__ import annotations
import asyncio
import json
import math
import sqlite3
from engine.execution.executor import Executor, install_intent_schema, open_intent_conn, _db_path, scope_for
from engine.models import Decision
from engine.ops.demo_guard import RealModeBlocked, assert_demo_environment, assert_demo_loginid, demo_account_ref, guard_deriv_client
from engine.risk.manager import RiskManager, DayState
from engine.storage.db import log_journal


def number(v, *, positive=False):
    if (type(v) not in (int, float) or not -1e100 <= v <= 1e100 or
            not math.isfinite(v) or (positive and v <= 0)):
        raise ValueError('finite_numeric_value_required')
    return float(v)


class _NoMeasuredScoreboard:
    def record_outcome(self, *args, **kwargs):
        pass  # synthetic contracts never train or calibrate measured agent weights


class _StrictFixtureClient:
    # Origem sintética EXPLÍCITA: o Executor grava source_adapter_origin=
    # 'synthetic_fixture' no journal e o settlement verificado NUNCA consome
    # resultado de fixture como prova de corretora.
    fixture_only = True

    def __init__(self, client, *, max_reads):
        self.client = client
        self.max_reads = max_reads
        self.reads = 0
        self.contract_id = None
        self.epoch_open = None
        self.buy_price = None
        self.account = None
        self._session_proof = None

    def verify(self):
        assert_demo_environment(self.client.environment)
        lid = assert_demo_loginid(self.client.loginid)
        if self.client.environment != 'demo':
            raise RealModeBlocked()
        s = self.client.verify_session()
        if not (type(s) is dict and s.get('authenticated') is True and
                s.get('is_virtual') is True and s.get('loginid') == lid):
            raise RealModeBlocked()
        if self.account is not None and lid != self.account:
            raise RealModeBlocked()
        self.account = lid
        # t1f (registro:15): a prova verificada vai junto ao guard.
        self._session_proof = s

    async def subscribe_channel(self, request):
        """UMA assinatura por contract_id; updates do fixture alimentam a fila
        e cada update conta no orçamento finito de leituras de settlement."""
        self.verify()
        if not isinstance(request, dict) or 'proposal_open_contract' not in request \
                or request.get('subscribe') != 1:
            raise RealModeBlocked()
        queue = asyncio.Queue()

        async def feed():
            try:
                while True:
                    response = await self.call(request)
                    await queue.put(response)
                    c = response.get('proposal_open_contract') or {}
                    if c.get('is_sold') == 1 or c.get('is_expired') == 1 or \
                            c.get('status') in {'won', 'lost', 'sold'}:
                        break
            except Exception as exc:
                await queue.put({'error': {'code': type(exc).__name__, 'message': ''}})

        self._feed_task = asyncio.create_task(feed())
        return (1, queue)

    def drop_channel(self, req_id):
        task = getattr(self, '_feed_task', None)
        if task is not None:
            task.cancel()
            self._feed_task = None

    async def forget_once(self, subscription_id):
        self.forgets = getattr(self, 'forgets', 0) + 1

    async def call(self, request):
        self.verify()  # account can change between proposal/buy/settlement
        if not isinstance(request, dict):
            raise RealModeBlocked()
        if 'proposal_open_contract' in request:
            self.reads += 1
            if self.reads > self.max_reads:
                raise ValueError('finite_settlement_read_budget_exhausted')
        if not isinstance(request, dict) or not any(k in request for k in ('proposal','buy','proposal_open_contract','portfolio')):
            raise RealModeBlocked()
        guarded = guard_deriv_client(self.client, environment=self.client.environment, loginid=self.account, session_proof=self._session_proof)
        response = await asyncio.wait_for(guarded.call(request), timeout=2.0)
        if not isinstance(response, dict) or response.get('error'):
            raise ValueError('invalid_fixture_response')
        if 'proposal' in request:
            p = response.get('proposal')
            if not isinstance(p, dict) or not isinstance(p.get('id'), str) or not p['id']:
                raise ValueError('proposal_identity_required')
            ask = number(p.get('ask_price'), positive=True)
            if ask > request['amount']:
                raise ValueError('proposal_exceeds_approved_stake')
        elif 'buy' in request:
            b = response.get('buy')
            if not isinstance(b, dict) or type(b.get('contract_id')) is not int or b['contract_id'] <= 0:
                raise ValueError('contract_identity_required')
            price = number(b.get('buy_price'), positive=True)
            if price > request['price']:
                raise ValueError('buy_exceeds_approved_price')
            epoch = b.get('start_time', b.get('purchase_time'))
            if type(epoch) is not int or epoch <= 0:
                raise ValueError('purchase_time_required')
            self.contract_id, self.epoch_open, self.buy_price = b['contract_id'], epoch, price
        elif 'portfolio' in request:
            p = response.get('portfolio')
            if not isinstance(p, dict) or not isinstance(p.get('contracts'), list):
                raise ValueError('invalid_fixture_portfolio')
        elif 'proposal_open_contract' in request:
            p = response.get('proposal_open_contract')
            if not isinstance(p, dict) or p.get('contract_id') != self.contract_id:
                raise ValueError('settlement_contract_mismatch')
            terminal = (p.get('is_sold') == 1 or p.get('is_expired') == 1 or
                        p.get('status') in ('won', 'lost', 'sold'))
            if terminal:
                # Expiry alone is NOT settlement. Actual explicit profit/time required.
                if p.get('is_sold') != 1 or p.get('status') not in ('won', 'lost', 'sold'):
                    raise ValueError('settlement_not_confirmed')
                profit = number(p.get('profit'))
                epoch = p.get('sell_time') or p.get('date_expiry') or p.get('current_time')
                if type(epoch) is not int or epoch < self.epoch_open:
                    raise ValueError('settlement_time_required')
                if profit < -self.buy_price or (p['status'] == 'won' and profit <= 0) or (p['status'] == 'lost' and profit > 0):
                    raise ValueError('settlement_profit_inconsistent')
        return response


class DemoExecutionHarness:
    def __init__(self, conn, client, *, limits, opening_bankroll, max_result_reads=5):
        if type(max_result_reads) is not int or not 1 <= max_result_reads <= 20:
            raise ValueError('bounded_result_reads_required')
        self.opening = number(opening_bankroll, positive=True)
        if client.fixture_only is not True:
            raise ValueError('fixture_client_only_no_live_activation')
        marker = conn.execute("SELECT value FROM engine_state WHERE key='isolated_fixture_db'").fetchone()
        if marker is None or marker[0] != 'true':
            raise ValueError('isolated_fixture_database_required')
        self.conn, self.client, self.limits = conn, client, limits
        self.account = assert_demo_loginid(client.loginid)
        self.max_reads = max_result_reads
        conn.execute('CREATE TABLE IF NOT EXISTS demo_fixture_cycles ('
                     'sequence INTEGER PRIMARY KEY,decision_id INTEGER UNIQUE NOT NULL,state TEXT NOT NULL,profit REAL, '
                     'contract_id INTEGER UNIQUE,reason TEXT)')
        conn.commit()
        install_intent_schema(conn)  # PARTIDA: o executor F16 so verifica o schema de order_intents, nunca instala
        # Validate every numeric risk field before any client call. Existing risk
        # manager has comparison semantics, not a malformed-config validator.
        for v in (limits.max_stake_pct, limits.max_daily_loss_pct):
            if not 0 < number(v) <= 1:raise ValueError('invalid_risk_fraction')
        for v in (limits.max_consecutive_losses, limits.max_trades_per_day):
            if type(v) is not int or v <= 0:raise ValueError('invalid_risk_count')
        config = json.dumps([self.opening, limits.max_stake_pct, limits.max_daily_loss_pct,
                             limits.max_consecutive_losses, limits.max_trades_per_day,
                             assert_demo_loginid(client.loginid)])
        key = 'demo_fixture_risk_config'
        old = conn.execute('SELECT value FROM engine_state WHERE key=?',(key,)).fetchone()
        if old is not None and old[0] != config:
            raise ValueError('fixture_risk_config_changed')
        conn.execute('INSERT OR IGNORE INTO engine_state(key,value) VALUES(?,?)',(key,config))
        conn.commit()

        # One owned autocommit connection shared by risk and each fixture executor.
        # No no-intent fixture bypass. Scope comes from the same synthetic context
        # that Executor._session_context returns for _StrictFixtureClient.
        self._intent_conn = open_intent_conn(_db_path(conn))
        self._closed = False
        try:
            self.risk = RiskManager(limits, intent_conn=self._intent_conn,
                                    scope=scope_for({"origin": "synthetic_fixture"}))
        except BaseException:
            self._intent_conn.close()
            self._closed = True
            raise

    def close(self):
        """Caller owns harness lifetime; closing never closes its trading DB."""
        if not self._closed:
            self._intent_conn.close()
            self._closed = True

    def day_state(self):
        rows = self.conn.execute("SELECT profit FROM demo_fixture_cycles WHERE state='settled' ORDER BY sequence").fetchall()
        losses = sum(-r[0] for r in rows if r[0] < 0)
        streak = 0
        for r in reversed(rows):
            if r[0] >= 0:break
            streak += 1
        # Opening balance is the fixed denominator, not enlarged after wins.
        return DayState(self.opening, losses, streak, len(rows))

    async def run(self, decision):
        if self._closed:
            raise RuntimeError("fixture_harness_closed")
        if not isinstance(decision, Decision) or not decision.approved:
            raise ValueError('approved_agent_decision_required')
        number(decision.stake, positive=True)
        c = decision.candidate
        if c.signal.symbol not in ('R_100','R_75','R_50') or type(c.duration_s) is not int or c.duration_s < 60 or c.duration_s % 60:
            raise ValueError('supported_binary_duration_required')
        strict = _StrictFixtureClient(self.client, max_reads=self.max_reads)
        strict.account = self.account
        strict.verify()
        executor = Executor(strict, self.conn, scoreboard=_NoMeasuredScoreboard(),
                            intent_conn=self._intent_conn)
        if scope_for(executor._session_context()) != self.risk.scope:
            raise RuntimeError("fixture_risk_executor_scope_mismatch")
        did = executor._decision_id(decision)
        stored = self.conn.execute('SELECT approved,stake,payout FROM decisions WHERE id=?',(did,)).fetchone()
        if stored is None or stored[0] != 1 or stored[1] != decision.stake or stored[2] != c.payout:
            raise ValueError('decision_database_mismatch')
        report = dict(evidence_kind='synthetic_fixture', broker_settlement_verified=False,
                      calibrated=False, profit=None, decision_id=did)
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            existing = self.conn.execute('SELECT state FROM demo_fixture_cycles WHERE decision_id=?',(did,)).fetchone()
            if existing:
                self.conn.rollback()
                return dict(report,status='no_replay',prior_state=existing[0])
            if self.conn.execute("SELECT 1 FROM demo_fixture_cycles WHERE state IN ('reserved','uncertain')").fetchone():
                self.conn.rollback()
                return dict(report,status='blocked',reason='uncertain_prior_cycle')
            day = self.day_state()
            ok, reasons = self.risk.check(decision, day)
            if decision.stake > self.limits.max_daily_loss_pct * self.opening - day.daily_loss:
                reasons.append('stake_exceeds_remaining_fixture_loss_budget')
                ok = False
            if not ok:
                self.conn.rollback()
                log_journal(self.conn,'demo_fixture_risk_stop',dict(decision_id=did,reasons=reasons))
                return dict(report,status='risk_stopped',reasons=reasons)
            self.conn.execute("INSERT INTO demo_fixture_cycles(decision_id,state) VALUES(?,'reserved')",(did,))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        try:
            order = await executor.execute(decision)
            result = await executor.wait_result(order)
            self.conn.execute("UPDATE demo_fixture_cycles SET state='settled',profit=?,contract_id=? WHERE decision_id=?",
                              (result.profit,order.contract_id,did))
            self.conn.commit()
            return dict(report,status='fixture_settled',fixture_profit=result.profit,fixture_won=result.won)
        except Exception as exc:
            self.conn.execute("UPDATE demo_fixture_cycles SET state='uncertain',reason=? WHERE decision_id=?",(type(exc).__name__,did))
            self.conn.commit()
            return dict(report,status='uncertain',reason=type(exc).__name__)
