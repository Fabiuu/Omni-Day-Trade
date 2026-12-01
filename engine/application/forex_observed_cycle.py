"""Persistent NO_BUY cycle observations. No host hook or execution eligibility.

Session identity is an explicit local monotonic epoch supplied by the owner.
A new owner/session cannot recover elapsed monotonic time from UTC alone.
900s only means elapsed since first recorded collection, not continuous source
coverage, ongoing analysis, model quality, account identity or permission.
"""
from contextlib import contextmanager
import hashlib,json,math


def _json(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def _id(value):return type(value) is str and 1<=len(value)<=128 and value.isascii() and all(c.isalnum() or c in '._:-' for c in value)


@contextmanager
def _tx(conn):
    if conn.in_transaction:raise ValueError('cycle_idle_connection_required')
    conn.execute('BEGIN IMMEDIATE')
    try:yield;conn.commit()
    except BaseException:conn.rollback();raise


class ObservedCycleJournal:
    def __init__(self,conn,*,session_id):
        if not _id(session_id):raise ValueError('explicit_monotonic_session_required')
        self.conn=conn;self.session=session_id
        with _tx(conn):
            conn.execute('CREATE TABLE IF NOT EXISTS forex_observed_cycles (cycle_id TEXT PRIMARY KEY, identity TEXT NOT NULL UNIQUE, session_id TEXT NOT NULL, first_ms INTEGER NOT NULL, first_mono REAL NOT NULL, last_ms INTEGER NOT NULL, last_mono REAL NOT NULL)')
            conn.execute('CREATE TABLE IF NOT EXISTS forex_observed_cycle_receipts (cycle_id TEXT NOT NULL, decision_id INTEGER NOT NULL, signal_id INTEGER NOT NULL, observed_ms INTEGER NOT NULL, observed_mono REAL NOT NULL, collection_digest TEXT NOT NULL, PRIMARY KEY(cycle_id,decision_id))')

    def _clock(self,ms,mono):
        if type(ms) is not int or not 0<ms<=2**53 or type(mono) not in (int,float) or not math.isfinite(mono) or mono<0:
            raise ValueError('cycle_observation_clocks_required')

    def begin(self,*,symbol,entry_ms,config_version,now_ms,now_mono):
        self._clock(now_ms,now_mono)
        if symbol not in ('frxEURUSD','frxGBPUSD','frxUSDJPY') or type(entry_ms) is not int or not now_ms<entry_ms<=2**53 or not _id(config_version):
            raise ValueError('cycle_demo_pair_future_entry_config_required')
        identity=_json(dict(symbol=symbol,entry_ms=entry_ms,config_version=config_version,environment='demo',duration_s=900))
        key=hashlib.sha256(identity.encode()).hexdigest()
        with _tx(self.conn):
            row=self.conn.execute('SELECT identity,session_id,first_ms,first_mono,last_ms,last_mono FROM forex_observed_cycles WHERE cycle_id=?',(key,)).fetchone()
            if row is None:
                self.conn.execute('INSERT INTO forex_observed_cycles VALUES(?,?,?,?,?,?,?)',(key,identity,self.session,now_ms,now_mono,now_ms,now_mono))
            else:
                if row[0]!=identity or row[1]!=self.session:raise ValueError('cycle_session_unverifiable')
                if now_ms<row[4] or now_mono<row[5]:raise ValueError('cycle_clock_regressed')
                self.conn.execute('UPDATE forex_observed_cycles SET last_ms=?,last_mono=? WHERE cycle_id=?',(now_ms,now_mono,key))
        return key

    def append_collection(self,*,cycle_id,decision_id,signal_id,collection_digest,now_ms,now_mono):
        self._clock(now_ms,now_mono)
        if (not _id(cycle_id) or any(type(v) is not int or v<=0 for v in (decision_id,signal_id))
                or type(collection_digest) is not str or len(collection_digest)!=64
                or any(c not in '0123456789abcdef' for c in collection_digest)):
            raise ValueError('cycle_exact_collection_reference_required')
        with _tx(self.conn):
            row=self.conn.execute('SELECT identity,session_id,last_ms,last_mono FROM forex_observed_cycles WHERE cycle_id=?',(cycle_id,)).fetchone()
            if row is None or row[1]!=self.session:raise ValueError('cycle_session_unverifiable')
            if now_ms<row[2] or now_mono<row[3]:raise ValueError('cycle_clock_regressed')
            if now_ms>=json.loads(row[0])['entry_ms']:raise ValueError('cycle_collection_after_entry')
            # Verify the original persisted NO_BUY receipt and exact decision IDs,
            # rather than accepting a caller's arbitrary digest as collection proof.
            matches=self.conn.execute("SELECT payload FROM journal WHERE kind='forex_observed_collection' AND json_extract(payload,'$.receipt_digest')=? LIMIT 2",(collection_digest,)).fetchall()
            found=[]
            for payload, in matches:
                data=json.loads(payload);digest=data.pop('receipt_digest',None)
                if digest!=collection_digest:continue
                if hashlib.sha256(_json(data).encode()).hexdigest()!=digest:raise ValueError('cycle_receipt_digest_changed')
                scope=data.get('scope',{});timing=data.get('timing',{})
                if (scope.get('decision_id')!=str(decision_id) or scope.get('signal_id')!=str(signal_id)
                        or scope.get('symbol')!=json.loads(row[0])['symbol'] or scope.get('environment')!='demo'
                        or scope.get('config_version')!=json.loads(row[0])['config_version']
                        or timing.get('next_entry_ms')!=json.loads(row[0])['entry_ms']
                        or data.get('observed_ms')!=now_ms or data.get('checked_mono')!=now_mono
                        or data.get('execution_allowed') is not False or data.get('purchase_allowed') is not False):
                    raise ValueError('cycle_receipt_scope_mismatch')
                found.append(data)
            if len(found)!=1:raise ValueError('cycle_exact_persisted_receipt_required')
            decision=self.conn.execute('SELECT signal_id,approved,duration_s FROM decisions WHERE id=?',(decision_id,)).fetchone()
            if decision is None or tuple(decision)!=(signal_id,0,900):raise ValueError('cycle_no_buy_decision_required')
            expected=(signal_id,now_ms,now_mono,collection_digest)
            old=self.conn.execute('SELECT signal_id,observed_ms,observed_mono,collection_digest FROM forex_observed_cycle_receipts WHERE cycle_id=? AND decision_id=?',(cycle_id,decision_id)).fetchone()
            if old is not None and tuple(old)!=expected:raise ValueError('cycle_collection_conflict')
            if old is None:self.conn.execute('INSERT INTO forex_observed_cycle_receipts VALUES(?,?,?,?,?,?)',(cycle_id,decision_id,*expected))
            self.conn.execute('UPDATE forex_observed_cycles SET last_ms=?,last_mono=? WHERE cycle_id=?',(now_ms,now_mono,cycle_id))

    def evaluate(self,*,cycle_id,now_ms,now_mono):
        self._clock(now_ms,now_mono)
        base=dict(status='unverifiable',elapsed_observed_900s=False,continuous_analysis_verified=False,
            source_coverage_verified=False,account_identity_verified=False,research_only=True,
            execution_allowed=False,purchase_allowed=False)
        with _tx(self.conn):
            row=self.conn.execute('SELECT identity,session_id,last_ms,last_mono FROM forex_observed_cycles WHERE cycle_id=?',(cycle_id,)).fetchone()
            if row is None or row[1]!=self.session:return dict(base,reason='cycle_session_unverifiable')
            if now_ms<row[2] or now_mono<row[3]:raise ValueError('cycle_clock_regressed')
            first=self.conn.execute('SELECT observed_ms,observed_mono FROM forex_observed_cycle_receipts WHERE cycle_id=? ORDER BY observed_mono,decision_id LIMIT 1',(cycle_id,)).fetchone()
            self.conn.execute('UPDATE forex_observed_cycles SET last_ms=?,last_mono=? WHERE cycle_id=?',(now_ms,now_mono,cycle_id))
            if first is None:return dict(base,reason='no_observed_collection')
            elapsed_ms=now_ms-first[0];elapsed_mono=now_mono-first[1]
            mature=elapsed_ms>=900000 and elapsed_mono>=900
            return dict(base,status='elapsed_observed' if mature else 'warming',reason=None,
                elapsed_observed_900s=mature,elapsed_ms=elapsed_ms,elapsed_mono_s=elapsed_mono,
                entry_elapsed=now_ms>=json.loads(row[0])['entry_ms'])
