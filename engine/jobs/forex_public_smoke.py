"""Bounded tokenless public smoke. Caller supplies transport. Never an order host."""
import asyncio,json,math,os,time
from datetime import datetime,timezone
from types import SimpleNamespace
from engine.jobs.forex_demo_host import run_forex_demo,checked,MAJORS_PAIRS,_validate_code_hash
# Smoke limitado segue nos 3 majors de proposito (timeline/orcamento
# dimensionados pra 3); o host aceita os 25 via pairs=PAIRS (issue 8).
PAIRS = MAJORS_PAIRS
from engine.data.forex_public_feed import ForexPublicFeed,time_request as public_time_request
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
from engine.relay.resource_guard import ResourceGuard,Sample,resource_compat as resource
from engine.agents.team import build_team
from engine.agents.llm import FakeLlmClient
from engine.signals.indicators import compute_indicators

def _timeline_event_limit(duration_s: int) -> int:
    """Calculate maximum timeline events for a given smoke duration.

    Legacy 1200s: fixed 300 events.
    Long window: bounded by 3 events/pair/min (refresh_requested, refresh_received, minute_snapshot)
    + 20 decision_snapshot/pair max cycles + 60 startup/safety margin.
    """
    if type(duration_s) is not int or duration_s < 900 or duration_s > 2100:
        raise ValueError('duration_s must be int 900..2100')
    if duration_s == 1200:
        return 300
    # 3 pairs * (3 events/min * ceil(duration_s/60) + 20 max decisions) + 60 safety
    import math
    minutes = math.ceil(duration_s / 60) + 1  # +1 for initial minute
    return 3 * (3 * minutes + 20) + 60


class LinuxBackend:
    def lower_priority(self):os.nice(5)
    def sample(self):return Sample(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,time.process_time())

