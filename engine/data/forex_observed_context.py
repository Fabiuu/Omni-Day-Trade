"""Explicit NO_BUY packet source composition, no transport or source grant.

Reuses ObservedForexFeed and existing indicator calculations. Never fills news,
Monte Carlo payout, account identity, market status or prep15min by inference.
"""
from copy import deepcopy
import inspect
import json
from engine.data.forex_observed_feed import ObservedForexFeed

INDICATOR_ROLES=('analyst_technical','analyst_volatility','favor','contra','multiround_debate','risk_debate')


class ObservedIndicatorContext:
    def __init__(self,base_provider,*,feeds,utc_clock,monotonic):
        if not all(callable(f) for f in (base_provider,utc_clock,monotonic)):
            raise ValueError('explicit_observed_context_providers_required')
        if (type(feeds) is not dict or not feeds or set(feeds)-{'frxEURUSD','frxGBPUSD','frxUSDJPY'}
                or any(type(f) is not ObservedForexFeed for f in feeds.values())):
            raise ValueError('owned_observed_feeds_required')
        self.base=base_provider;self.feeds=dict(feeds);self.utc=utc_clock;self.mono=monotonic

    async def __call__(self,symbol):
        original=self.base(symbol)
        original=await original if inspect.isawaitable(original) else original
        if original is None:return None
        if type(original) is not dict or symbol not in self.feeds:
            raise ValueError('observed_context_pair_unavailable')
        scope=original.get('trusted_scope',{})
        candidate=original.get('candidate')
        if (scope.get('environment')!='demo' or scope.get('symbol')!=symbol or scope.get('duration_s')!=900
                or getattr(getattr(candidate,'signal',None),'symbol',None)!=symbol
                or getattr(candidate,'duration_s',None)!=900):
            raise ValueError('observed_demo_context_scope_required')
        contexts=deepcopy(original.get('contexts'))
        timing=deepcopy(original.get('timing'))
        if type(contexts) is not dict or type(timing) is not dict or set(timing)!={'next_entry_ms','candle_asof_ms'}:
            raise ValueError('observed_packet_context_and_timing_required')
        # Snapshot AFTER awaited base/source refreshes. Fail, do not reuse a stale
        # caller context when feed/indicator calculations cannot be observed.
        receipt=self.feeds[symbol].indicators(now_epoch=self.utc(),now_mono=self.mono())
        data=json.loads(receipt.canonical_json)
        if data['symbol']!=symbol:raise ValueError('observed_feed_symbol_mismatch')
        for role in INDICATOR_ROLES:
            ctx=contexts.setdefault(role,{})
            if type(ctx) is not dict:raise ValueError('observed_role_context_required')
            ctx.pop('observed_indicator_receipt',None)
            ctx['indicators']=deepcopy(data['indicators'])
            if role=='analyst_volatility':ctx.update(close=data['close'],regime=data['regime'])
        # Full input lineage is stored once, never sent to an LLM by source_keys.
        contexts['analyst_technical']['observed_indicator_receipt']=dict(
            canonical_json=receipt.canonical_json,digest=receipt.digest)
        timing['candle_asof_ms']=data['parent_feed_receipt']['candle_close_ms']
        return dict(original,contexts=contexts,timing=timing)



def audit_observed_indicators(contexts,*,symbol,now_ms,now_mono):
    """Local shape/hash/freshness/value binding only, never source authentication."""
    import hashlib
    import math
    base=dict(status='unavailable',reason='observed_indicator_receipt_missing',
        research_only=True,source_authenticity_verified=False,account_identity_verified=False,
        execution_allowed=False,purchase_allowed=False)
    try:
        wrapped=contexts['analyst_technical']['observed_indicator_receipt']
        raw=wrapped['canonical_json']
        if type(raw) is not str or len(raw.encode())>65536:raise ValueError('receipt_bound')
        if hashlib.sha256(raw.encode()).hexdigest()!=wrapped['digest']:raise ValueError('receipt_digest')
        data=json.loads(raw);parent=data['parent_feed_receipt']
        canonical=json.dumps(parent,sort_keys=True,separators=(',',':'),allow_nan=False)
        if hashlib.sha256(canonical.encode()).hexdigest()!=data['parent_feed_digest']:raise ValueError('parent_digest')
        if (data['symbol']!=symbol or parent['symbol']!=symbol or data['research_only'] is not True
                or data['execution_allowed'] is not False or data['purchase_allowed'] is not False
                or parent['research_only'] is not True or parent['source_authenticity_verified'] is not False
                or parent['account_identity_verified'] is not False):raise ValueError('research_scope')
        if type(now_ms) is not int or type(now_mono) not in (int,float) or not math.isfinite(now_mono):raise ValueError('clock')
        for stamp in (data,parent,parent['candle_receipt'],parent['tick_receipt']):
            ms=stamp.get('received_ms',stamp.get('checked_ms'))
            mono=stamp.get('received_mono',stamp.get('checked_mono'))
            if type(ms) is not int or type(mono) not in (int,float) or not math.isfinite(mono):raise ValueError('clock_shape')
            if not 0<=now_ms-ms<=60000 or not 0<=now_mono-mono<=60:raise ValueError('stale')
        if not 0<=now_ms-parent['candle_close_ms']<=60000:raise ValueError('stale_candle')
        for role in INDICATOR_ROLES:
            if contexts[role]['indicators']!=data['indicators']:raise ValueError('role_input_changed')
        if (contexts['analyst_volatility']['close']!=data['close']
                or contexts['analyst_volatility']['regime']!=data['regime']):raise ValueError('volatility_input_changed')
        return dict(base,status='observed_research_input_bound',reason=None,
            indicator_digest=wrapped['digest'],parent_feed_digest=data['parent_feed_digest'],
            candle_close_ms=parent['candle_close_ms'],checked_ms=now_ms,
            original_indicator_receipt=wrapped)
    except (ValueError,KeyError,TypeError,OverflowError):
        return dict(base,reason='observed_indicator_binding_invalid_or_stale')
