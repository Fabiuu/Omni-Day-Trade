"""Observed directional collection -> existing signal/decision/journal, NO_BUY.

Local IDs are allocated BEFORE collection and passed to its trusted scope.
Return times are vote receipts, not source TTL/authenticity. No SourceStamp is
invented, no decision is approved, no intent/order/transport is created.
"""
import hashlib
import json
import math
from contextlib import contextmanager
from decimal import Decimal
from engine.agents.directional_contract import build_directional_vote
from engine.data.forex_news_capture_audit import audit_news_evidence
from engine.data.forex_observed_context import audit_observed_indicators
from engine.data.forex_observed_calendar import audit_observed_calendar
from engine.data.forex_observed_usd import audit_observed_usd


def _json(value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)
    if len(raw.encode())>262144:raise ValueError('observed_capture_size')
    return raw


@contextmanager
def _tx(conn):
    if conn.in_transaction:raise RuntimeError('capture_requires_idle_connection')
    conn.execute('BEGIN IMMEDIATE')
    try:yield;conn.commit()
    except BaseException:conn.rollback();raise


class ObservedForexCapture:
    def __init__(self,conn,*,cycle_journal=None,stake_usd=Decimal("1")):
        if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd<=0:
            raise ValueError('invalid_stake')
        self.conn=conn
        self._pending={}
        self._cycles=cycle_journal
        self._stake_usd=stake_usd

    def begin(self,packet,*,now_ms,now_mono,cycle_anchor_mono=None):
        if (type(packet) is not dict or type(now_ms) is not int or now_ms<=0
                or type(now_mono) not in (int,float) or not math.isfinite(now_mono)):
            raise ValueError('invalid_observed_capture_input')
        scope=packet['trusted_scope'];timing=packet['timing']
        if scope.get('environment')!='demo' or scope.get('symbol') not in ('frxEURUSD','frxGBPUSD','frxUSDJPY') or scope.get('duration_s')!=900:
            raise ValueError('demo_capture_scope_required')
        build_directional_vote({},trusted_scope=scope,eligible_symbols=packet['eligible_symbols'],
            received_mono={},now_mono=now_mono,profile='forex_v1',trusted_stake=self._stake_usd,
            cycle_anchor_mono=cycle_anchor_mono)
        if (type(timing) is not dict or set(timing)!={'next_entry_ms','candle_asof_ms'}
                or any(type(v) is not int or v<=0 for v in timing.values())):
            raise ValueError('capture_exact_timing_required')
        # Digest actual packet inputs. Do not copy credentials, memory, or arbitrary
        # source text into a new log. These hashes do not prove source authenticity.
        contexts=packet.get('contexts')
        if type(contexts) is not dict:raise ValueError('capture_contexts_required')
        digests={role:hashlib.sha256(_json(value).encode()).hexdigest() for role,value in contexts.items()}
        metadata=dict(original_scope=scope,timing=timing,input_digests=digests,
            source_eligibility='unverified',source_ttl_verified=False,account_identity_verified=False)
        cycle=None
        if self._cycles is not None:
            try:
                cycle=dict(cycle_id=self._cycles.begin(symbol=scope['symbol'],entry_ms=timing['next_entry_ms'],
                    config_version=scope['config_version'],now_ms=now_ms,now_mono=now_mono))
            except ValueError as exc:
                if str(exc)!='cycle_session_unverifiable':raise
                cycle=dict(status='unverifiable',reason='cycle_session_unverifiable',elapsed_observed_900s=False,
                    execution_allowed=False,purchase_allowed=False)
        with _tx(self.conn):
            cur=self.conn.execute('INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,?,?)',
                (scope['symbol'],scope['evidence_asof_ms']//1000,'unverified',_json(metadata)))
            sid=cur.lastrowid
            cur=self.conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'HOLD',0,900,0,?,?)",
                (sid,float(self._stake_usd),_json(['NO_BUY_CAPTURE_PENDING'])))
            did=cur.lastrowid
            bound_scope=dict(scope,signal_id=str(sid),decision_id=str(did))
            self.conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',
                (now_ms,'forex_observed_signal',_json(dict(scope=bound_scope,original_scope=scope,
                    environment='demo',execution_allowed=False,purchase_allowed=False,
                    account_identity_verified=False,source_ttl_verified=False,orders_sent=0))))
        news_context=json.loads(_json(contexts.get('analyst_news',{})))
        indicator_context=json.loads(_json({k:v for k,v in contexts.items() if k in ('analyst_technical','analyst_volatility','favor','contra','multiround_debate','risk_debate')}))
        calendar_context=json.loads(_json(contexts.get('entry_timer',{})))
        self._pending[str(did)]=(sid,dict(bound_scope),json.loads(_json(metadata)),news_context,indicator_context,calendar_context,cycle)
        result=dict(packet,trusted_scope=bound_scope)
        return result

    def __call__(self,*,scope,collected,selection_result,reason,phase,observed_ms,now_mono,cycle_anchor_mono=None,
            timing,role_inputs,metrics,payout):
        did=scope.get('decision_id');pending=self._pending.get(did)
        if pending is None or scope!=pending[1]:raise ValueError('capture_scope_mismatch')
        if type(observed_ms) is not int or observed_ms<=0:raise ValueError('capture_observed_time')
        sid,_,metadata,news_context,indicator_context,calendar_context,cycle=pending
        if timing!=metadata['timing']:raise ValueError('capture_timing_changed')
        env=build_directional_vote(collected['records'],trusted_scope=scope,
            eligible_symbols=frozenset({scope['symbol']}),received_mono=collected['received_mono'],
            now_mono=now_mono,profile='forex_v1',trusted_stake=self._stake_usd,
            cycle_anchor_mono=cycle_anchor_mono)
        direction=selection_result if selection_result in ('CALL','PUT') else 'HOLD'
        actual_payout=Decimal(0)
        if payout.get('payout_is_live') is True:
            try:
                ask=Decimal(str(payout.get('ask_price')));ratio=Decimal(str(payout.get('payout_total')))
            except Exception:raise ValueError('capture_live_quote_invalid') from None
            if not ask.is_finite() or ask!=self._stake_usd or not ratio.is_finite() or not 1<=ratio<=100:
                raise ValueError('capture_live_quote_invalid')
            actual_payout=ratio
        news_audit=audit_news_evidence(news_context,symbol=scope['symbol'],now_ms=observed_ms)
        indicator_audit=audit_observed_indicators(indicator_context,symbol=scope['symbol'],now_ms=observed_ms,now_mono=now_mono)
        calendar_audit=audit_observed_calendar(calendar_context,role_inputs=role_inputs,symbol=scope['symbol'],now_ms=observed_ms,now_mono=now_mono)
        usd_context=role_inputs.get('usd_context') if type(role_inputs) is dict else None
        usd_audit=audit_observed_usd(usd_context,now_ms=observed_ms,now_mono=now_mono)
        receipt=dict(usd_evidence_audit=usd_audit,calendar_evidence_audit=calendar_audit,indicator_evidence_audit=indicator_audit,news_evidence_audit=news_audit,scope=scope,original_scope=metadata['original_scope'],phase=phase,reason=reason,
            selector_result=selection_result,records=collected['records'],received_mono=collected['received_mono'],
            checked_mono=now_mono,observed_ms=observed_ms,timing=timing,input_digests=metadata['input_digests'],
            role_readings=collected.get('role_readings'),current_role_inputs_digest=hashlib.sha256(_json(role_inputs).encode()).hexdigest(),
            metrics=metrics,payout=payout,available_roles=[a.id for a in env.agents if a.status=='available'],
            missing_directional_roles=[a.id for a in env.agents if a.status!='available' and a.id not in ('entry_timer','analyst_context_score')],
            context_readings_status='observed' if collected.get('role_readings') is not None else 'unavailable',
            environment='demo',source_eligibility='unverified',source_ttl_verified=False,
            account_identity_verified=False,execution_allowed=False,purchase_allowed=False,orders_sent=0)
        canonical=_json(receipt)
        receipt['receipt_digest']=hashlib.sha256(canonical.encode()).hexdigest()
        with _tx(self.conn):
            row=self.conn.execute('SELECT signal_id,direction,payout,duration_s,approved,stake FROM decisions WHERE id=?',(int(did),)).fetchone()
            if row is None or tuple(row)!=(sid,'HOLD',0,900,0,float(self._stake_usd)):raise ValueError('capture_decision_changed')
            self.conn.execute('UPDATE decisions SET direction=?,payout=?,reasons=? WHERE id=?',
                (direction,float(actual_payout),_json(['NO_BUY_OBSERVED_ONLY','SOURCE_ELIGIBILITY_UNVERIFIED',reason]),int(did)))
            self.conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',
                (observed_ms,'forex_observed_collection',_json(receipt)))
        if cycle is not None:
            if 'cycle_id' in cycle:
                if observed_ms<timing['next_entry_ms']:
                    self._cycles.append_collection(cycle_id=cycle['cycle_id'],decision_id=int(did),signal_id=sid,
                        collection_digest=receipt['receipt_digest'],now_ms=observed_ms,now_mono=now_mono)
                    cycle.update(self._cycles.evaluate(cycle_id=cycle['cycle_id'],now_ms=observed_ms,now_mono=now_mono))
                else:
                    cycle.update(status='unverifiable',reason='cycle_collection_after_entry',elapsed_observed_900s=False,
                        execution_allowed=False,purchase_allowed=False)
            with _tx(self.conn):
                self.conn.execute('INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)',
                    (observed_ms,'forex_observed_cycle',_json(dict(cycle,decision_id=int(did),signal_id=sid,
                        environment='demo',research_only=True,continuous_analysis_verified=False,source_coverage_verified=False))))
        del self._pending[did]
        return dict(decision_id=int(did),signal_id=sid,receipt_digest=receipt['receipt_digest'],
            approved=False,execution_allowed=False,purchase_allowed=False)
