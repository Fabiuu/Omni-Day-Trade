"""Closed child for one public catalog request. Not enabled by tests/CI.
Only standalone stdlib+websockets. No account, config, engine or secret inputs.
"""
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import stat
import sys
import time

VERSION='PERSONAL_FOREX_PUBLIC_CATALOG_PROCESS_V1'
_STAGE=['control']
ENDPOINT='wss://api.derivws.com/trading/v1/options/ws/public'
REQUEST='{"active_symbols":"full","req_id":1}'
CAP=262144


class ChildError(RuntimeError): pass


def _fail(): raise ChildError('CATALOG_CHILD_FAILED')


def _int(x,minimum=0): return type(x) is int and minimum<=x<=2**53


def _pairs(pairs):
    out={}
    for key,value in pairs:
        if key in out: _fail()
        out[key]=value
    return out


def _constant(value): _fail()


def _read(path,cap):
    before=path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_size>cap: _fail()
    fd=os.open(str(path),os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
    try:
        after=os.fstat(fd)
        if ((before.st_dev,before.st_ino,before.st_size)!=(after.st_dev,after.st_ino,after.st_size)
                or not stat.S_ISREG(after.st_mode) or after.st_nlink!=1): _fail()
        raw=os.read(fd,cap+1)
        if len(raw)>cap or len(raw)!=after.st_size: _fail()
    finally:os.close(fd)
    return raw


def _control(path,cap):
    raw=_read(path,cap)
    depth=0;inside=escaped=False
    for char in raw.decode('utf8'):
        if inside:
            if escaped:escaped=False
            elif char=='\\':escaped=True
            elif char=='"':inside=False
        elif char=='"':inside=True
        elif char in '[{':
            depth+=1
            if depth>4:_fail()
        elif char in ']}':depth-=1
    return json.loads(raw,object_pairs_hook=_pairs,parse_constant=_constant)


def _shape(value,fields):
    if type(value) is not dict or set(value)!=set(fields.split()): _fail()


def _publish(path,raw,cap):
    if type(raw) is not bytes or not 1<=len(raw)<=cap:_fail()
    part=path.with_suffix('.part')
    fd=os.open(str(part),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(raw)
    if path.exists() or path.is_symlink():_fail()
    os.rename(part,path)


def _json_bytes(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def _us():return time.monotonic_ns()//1000


def _connector_type():
    from websockets.asyncio.client import connect
    from websockets.exceptions import SecurityError
    class NoRedirectConnect(connect):
        def process_redirect(self,exc):
            return SecurityError('CATALOG_REDIRECT_REJECTED')
    return NoRedirectConnect


async def _receive(deadline,stop_check,*,_connect=None,_endpoint=ENDPOINT):
    # Imports inside the isolated child only, after environment fragment bound is set.
    import ssl
    factory=_connector_type() if _connect is None else _connect
    logger=logging.Logger('catalog-child-disabled',level=logging.CRITICAL+1)
    logger.addHandler(logging.NullHandler());logger.propagate=False;logger.disabled=True
    remaining=(deadline-_us())/1000000
    if remaining<=0:_fail()
    connection=None
    try:
        async with asyncio.timeout(remaining):
            connection=await factory(_endpoint,proxy=None,compression=None,ping_interval=None,ping_timeout=None,
                additional_headers=None,origin=None,subprotocols=None,user_agent_header=None,
                max_size=CAP,max_queue=(2,1),write_limit=4096,open_timeout=min(5,remaining),
                close_timeout=min(1,remaining),ssl=ssl.create_default_context(),logger=logger)
            if stop_check():_fail()
            await connection.send(REQUEST)
            message=await connection.recv()
            if type(message) is not str:_fail()
            raw=message.encode('utf8')
            if not 1<=len(raw)<=CAP or stop_check():_fail()
            received=_us();utc=time.time_ns()//1000000
            if received>deadline:_fail()
            await connection.close()
            await connection.wait_closed()
            # Payload in hand is not a close proof: require both close frames.
            if connection.protocol.close_rcvd is None or connection.protocol.close_sent is None:_fail()
            if stop_check() or _us()>deadline:_fail()
            return raw,received,utc
    except BaseException:
        if connection is not None:
            # Local abort isn't remote cancellation or a successful close proof.
            connection.transport.abort()
        raise


async def _fetch_or_stop(deadline,stop_check,*,_fetch=_receive):
    task=asyncio.create_task(_fetch(deadline,stop_check))
    try:
        while not task.done():
            if stop_check() or _us()>=deadline:
                task.cancel()
                _fail()
            await asyncio.sleep(.025)
        return await task
    finally:
        if not task.done():task.cancel()
        # A stuck executor/cancel cleanup can hold asyncio.run; parent is backstop.
        await asyncio.gather(task,return_exceptions=True)


def run(root):
    _STAGE[0]='control'
    context=_control(root/'parent-session.json',512)
    _shape(context,'version session epoch')
    if (context['version']!=VERSION or any(type(context[k]) is not str or len(context[k])!=32
            or set(context[k])-set('0123456789abcdef') for k in ('session','epoch'))):_fail()
    # Verify module load and fragment configuration before READY, no network.
    _STAGE[0]='env'
    import websockets
    from websockets.asyncio.messages import MAX_FRAGMENTS
    if websockets.__version__!='17.4' or MAX_FRAGMENTS!=64:_fail()
    from websockets.asyncio.client import connect
    if not hasattr(connect,'process_redirect'):_fail()
    stop_path=root/'parent-stop.json'
    def stopped():
        if not stop_path.exists():return False
        value=_control(stop_path,256);_shape(value,'version session reason')
        if value['version']!=VERSION or value['session']!=context['session'] or value['reason'] not in ('SIGINT','SIGTERM','DEADLINE','ERROR'):_fail()
        return True
    _STAGE[0]='ready'
    ready=_us()
    _publish(root/'child-ready.json',_json_bytes(dict(context,child_us=ready)),512)
    end=time.monotonic()+3
    go_path=root/'parent-go.json'
    while not go_path.exists():
        if stopped() or time.monotonic()>=end:_fail()
        time.sleep(.025)
    go=_control(go_path,512);_shape(go,'version session epoch start_us deadline_us')
    if (go['version']!=VERSION or go['session']!=context['session'] or go['epoch']!=context['epoch']
            or not _int(go['start_us']) or not _int(go['deadline_us'])
            or go['deadline_us']-go['start_us']!=10000000
            or not ready<=go['start_us']<=_us()<go['deadline_us'] or stopped()):_fail()
    _STAGE[0]='fetch'
    raw,received,utc=asyncio.run(_fetch_or_stop(go['deadline_us'],stopped))
    if stopped() or _us()>go['deadline_us']:_fail()
    _STAGE[0]='publish'
    _publish(root/'catalog-response.bin',raw,CAP)
    result=dict(context,code='OK',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
        received_us=received,receipt_utc_ms=utc,closed_confirmed=True)
    _publish(root/'child-result.json',_json_bytes(result),1024)
    return 0


def _publish_error(root,stage,caught):
    # Diagnosability without secrets: exception class name and stage only.
    try:
        name=type(caught).__name__
        if not 1<=len(name)<=64:_fail()
        _publish(root/'child-error.json',_json_bytes(dict(
            version=VERSION,stage=stage,error_class=name)),256)
    except BaseException:pass


def main(argv=None):
    args=sys.argv[1:] if argv is None else argv
    try:
        if len(args)!=1 or not Path(args[0]).is_absolute():return 3
        root=Path(args[0])
        try:
            return run(root)
        except BaseException as caught:
            _publish_error(root,_STAGE[0],caught)
            return 3
    except BaseException:
        return 3


if __name__=='__main__':raise SystemExit(main())
