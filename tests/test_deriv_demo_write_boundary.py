import asyncio
import threading
import pytest
from websockets.asyncio.client import ClientConnection
from websockets.client import ClientProtocol
from websockets.server import ServerProtocol
from websockets.protocol import OPEN,CLOSED
from websockets.uri import parse_uri
from engine.data.deriv_demo_write_boundary import StopWriteBoundary,WriteBoundaryError


class Wire(asyncio.Transport):
    def __init__(self):self.sent=[];self.closing=False
    def write(self,data):self.sent.append(data)
    def is_closing(self):return self.closing


def socket():
    protocol=ClientProtocol(parse_uri('ws://localhost.invalid/'),state=OPEN)
    ws=ClientConnection(protocol,ping_interval=None)
    ws.transport=Wire()
    return ws


def frames(ws):
    server=ServerProtocol(state=OPEN)
    for data in ws.transport.sent:server.receive_data(data)
    return server.events_received()


@pytest.mark.asyncio
async def test_actual_17_4_masked_text_bytes_after_unknown_before_drain():
    ws=socket();b=StopWriteBoundary();events=[]
    def unknown():
        assert ws.transport.sent==[];events.append('unknown');return True
    assert await b.write_once(ws=ws,text='local-proof',final_guard=lambda:True,persist_unknown=unknown)=='written_unreconciled'
    assert events==['unknown'] and len(ws.transport.sent)==1
    found=frames(ws);assert len(found)==1 and found[0].data==b'local-proof'
    with pytest.raises(WriteBoundaryError,match='one_shot'):
        await b.write_once(ws=ws,text='retry',final_guard=lambda:True,persist_unknown=unknown)
    assert len(ws.transport.sent)==1


@pytest.mark.asyncio
@pytest.mark.parametrize('when',['before','waiting','guard','unknown'])
async def test_stop_before_write_prevents_actual_frame(when):
    ws=socket();b=StopWriteBoundary();persist=[]
    def stop():b.stop(persist_stop=lambda:persist.append('stop'))
    def guard():
        if when=='guard':stop()
        return True
    def unknown():
        persist.append('unknown')
        if when=='unknown':stop()
        return True
    if when=='before':stop()
    if when=='waiting':
        barrier=asyncio.Event()
        async def queued():
            await barrier.wait()
            return await b.write_once(ws=ws,text='blocked',final_guard=guard,persist_unknown=unknown)
        task=asyncio.create_task(queued());await asyncio.sleep(0);stop();barrier.set()
        with pytest.raises(WriteBoundaryError,match='stopped'):await task
    else:
        with pytest.raises(WriteBoundaryError,match='stopped'):
            await b.write_once(ws=ws,text='blocked',final_guard=guard,persist_unknown=unknown)
    assert 'stop' in persist and ws.transport.sent==[]
    assert ('unknown' in persist)==(when=='unknown')


@pytest.mark.asyncio
async def test_stop_other_thread_acknowledged_only_after_write_linearizes():
    ws=socket();b=StopWriteBoundary();started=threading.Event();done=threading.Event();events=[]
    def stop_worker():
        started.set();b.stop(persist_stop=lambda:events.append(('stop',len(ws.transport.sent))));done.set()
    thread=threading.Thread(target=stop_worker)
    first=True
    def guard():
        nonlocal first
        if first:
            first=False;thread.start();assert started.wait(1)
            assert not done.wait(.02)
        return True
    await b.write_once(ws=ws,text='one',final_guard=guard,persist_unknown=lambda:True)
    thread.join(1);assert done.is_set() and events==[('stop',1)]
    with pytest.raises(WriteBoundaryError):
        await b.write_once(ws=ws,text='two',final_guard=lambda:True,persist_unknown=lambda:True)
    assert len(ws.transport.sent)==1


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['closed','closing','fragment','backlog','compression','guard_false','persist_false','persist_error','guard_changed'])
async def test_fail_closed_no_text_bytes(mode):
    ws=socket();b=StopWriteBoundary();unknown=[];calls=[]
    if mode=='closed':ws.protocol.state=CLOSED
    elif mode=='closing':ws.transport.closing=True
    elif mode=='fragment':ws.send_in_progress=asyncio.get_running_loop().create_future()
    elif mode=='backlog':ws.protocol.writes.append(b'old-frame')
    elif mode=='compression':ws.protocol.extensions=[object()]
    def guard():
        calls.append(1)
        return not (mode=='guard_false' or mode=='guard_changed' and len(calls)>1)
    def persist():
        unknown.append(1)
        if mode=='persist_error':raise OSError('simulated durability failure')
        return mode!='persist_false'
    with pytest.raises((WriteBoundaryError,OSError)):
        await b.write_once(ws=ws,text='never',final_guard=guard,persist_unknown=persist)
    assert ws.transport.sent==[]
    if mode in ('persist_false','persist_error','guard_changed'):
        with pytest.raises(WriteBoundaryError,match='one_shot'):
            await b.write_once(ws=ws,text='retry',final_guard=lambda:True,persist_unknown=lambda:True)