async def run_smoke(root,*,connector,duration_s=1200,settlement_margin_s=300,monotonic=time.monotonic,utc=time.time,sleep=asyncio.sleep,backend=None,agent_timeout_s=10,code_hash: str | None = None):
    # Validate duration and margin
    if type(duration_s) is not int or duration_s <= 0:
        raise ValueError('duration_s must be positive int')
    if type(settlement_margin_s) is not int or settlement_margin_s <= 0 or settlement_margin_s > 300:
        raise ValueError('settlement_margin_s must be positive int <= 300')
    # Allow 1200 (legacy) OR duration >= 1800 + margin and <= 2100
    if duration_s != 1200 and not (1800 + settlement_margin_s <= duration_s <= 2100):
        raise ValueError('smoke window requires expiry + positive margin: duration_s must be 1200 or >= 1800+margin and <= 2100')
    if type(agent_timeout_s) not in (int,float) or not 0<agent_timeout_s<=10:raise ValueError('agent timeout')
    # Validate code_hash before any side effects (log files, network) - reuse host validation
    code_hash = _validate_code_hash(code_hash)
    timeline_limit = _timeline_event_limit(duration_s)
    root=checked(root);logpath=checked(root/'agent-latency.jsonl')
    if logpath.exists():raise ValueError('fresh smoke log required')
    if not root.is_dir():raise ValueError('dedicated existing root required')
    marketpath=checked(root/'market-events.jsonl')
    if marketpath.exists():raise ValueError('fresh market log required')
    client=FakeLlmClient(json.dumps(dict(direction='CALL',confidence=.5,rationale='public smoke fake model')))
    agents=build_team(client,'fake',profile='forex_v1',directional_enabled=True,memory_enabled=False)
    feeds={s:ForexPublicFeed(s, history_count=100, duration_s=duration_s) for s in PAIRS};stats=dict(requests=0,responses=0,ticks=0,candles=0,orders=0,simulation=True,metrics=[],feed_latency_s=[],pairs={s:dict(ticks=0,candles=0)for s in PAIRS});pending={}
    stats['timeline']=[]
    last_refresh_received={}
    start=monotonic();startutc=utc();first_entry=math.floor((startutc+900)/60)*60;tasks=[];trips=[];phase=['initial']
    guard=ResourceGuard(trips.append,backend=backend or LinuxBackend(),clock=monotonic)
    if not guard.start():raise RuntimeError('resource_guard:'+str(guard.reason))
    fd_agent=os.open(logpath,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    fd_market=os.open(marketpath,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd_agent,'w') as log, os.fdopen(fd_market,'w',encoding='utf-8') as market:
        decision_wait_ms=[None]
        for agent in agents:
            if not hasattr(agent,'analyze_direction'):continue
            original=agent.analyze_direction
            async def measured(*a,_fn=original,_name=agent.name,**kw):
                began=monotonic();status='error'
                started_utc=utc()
                try:
                    result=await asyncio.wait_for(_fn(*a,**kw),agent_timeout_s);status=result['status'];return result
                except asyncio.TimeoutError:
                    status='timeout';return dict(status='unavailable',direction=None,confidence=None,rationale='',reason_code='timeout')
                finally:
                    decision_ms=(monotonic()-began)*1000
                    wait_cycle_ms=decision_wait_ms[0]
                    log.write(json.dumps(dict(ts=datetime.fromtimestamp(utc(),timezone.utc).isoformat(),agent=_name,phase=phase[0],latency_s=monotonic()-began,status=status,source='fake_llm',execution_allowed=False,started_utc=started_utc,finished_utc=utc(),decision_ms=decision_ms,wait_cycle_ms=wait_cycle_ms))+'\n');log.flush()
            agent.analyze_direction=measured
        try:
            async with connector(PUBLIC_OPTIONS_WS) as ws:
                def log_event(kind,symbol,**extra):
                    if len(stats['timeline'])>=timeline_limit:raise RuntimeError(f'timeline_limit: {timeline_limit} events for {duration_s}s')
                    wait_cycle_ms=extra.pop('wait_cycle_ms',None)
                    decision_ms=extra.pop('decision_ms',None)
                    # Derive last_closed_candle_epoch from feed batch
                    feed=feeds.get(symbol)
                    last_closed_candle_epoch=None
                    if feed and feed.batch and feed.batch.closed:
                        last_closed_candle_epoch=feed.batch.closed[-1].epoch
                    # Determine skip_reason and decision_attempted
                    skip_reason=None
                    decision_attempted=None
                    if kind=='minute_snapshot':
                        decision_attempted=False
                        status_val=extra.get('status')
                        if status_val!='available':
                            skip_reason='snapshot_incomplete'
                    elif kind=='decision_snapshot':
                        decision_attempted=True
                        # Check metrics for this symbol to determine skip_reason
                        for m in reversed(stats['metrics']):
                            if m.get('symbol')==symbol:
                                if m.get('status')!='available':
                                    skip_reason='snapshot_incomplete'
                                elif not m.get('indicators_available',False):
                                    skip_reason='indicators_unavailable'
                                break
                    event=dict(kind=kind,symbol=symbol,utc_epoch=utc(),last_closed_candle_epoch=last_closed_candle_epoch,skip_reason=skip_reason,wait_cycle_ms=wait_cycle_ms,decision_ms=decision_ms,**extra)
                    if decision_attempted is not None:
                        event['decision_attempted']=decision_attempted
                    stats['timeline'].append(event)
                    market.write(json.dumps(event)+'\n')
                    market.flush()
                async def send(request):
                    # Exact allowlist, no generic order payload can pass this closure.
                    allowed=any(request in f.requests() or request==f.forget_request() or request==public_time_request() for f in feeds.values())
                    if not allowed or type(request) is not dict:raise ValueError('public request refused')
                    if 'ticks_history'in request:
                        pending[request['ticks_history']]=monotonic()
                        log_event('refresh_requested',request['ticks_history'],utc_minute=int(utc()//60),count=request.get('count',2),pending=True)
                    await asyncio.wait_for(ws.send(json.dumps(request)),10);stats['requests']+=1
                async def reader():
                    while True:
                        raw=await asyncio.wait_for(ws.recv(),10)
                        if type(raw) not in (str,bytes) or len(raw)>65536:raise ValueError('frame size')
                        data=json.loads(raw)
                        if type(data) is not dict or data.get('error') is not None:raise ValueError('public API error')
                        kind=data.get('msg_type')
                        if kind=='time':
                            # Referencia de relogio do servidor: vale para todos
                            # os feeds (mesmo relogio local, mesma conexao).
                            for f in feeds.values():f.ingest_time(raw,received_epoch=utc())
                            continue
                        symbol=data.get('tick',{}).get('symbol') if kind=='tick' else data.get('echo_req',{}).get('ticks_history')
                        if symbol not in feeds:raise ValueError('public symbol')
                        if kind=='tick':feeds[symbol].ingest_tick(raw,received_epoch=utc(),monotonic_now=monotonic());stats['ticks']+=1
                        elif kind=='candles':
                            feeds[symbol].ingest_candles(data,datetime.fromtimestamp(utc(),timezone.utc));stats['candles']+=1
                            last_refresh_received[symbol]=utc()
                            batch=feeds[symbol].batch
                            closed=batch.closed if batch else ()
                            last_closed_epoch=closed[-1].epoch+60 if closed else None
                            closed_count=len(closed)
                            log_event('refresh_received',symbol,last_closed_close_epoch=last_closed_epoch,closed_count=closed_count,pending=False,refresh_received_utc=last_refresh_received[symbol])
                        else:raise ValueError('public response type')
                        if kind=='candles':
                            stats['feed_latency_s'].append(dict(symbol=symbol,latency_s=monotonic()-pending.pop(symbol,monotonic())))
                        stats['pairs'][symbol]['ticks' if kind=='tick' else 'candles']+=1
                        stats['responses']+=1
                async def poller():
                    lastutc=utc();next_ts=math.floor(lastutc/60)*60+2
                    if next_ts<=lastutc:next_ts+=60
                    last_sample_minute=-1
                    while True:
                        await sleep(max(.001,min(1,next_ts-utc())))
                        if not guard.check_once():raise RuntimeError('resource_guard:'+str(guard.reason))
                        currentutc=utc()
                        if not math.isfinite(currentutc) or currentutc<lastutc:raise ValueError('clock_reversed')
                        lastutc=currentutc
                        # Stop sampling before deadline to avoid feed snapshot at deadline
                        if monotonic()-start >= duration_s:
                            break
                        current_minute=int(currentutc//60)
                        if current_minute!=last_sample_minute:
                            last_sample_minute=current_minute
                            for symbol,f in feeds.items():
                                view=f.snapshot(currentutc,monotonic());batch=view['candle_batch']
                                log_event('minute_snapshot',symbol,status=view['snapshot_status'],candle_close_epoch=batch.closed[-1].epoch+60 if batch and batch.closed else None,candle_age_s=view['candle_age_s'],tick_age_s=view['tick_age_s'],pending=symbol in pending)
                        if currentutc>=next_ts:
                            await send(public_time_request())
                            for symbol,f in feeds.items():
                                if symbol not in pending:await send(f.requests()[0])
                            next_ts=math.floor(currentutc/60)*60+62
                def healthy():
                    if trips:raise RuntimeError('resource_guard:'+str(trips[-1]))
                    for t in tasks:
                        if t.done():t.result();raise RuntimeError('public task ended')
                async def wait_until(target):
                    while monotonic()-start<target:
                        healthy();await sleep(min(.25,max(.001,target-(monotonic()-start))))
                    healthy()
                # Handshake time VALIDADO antes das assinaturas (delta v2):
                # so o `time` foi pedido; qualquer outro frame = violacao.
                await send(public_time_request())
                time_ok=False
                time_deadline=monotonic()+10
                while not time_ok and monotonic()<time_deadline:
                    try:raw=await asyncio.wait_for(ws.recv(),max(0.1,time_deadline-monotonic()))
                    except asyncio.TimeoutError:break
                    try:data=json.loads(raw)
                    except ValueError:continue
                    if type(data) is not dict:continue
                    if data.get('msg_type')=='time' and data.get('req_id')==4:
                        for f in feeds.values():f.ingest_time(raw,received_epoch=utc())
                        time_ok=True;continue
                    if data.get('msg_type') not in ('trading_times','active_symbols'):
                        raise ValueError('handshake_unexpected_frame:'+str(data.get('msg_type')))
                if not time_ok:raise ValueError('server_time_handshake')
                for f in feeds.values():
                    for request in f.requests():await send(request)
                tasks.extend((asyncio.create_task(reader()),asyncio.create_task(poller())))
                # Compute first entry (minute-aligned) and FINAL offset (30s before entry)
                first_entry = (int(startutc + 900) // 60) * 60
                final_offset = first_entry - startutc - 30  # ~810-870, always 30s before entry
                if duration_s == 1200:
                    schedule = list((0,180,360,540,720,840,900,1080,1199))
                    schedule[5] = final_offset
                else:
                    # Long window: base schedule + post-expiry cycles
                    first_expiry = first_entry + 900
                    post_expiry_1 = first_expiry - startutc + 30   # 30s after expiry
                    post_expiry_2 = duration_s - 1                  # near end
                    schedule = list((0,180,360,540,720,840,900,1080,1199,1260,1440,1620, post_expiry_1, post_expiry_2))
                    schedule[5] = final_offset
                    # Filter to valid range and deduplicate
                    schedule = sorted(set(s for s in schedule if 0 <= s < duration_s))
                    if len(schedule) > 20:
                        schedule = schedule[:20]  # bounded cycles
                schedule.sort()
                calls=[0]
                async def provider(symbol):
                    n=calls[0]//3;await wait_until(schedule[n])
                    if n==0:
                        deadline=start+30
                        while feeds[symbol].snapshot(utc(),monotonic())['snapshot_status']!='available' and monotonic()<deadline:healthy();await sleep(.25)
                    now=utc();elapsed=monotonic()-start;view=feeds[symbol].snapshot(now,monotonic())
                    decision_wait_ms[0]=max(0,(now-last_refresh_received[symbol])*1000) if last_refresh_received.get(symbol) else None
                    phase[0]='final' if n==5 else 'prep';calls[0]+=1
                    candle=view['candle_batch'].closed[-1] if view['candle_batch'] and view['candle_batch'].closed else None
                    asof=(candle.epoch+60)*1000 if candle else int(now*1000)-61000
                    closed=view['candle_batch'].closed if view['candle_batch'] else ()
                    indicators={}
                    short_indicators={}
                    if view['snapshot_status']=='available' and len(closed)>=2:
                        last,prev=closed[-1],closed[-2]
                        if last.close>0 and prev.close>0:
                            values=dict(last_close=last.close,return_1m=last.close/prev.close-1,
                                        range_1m=last.high-last.low,body_1m=last.close-last.open)
                            if all(math.isfinite(v) for v in values.values()):short_indicators=values
                    full_indicators={}
                    if view['snapshot_status']=='available' and len(closed)>=50:
                        try:
                            full_indicators=compute_indicators(list(closed))
                            if not all(math.isfinite(v) for v in full_indicators.values()):
                                full_indicators={}
                        except (ValueError,KeyError,TypeError,ZeroDivisionError):
                            full_indicators={}
                    indicators={**short_indicators,**full_indicators} if full_indicators else {}
                    stats['metrics'].append(dict(symbol=symbol,elapsed_s=elapsed,tick_age_s=view['tick_age_s'],candle_age_s=view['candle_age_s'],status=view['snapshot_status'],phase=phase[0],closed_count=len(closed),indicators_available=bool(full_indicators),snapshot_utc_epoch=now,closed_epoch=candle.epoch+60 if candle else None,refresh_pending=symbol in pending,decision_id=f'smoke-{calls[0]}',refresh_received_utc=last_refresh_received.get(symbol)))
                    contexts={a.name:{'indicators':dict(indicators)} for a in agents
                        if hasattr(a,'source_keys') and 'indicators' in a.source_keys} if indicators else {}
                    scope=dict(broker='deriv',asset_class='forex',product='options',contract_family='rise_fall',environment='demo',symbol=symbol,duration_s=900,decision_id=f'smoke-{calls[0]}',signal_id=f'smoke-{calls[0]}',horizon_id=f'h{n}',evidence_asof_ms=int(now*1000),weight_version='fixed1',config_version='public_smoke_v1',memory_version='off')
                    log_event('decision_snapshot',symbol,decision_id=f'smoke-{calls[0]}',scope_id=f'smoke-{calls[0]}',refresh_received_utc=last_refresh_received.get(symbol),wait_cycle_ms=decision_wait_ms[0])
                    return dict(candidate=SimpleNamespace(signal=SimpleNamespace(symbol=symbol),duration_s=900),trusted_scope=scope,eligible_symbols=frozenset([symbol]),contexts=contexts,**({'candle_shadow_evidence':{'candles':[{'symbol':symbol,'epoch':c.epoch,'close':str(c.close)} for c in closed]}} if view['snapshot_status']=='available' else {}),timing=dict(next_entry_ms=int((first_entry if now<first_entry else first_entry+900)*1000),candle_asof_ms=asof))
                report=await run_forex_demo(root,agents=agents,packet_provider=provider,max_cycles=len(schedule),clock=lambda:datetime.fromtimestamp(utc(),timezone.utc),monotonic=monotonic,code_hash=code_hash,pairs=PAIRS)
                await wait_until(duration_s)
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True);tasks.clear()
                for feed in feeds.values():
                    if feed.forget_request():await send(feed.forget_request())
                stats.update(elapsed_s=monotonic()-start,fake_llm_calls=len(client.calls),host=report,
                window_duration_s=duration_s,window_settlement_margin_s=settlement_margin_s,
                window_first_entry_epoch=first_entry,window_first_expiry_epoch=first_entry+900,
                timeline_event_limit=timeline_limit)
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True);guard.stop()
    return stats
