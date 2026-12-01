"""Explicitly approved finite public R_100 transport pilot, never run on import."""
import argparse
import asyncio
from datetime import datetime,timezone
import json
from pathlib import Path
import shutil
import time
import sys
from dataclasses import asdict

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from engine.data.current_public_stream import BoundedTickState,StreamStopped,tick_subscription_request
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
from engine.relay.resource_guard import resource_compat as resource


async def run_pilot(output, *, connector=None):
    if connector is None:
        from websockets.asyncio.client import connect
        connector=connect
    s=BoundedTickState();started=time.monotonic();deadline=started+600
    report={'started_at':datetime.now(timezone.utc).isoformat(),'endpoint':PUBLIC_OPTIONS_WS,
            'connections_attempted':1,'subscription_requests':0,'pings':0,'forget_attempts':0,
            'frames':0,'received_bytes':0,'ticks':0,'closed_candles':[],
            'source':'current_public_tick_aggregate','broker_settlement_verified':False}
    peak=0;last_tick=None;next_ping=started+30;ping_ids=set()
    try:
        async with asyncio.timeout(602):
            async with connector(PUBLIC_OPTIONS_WS,proxy=None,open_timeout=25,ping_interval=None,
                                 close_timeout=2,compression=None,max_size=65536,max_queue=4) as ws:
                report['connected_at']=datetime.now(timezone.utc).isoformat()
                await ws.send(json.dumps(tick_subscription_request()));report['subscription_requests']=1
                first_deadline=time.monotonic()+25
                try:
                    while True:
                        now=time.monotonic()
                        peak=max(peak,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
                        if peak>=256*1024:raise StreamStopped('rss_limit')
                        if shutil.disk_usage(output.parent).free<256*1024*1024:raise StreamStopped('disk_free_guard')
                        if now>=deadline:report['stop_reason']='pilot_duration_complete';break
                        if last_tick is not None and now-last_tick>=10:raise StreamStopped('no_tick_10s')
                        if last_tick is None and now>=first_deadline:raise StreamStopped('first_tick_timeout')
                        if report['frames']>=2000:raise StreamStopped('frame_limit')
                        if now>=next_ping:
                            if report['pings']>=20:raise StreamStopped('ping_limit')
                            pid=100+report['pings'];ping_ids.add(pid)
                            await ws.send(json.dumps({'ping':1,'req_id':pid}));report['pings']+=1
                            next_ping+=30
                        timeout=min(deadline,next_ping,(last_tick+10 if last_tick is not None else first_deadline))-time.monotonic()
                        try:raw=await asyncio.wait_for(ws.recv(),timeout=max(.001,timeout))
                        except TimeoutError:continue
                        report['frames']+=1
                        size=len(raw.encode() if isinstance(raw,str) else raw)
                        report['received_bytes']+=size
                        if size>65536 or report['received_bytes']>5*1024*1024:raise StreamStopped('byte_limit')
                        try:r=json.loads(raw)
                        except (ValueError,UnicodeError,RecursionError):raise StreamStopped('invalid_json')
                        if not isinstance(r,dict) or r.get('error') is not None:
                            if isinstance(r,dict) and isinstance(r.get('error'),dict):
                                code=r['error'].get('code')
                                if isinstance(code,str):report['api_error_code']=code[:128]
                            raise StreamStopped('api_error_or_shape')
                        if r.get('msg_type')=='ping':
                            pid=r.get('req_id')
                            if type(pid) is not int or pid not in ping_ids or r.get('ping')!='pong':raise StreamStopped('invalid_ping_response')
                            ping_ids.remove(pid);continue
                        received=time.time();mono=time.monotonic()
                        candle=s.ingest(raw,received_epoch=received,monotonic_now=mono)
                        if report['ticks']==0:
                            report['first_tick_at']=datetime.now(timezone.utc).isoformat()
                            report['tick_fields']=sorted(r['tick']);report['response_fields']=sorted(r)
                            report['first_tick']={k:r['tick'][k] for k in ('epoch','symbol','quote')}
                        report['ticks']+=1;last_tick=mono
                        if candle:report['closed_candles'].append(asdict(candle))
                finally:
                    if s.subscription_id is not None:
                        report['forget_attempts']=1
                        try:
                            async with asyncio.timeout(2):
                                await ws.send(json.dumps({'forget':s.subscription_id,'req_id':900}))
                                # At most bounded drain; do not process more market data.
                                for _ in range(128):
                                    ack=json.loads(await ws.recv())
                                    if isinstance(ack,dict) and ack.get('req_id')==900:
                                        report['forget_ack']=ack.get('forget')==1 and not ack.get('error');break
                        except Exception as e:report['forget_error']=type(e).__name__
    except StreamStopped as e:report['stop_reason']=str(e)
    except Exception as e:
        report['stop_reason']='transport_failure';report['error_class']=type(e).__name__
        report['http_status']=getattr(getattr(e,'response',None),'status_code',None)
    report.update(ended_at=datetime.now(timezone.utc).isoformat(),elapsed_seconds=round(time.monotonic()-started,3),
                  rss_peak_kib=max(peak,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
                  tick_ring_count=len(s.ticks),closed_ring_count=len(s.closed),last_tick_epoch=s.last_epoch,
                  open_candle_not_flushed=True,active=False)
    encoded=json.dumps(report,indent=2)
    if len(encoded.encode())>5*1024*1024:raise RuntimeError('report_size_limit')
    output.write_text(encoded+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute-approved-ten-minute-r100-pilot',action='store_true');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not a.execute_approved_ten_minute_r100_pilot:p.error('explicit approved pilot flag required')
    if not a.output.parent.is_dir() or a.output.exists():p.error('output must be new in an existing directory')
    result=asyncio.run(run_pilot(a.output))
    print(json.dumps({k:v for k,v in result.items() if k!='closed_candles'}))
