"""Local five-pair USD PROXY input observer, NO_BUY and no network provider.

Input shape is a local snapshot, NOT a broker API contract. Source/provider
selection remains pending. Full original basket/weights use usd_proxy_context.
"""
from collections import deque
from dataclasses import dataclass
import hashlib
import json
from engine.data.usd_proxy import FRX_PAIRS,usd_proxy_context,_validate_prices,_is_finite_number


def _canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)

def _hash(value):return hashlib.sha256(_canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class ObservedUsdReceipt:
    canonical_json:str
    digest:str
    execution_allowed:bool=False
    purchase_allowed:bool=False


class ObservedUsdProxy:
    def __init__(self,*,utc_clock,monotonic,max_age_s=120):
        if not callable(utc_clock) or not callable(monotonic):raise ValueError('explicit_usd_observer_clocks_required')
        if not _is_finite_number(max_age_s) or not 0<max_age_s<=120:raise ValueError('bounded_usd_age_required')
        self.utc=utc_clock;self.mono=monotonic;self.max_age=max_age_s
        self._rows=deque(maxlen=2);self._last=None;self._stopped=None

    def _fail(self,reason):
        self._stopped=reason
        raise ValueError(reason)

    def _clocks(self,utc,mono):
        if self._stopped is not None:raise ValueError(self._stopped)
        if not _is_finite_number(utc) or not _is_finite_number(mono) or utc<=0 or mono<0:
            self._fail('usd_observer_clock_invalid')
        if self._last is not None and (utc<self._last[0] or mono<self._last[1]):self._fail('usd_observer_clock_regressed')
        self._last=(utc,mono)

    def ingest(self,prices,*,received_epoch,received_mono):
        self._clocks(received_epoch,received_mono)
        if (type(prices) is not dict or set(prices)!=set(FRX_PAIRS)
                or any(type(p) is not dict or set(p)!={'epoch','close'} for p in prices.values())):
            self._fail('usd_exact_five_pair_snapshot_required')
        checked=_validate_prices(prices,'observed')
        if checked is None:self._fail('usd_synchronized_positive_prices_required')
        epoch,_=checked
        if not 0<epoch<=received_epoch or received_epoch-epoch>self.max_age:self._fail('usd_source_stale_or_future')
        if self._rows and epoch<=next(iter(self._rows[-1]['prices'].values()))['epoch']:
            self._fail('usd_duplicate_or_out_of_order')
        raw=_canonical(prices)
        self._rows.append(dict(prices=json.loads(raw),input_digest=hashlib.sha256(raw.encode()).hexdigest(),
            received_ms=int(received_epoch*1000),received_mono=received_mono))

    def snapshot(self):
        utc=self.utc();mono=self.mono();self._clocks(utc,mono)
        if len(self._rows)!=2:raise ValueError('usd_two_observed_snapshots_required')
        rows=list(self._rows)
        for row in rows:
            epoch=next(iter(row['prices'].values()))['epoch']
            if (not 0<=utc*1000-row['received_ms']<=self.max_age*1000
                    or not 0<=mono-row['received_mono']<=self.max_age
                    or not 0<=utc-epoch<=self.max_age):raise ValueError('usd_observed_input_stale')
            if _hash(row['prices'])!=row['input_digest']:self._fail('usd_observed_input_changed')
        result=usd_proxy_context(rows[0]['prices'],rows[1]['prices'])
        if result is None:self._fail('usd_proxy_unavailable')
        payload=dict(usd_context=result,snapshots=rows,checked_ms=int(utc*1000),checked_mono=mono,
            max_age_s=self.max_age,source_provider='pending_selection',input_format='local_five_pair_snapshot',
            research_only=True,source_authenticity_verified=False,account_identity_verified=False,
            execution_allowed=False,purchase_allowed=False)
        raw=_canonical(payload)
        return ObservedUsdReceipt(raw,hashlib.sha256(raw.encode()).hexdigest())

    def __call__(self):
        receipt=self.snapshot();result=json.loads(receipt.canonical_json)['usd_context']
        return dict(result,observed_usd_receipt=dict(canonical_json=receipt.canonical_json,digest=receipt.digest))


def audit_observed_usd(context,*,now_ms,now_mono):
    """Post-collection local shape/value/time binding, not source authentication."""
    base=dict(status='unavailable',reason='usd_observed_input_missing_or_invalid',research_only=True,
        source_provider='pending_selection',source_authenticity_verified=False,account_identity_verified=False,
        execution_allowed=False,purchase_allowed=False)
    try:
        wrapped=context['observed_usd_receipt'];raw=wrapped['canonical_json']
        if type(raw) is not str or len(raw.encode())>16384:raise ValueError('receipt_bound')
        if hashlib.sha256(raw.encode()).hexdigest()!=wrapped['digest']:raise ValueError('receipt_digest')
        data=json.loads(raw);age=data['max_age_s'];rows=data['snapshots']
        if (type(now_ms) is not int or not _is_finite_number(now_mono) or not _is_finite_number(age)
                or not 0<age<=120 or type(rows) is not list or len(rows)!=2
                or data['research_only'] is not True or data['source_authenticity_verified'] is not False
                or data['account_identity_verified'] is not False or data['execution_allowed'] is not False
                or data['purchase_allowed'] is not False or data['source_provider']!='pending_selection'
                or data['input_format']!='local_five_pair_snapshot'):raise ValueError('research_scope')
        for row in rows:
            prices=row['prices'];received=row['received_ms'];mono=row['received_mono']
            if (type(prices) is not dict or set(prices)!=set(FRX_PAIRS) or type(received) is not int
                    or not _is_finite_number(mono) or not 0<=mono<=data['checked_mono']<=now_mono
                    or not 0<=now_mono-mono<=age
                    or not received<=data['checked_ms']<=now_ms or not 0<=now_ms-received<=age*1000
                    or _hash(prices)!=row['input_digest']):raise ValueError('input_changed_or_stale')
            checked=_validate_prices(prices,'observed')
            if checked is None or not 0<checked[0]*1000<=received or not 0<=now_ms-checked[0]*1000<=age*1000:
                raise ValueError('prices_stale_or_invalid')
        computed=usd_proxy_context(rows[0]['prices'],rows[1]['prices'])
        actual={k:v for k,v in context.items() if k!='observed_usd_receipt'}
        if computed is None or actual!=computed or data['usd_context']!=computed:raise ValueError('derived_context_changed')
        return dict(base,status='observed_research_usd_bound',reason=None,usd_context=computed,
            usd_digest=wrapped['digest'],original_usd_receipt=wrapped)
    except (ValueError,KeyError,TypeError,OverflowError,AttributeError,IndexError):return base