@pytest.mark.asyncio
async def test_cancel_during_drain_keeps_one_actual_frame_and_no_retry():
    ws=socket();ws.paused=True;b=StopWriteBoundary();unknown=[]
    task=asyncio.create_task(b.write_once(ws=ws,text='ambiguous',final_guard=lambda:True,persist_unknown=lambda:unknown.append(1) or True))
    await asyncio.sleep(0)
    assert len(ws.transport.sent)==1 and unknown==[1]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    with pytest.raises(WriteBoundaryError,match='one_shot'):
        await b.write_once(ws=ws,text='retry',final_guard=lambda:True,persist_unknown=lambda:True)
    assert len(ws.transport.sent)==1


@pytest.mark.asyncio
async def test_transport_failure_after_unknown_is_not_retried():
    ws=socket();b=StopWriteBoundary();attempts=[]
    def fail(data):attempts.append(data);raise OSError('uncertain wire')
    ws.transport.write=fail
    with pytest.raises(OSError):await b.write_once(ws=ws,text='one',final_guard=lambda:True,persist_unknown=lambda:True)
    with pytest.raises(WriteBoundaryError,match='one_shot'):
        await b.write_once(ws=ws,text='retry',final_guard=lambda:True,persist_unknown=lambda:True)
    assert len(attempts)==1


@pytest.mark.asyncio
async def test_unknown_library_version_refused(monkeypatch):
    import websockets
    ws=socket();monkeypatch.setattr(websockets,'__version__','unknown')
    with pytest.raises(WriteBoundaryError,match='unsupported_transport'):
        await StopWriteBoundary().write_once(ws=ws,text='never',final_guard=lambda:True,persist_unknown=lambda:True)
    assert ws.transport.sent==[]


@pytest.mark.asyncio
async def test_failed_stop_persistence_still_latches_local_stop():
    ws=socket();b=StopWriteBoundary()
    def fail():raise OSError('stop disk failure')
    with pytest.raises(OSError):b.stop(persist_stop=fail)
    with pytest.raises(WriteBoundaryError,match='stopped'):
        await b.write_once(ws=ws,text='never',final_guard=lambda:True,persist_unknown=lambda:True)
    assert ws.transport.sent==[]


@pytest.mark.asyncio
async def test_async_guard_is_refused_without_running_body():
    ws=socket();ran=[]
    async def invalid():ran.append(1);return True
    with pytest.raises(WriteBoundaryError,match='awaitable_callback'):
        await StopWriteBoundary().write_once(ws=ws,text='never',final_guard=invalid,persist_unknown=lambda:True)
    assert ran==[] and ws.transport.sent==[]


@pytest.mark.asyncio
async def test_runner_recusa_websockets_fora_do_pino_antes_da_sessao(monkeypatch, capsys):
    import json
    import websockets
    import scripts.aceite_1_live_demo as runner

    def proibido(*args, **kwargs):
        raise AssertionError('startup nao deve abrir sessao ou consultar rede')

    monkeypatch.setattr(websockets, '__version__', '16.1.1')
    code = await runner.run(
        session_factory=proibido, llm_factory=proibido,
        calendar_factory=proibido, sleep=proibido,
        market_probe=proibido, argv=['--aceite1-live-demo'],
    )
    out = json.loads(capsys.readouterr().out)
    assert code != 0 and out['status'] == 'config_invalid'
    assert out['fields'] == ['websockets'] and out['orders_sent'] == 0
    assert '17.4' in out['error_diag']
