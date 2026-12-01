import importlib.util
from pathlib import Path
import socket
import os
import pytest

spec=importlib.util.spec_from_file_location('reopen_launcher',Path(__file__).resolve().parents[1]/'portable/forex_display_launcher.py')
launcher=importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


@pytest.mark.skipif(os.name=='nt',reason='POSIX TIME_WAIT check only')
def test_posix_reuse_does_not_allow_bind_over_live_listener():
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind(('127.0.0.1',0));listener.listen()
        port=listener.getsockname()[1]
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            with pytest.raises(OSError):probe.bind(('127.0.0.1',port))


@pytest.mark.skipif(os.name=='nt',reason='POSIX TIME_WAIT check only')
def test_posix_reuse_allows_immediate_bind_after_own_server_shutdown():
    listener=socket.socket();listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1]
    client=socket.socket();client.connect(('127.0.0.1',port));server,_=listener.accept()
    server.shutdown(socket.SHUT_WR)
    assert client.recv(1)==b''
    server.close();client.close();listener.close()
    with socket.socket() as strict:
        with pytest.raises(OSError):strict.bind(('127.0.0.1',port))
    with socket.socket() as reuse:
        reuse.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        reuse.bind(('127.0.0.1',port))


@pytest.mark.skipif(os.name=='nt',reason='POSIX reuse branch only')
def test_launcher_reuses_before_probe_and_keeps_busy_port_refusal(tmp_path,monkeypatch):
    monkeypatch.setattr(launcher,'__file__',str(tmp_path/'iniciar_painel.py'))
    python=tmp_path/'.venv/bin/python';python.parent.mkdir(parents=True);python.touch()
    build=tmp_path/'web/.next/BUILD_ID';build.parent.mkdir(parents=True);build.touch()
    monkeypatch.setattr(launcher.shutil,'which',lambda _: '/fixture/node')
    events=[]
    class Socket:
        def setsockopt(self,*args):events.append(('reuse',args))
        def bind(self,address):
            events.append(('bind',address));raise OSError('live listener')
        def close(self):events.append(('close',))
    monkeypatch.setattr(launcher.socket,'socket',Socket)
    def forbidden(*args,**kwargs):raise AssertionError('no process should start')
    monkeypatch.setattr(launcher.subprocess,'Popen',forbidden)
    assert launcher.main()==1
    assert [e[0] for e in events]==['reuse','bind','close']
