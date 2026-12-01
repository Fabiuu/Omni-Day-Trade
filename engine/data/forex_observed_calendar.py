"""Local calendar ingress receipt, NO_BUY. Uses FF runtime refresh/cache rules.

A hash binds local content, not server authorship. No new fetch scheduler,
source permission, account identity or SourceStamp for execution is created.
"""
from dataclasses import dataclass
import hashlib
import json
from engine.data.ff_calendar import FFCalendarRuntime,FF_CALENDAR_URL,MAX_PAYLOAD_BYTES,parse_ff_calendar,_number


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


@dataclass(frozen=True)
class ObservedCalendarReceipt:
    canonical_json:str
    digest:str
    execution_allowed:bool=False
    purchase_allowed:bool=False


class ObservedCalendar:
    def __init__(self,http_client,*,ttl_s,timeout_s,clock,utc_clock):
        self._http=http_client;self._mono=clock;self._utc=utc_clock
        self._receipt=None
        self._ttl=min(_number(ttl_s),86400)
        owner=self
        class Http:
            async def get(self,url):
                if url!=FF_CALENDAR_URL:raise ValueError('calendar_endpoint_required')
                response=await owner._http.get(url)
                response.raise_for_status()
                text=response.text
                mono=_number(owner._mono());utc=_number(owner._utc())
                parsed=parse_ff_calendar(text,utc)
                if parsed is not None:
                    raw=text.encode() if type(text) is str else text
                    if type(raw) is not bytes or len(raw)>MAX_PAYLOAD_BYTES:raise ValueError('calendar_payload_bound')
                    owner._receipt=dict(received_ms=int(utc*1000),received_mono=mono,
                        raw_response_digest=hashlib.sha256(raw).hexdigest(),events=parsed)
                return response
        self.runtime=FFCalendarRuntime(Http(),ttl_s=ttl_s,timeout_s=timeout_s,clock=clock,utc_clock=utc_clock)

    async def refresh(self):
        await self.runtime.refresh()
        return self.snapshot()

    def snapshot(self):
        events=self.runtime.get();receipt=self._receipt
        if receipt is None or events!=receipt['events']:raise ValueError('observed_calendar_unavailable')
        now=_number(self._utc());mono=_number(self._mono());now_ms=int(now*1000)
        if (not 0<=now_ms-receipt['received_ms']<self._ttl*1000
                or not 0<=mono-receipt['received_mono']<self._ttl):
            raise ValueError('observed_calendar_stale')
        payload=dict(source_url=FF_CALENDAR_URL,received_ms=receipt['received_ms'],
            received_mono=receipt['received_mono'],raw_response_digest=receipt['raw_response_digest'],
            events=events,events_digest=hashlib.sha256(_canonical(events).encode()).hexdigest(),
            cache_ttl_s=self._ttl,valid_until_ms=receipt['received_ms']+int(self._ttl*1000),
            checked_ms=now_ms,checked_mono=mono,research_only=True,
            source_authenticity_verified=False,account_identity_verified=False,
            execution_allowed=False,purchase_allowed=False)
        raw=_canonical(payload)
        return ObservedCalendarReceipt(raw,hashlib.sha256(raw.encode()).hexdigest())


class ObservedCalendarContext:
    """Explicit packet wrapper, pair with this owner's runtime in role provider."""
    def __init__(self,base_provider,*,calendar):
        if not callable(base_provider) or type(calendar) is not ObservedCalendar:
            raise ValueError('explicit_observed_calendar_required')
        self.base=base_provider;self.calendar=calendar

    async def __call__(self,symbol):
        import inspect
        from copy import deepcopy
        original=self.base(symbol)
        original=await original if inspect.isawaitable(original) else original
        if original is None:return None
        if type(original) is not dict:raise ValueError('observed_calendar_packet_required')
        scope=original.get('trusted_scope',{})
        if (symbol not in ('frxEURUSD','frxGBPUSD','frxUSDJPY') or scope.get('environment')!='demo'
                or scope.get('symbol')!=symbol or scope.get('duration_s')!=900):
            raise ValueError('observed_calendar_demo_scope_required')
        contexts=deepcopy(original.get('contexts'))
        if type(contexts) is not dict or type(contexts.setdefault('entry_timer',{})) is not dict:
            raise ValueError('observed_calendar_context_required')
        receipt=await self.calendar.refresh()
        if len(receipt.canonical_json.encode())>131072:raise ValueError('observed_calendar_capture_size')
        contexts['entry_timer']['observed_calendar_receipt']=dict(canonical_json=receipt.canonical_json,digest=receipt.digest)
        return dict(original,contexts=contexts)


def audit_observed_calendar(context,*,role_inputs,symbol,now_ms,now_mono):
    """Recheck local receipt/events after collection. No direction or grant."""
    from engine.data.ff_calendar import high_impact_window
    base=dict(status='unavailable',reason='observed_calendar_missing_or_invalid',research_only=True,
        source_authenticity_verified=False,account_identity_verified=False,
        execution_allowed=False,purchase_allowed=False)
    try:
        wrapped=context['observed_calendar_receipt'];raw=wrapped['canonical_json']
        if type(raw) is not str or len(raw.encode())>131072:raise ValueError('receipt_bound')
        if hashlib.sha256(raw.encode()).hexdigest()!=wrapped['digest']:raise ValueError('receipt_digest')
        data=json.loads(raw);now=_number(now_mono)
        if (type(now_ms) is not int or data['source_url']!=FF_CALENDAR_URL or data['research_only'] is not True
                or data['source_authenticity_verified'] is not False or data['account_identity_verified'] is not False
                or data['execution_allowed'] is not False or data['purchase_allowed'] is not False):raise ValueError('research_scope')
        ttl=_number(data['cache_ttl_s']);received=_number(data['received_mono']);checked=_number(data['checked_mono'])
        if (not 3600<=ttl<=86400 or type(data['received_ms']) is not int or type(data['checked_ms']) is not int
                or data['valid_until_ms']!=data['received_ms']+int(ttl*1000)
                or not data['received_ms']<=data['checked_ms']<=now_ms<data['valid_until_ms']
                or not 0<=received<=checked<=now or not now-received<ttl):raise ValueError('stale_receipt')
        events=data['events']
        if hashlib.sha256(_canonical(events).encode()).hexdigest()!=data['events_digest']:raise ValueError('event_digest')
        if type(role_inputs) is not dict or role_inputs.get('events')!=events:raise ValueError('role_events_changed')
        if any(event.get('source')!='forex_factory' for event in events):raise ValueError('stale_cache')
        window=high_impact_window(events,symbol,now_ms/1000,before_min=15,after_min=30)
        if window is None:raise ValueError('invalid_or_old_week_events')
        return dict(base,status='observed_research_calendar_bound',reason=None,
            calendar_digest=wrapped['digest'],received_ms=data['received_ms'],valid_until_ms=data['valid_until_ms'],
            high_impact_window=window,original_calendar_receipt=wrapped)
    except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
        return base
