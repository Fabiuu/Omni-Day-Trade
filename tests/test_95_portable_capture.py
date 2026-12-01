import asyncio
import csv
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
import pytest
from engine.relay import public_capture as capture
from engine.relay.resource_guard import Sample
from engine.models import Candle

ROOT=Path(__file__).resolve().parents[1]

def item(**changes):
    result=dict(epoch=1800000000,open='100.25',high=102,low=99.0,close='1.01e2');result.update(changes);return result

@pytest.mark.parametrize('value',[True,False,1800000000.5,'1800000000',None,float('nan')])
def test_epoch_not_silently_coerced(value):
    with pytest.raises(capture.ValidationError):capture.parse_wire_candle(item(epoch=value),'R_100',60)

@pytest.mark.parametrize('value',[True,False,None,[],{},float('nan'),float('inf'),'NaN','Infinity','0x12','1_000',' 123','1e1000','x'*65,10**1000])
def test_invalid_price_rejected(value):
    with pytest.raises(capture.ValidationError):capture.parse_wire_candle(item(open=value),'R_100',60)

def test_explicit_decimal_string_supported():
    candle=capture.parse_wire_candle(item(),'R_100',60)
    assert candle.open==100.25 and candle.close==101

@pytest.mark.parametrize('value',[True,False,1.5,'60',61,240,0,-1])
def test_granularity_strict(value):
    with pytest.raises(capture.ValidationError):capture.validate_granularity(value)

@pytest.mark.parametrize('value',[True,1.5,'100',0,5001])
def test_count_strict(value):
    with pytest.raises(capture.ValidationError):capture.validate_count(value)

@pytest.mark.parametrize('timeout',[True,float('nan'),float('inf'),61,0,-1])
def test_timeout_rejected_before_guard(timeout):
    with pytest.raises(capture.ValidationError):capture.run_public_capture(timeout_s=timeout)

class WS:
    def __init__(self,page):self.page=page;self.sent=[];self.closed=False
    async def __aenter__(self):return self
    async def __aexit__(self,*args):self.closed=True
    async def send(self,message):self.sent.append(json.loads(message))
    async def recv(self):
        if len(self.sent)==1:return json.dumps({'msg_type':'ping','ping':'pong'})
        return json.dumps({'msg_type':'candles','req_id':1,'candles':self.page})

@pytest.mark.parametrize('page',[[item(),item()],[item(epoch=1800000060),item()],[item(epoch=1800000000.9)],[item(open=True)]])
def test_wire_invalid_not_repaired(page):
    ws=WS(page)
    with patch('websockets.connect',return_value=ws):
        with pytest.raises(capture.ValidationError):asyncio.run(capture._collect_candles_raw(capture.CaptureConfig(count=2)))
    assert ws.closed
    assert [set(x) for x in ws.sent]==[{'ping'},{'ticks_history','adjust_start_time','count','end','granularity','style','req_id'}]

def test_wire_one_connection_one_history_request():
    ws=WS([item()])
    with patch('websockets.connect',return_value=ws) as connect:
        candles,provenance=asyncio.run(capture._collect_candles_raw(capture.CaptureConfig(count=5)))
    assert len(candles)==1 and connect.call_count==1 and len(ws.sent)==2 and ws.closed

class Backend:
    def lower_priority(self):pass
    def sample(self):return Sample(100,0.)

def test_offline_diagnostic_space_paths_and_output(monkeypatch):
    spec=importlib.util.spec_from_file_location('offline95',ROOT/'portable/offline_check.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr('websockets.connect',lambda *a,**k:pytest.fail('offline must never open network'))
    module.run(backend=Backend())

def test_cli_help_without_pythonpath_from_space_folder(tmp_path):
    folder=tmp_path/'folder with spaces';folder.mkdir()
    shutil.copytree(ROOT/'engine',folder/'engine',ignore=shutil.ignore_patterns('__pycache__'))
    (folder/'scripts').mkdir();shutil.copyfile(ROOT/'scripts/capture_deriv_public.py',folder/'scripts/capture_deriv_public.py')
    env=dict(os.environ);env.pop('PYTHONPATH',None)
    result=subprocess.run([sys.executable,str(folder/'scripts/capture_deriv_public.py'),'--help'],cwd=tmp_path,env=env,text=True,capture_output=True,timeout=10)
    assert result.returncode==0 and 'R_100' in result.stdout

def test_csv_atomic_error_preserves_previous(tmp_path,monkeypatch):
    path=tmp_path/'candles.db';csv_path=path.with_suffix('.csv');csv_path.write_bytes(b'previous')
    candle=Candle('R_100',60,1800000000,100.,101.,99.,100.5)
    monkeypatch.setattr(capture.os,'replace',lambda *args:(_ for _ in ()).throw(OSError('disk test')))
    with pytest.raises(OSError):capture._save_csv([candle],path)
    assert csv_path.read_bytes()==b'previous'
    assert not list(tmp_path.glob('*.tmp'))

def test_output_symlink_rejected_before_network(tmp_path,monkeypatch):
    base=tmp_path/'data'/'readonly_deriv';base.mkdir(parents=True)
    monkeypatch.setattr(capture,'DATA_ROOT',base)
    target=tmp_path/'outside';target.write_text('unchanged')
    (base/'candles_R_100_60s.db').symlink_to(target)
    monkeypatch.setattr('websockets.connect',lambda *args,**kwargs:pytest.fail('network called'))
    with pytest.raises(capture.PathError):capture.run_public_capture(data_root=base,backend=Backend())
    assert target.read_text()=='unchanged'


def test_offline_diagnostic_closes_sqlite_before_temp_cleanup(monkeypatch):
    from contextlib import contextmanager
    import tempfile
    spec=importlib.util.spec_from_file_location('offline95_close',ROOT/'portable/offline_check.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    real_connect=sqlite3.connect
    real_tempdir=tempfile.TemporaryDirectory
    opened=[]
    def tracked_connect(*args,**kwargs):
        conn=real_connect(*args,**kwargs);opened.append(conn);return conn
    @contextmanager
    def windows_like_tempdir(*args,**kwargs):
        with real_tempdir(*args,**kwargs) as folder:
            try:
                yield folder
            finally:
                assert opened, 'test must observe SQLite connections'
                for conn in opened:
                    with pytest.raises(sqlite3.ProgrammingError,match='closed'):
                        conn.execute('SELECT 1')
    monkeypatch.setattr(module.sqlite3,'connect',tracked_connect)
    monkeypatch.setattr(module.tempfile,'TemporaryDirectory',windows_like_tempdir)
    monkeypatch.setattr('websockets.connect',lambda *a,**k:pytest.fail('offline must never open network'))
    original_collect,original_root=capture._collect_candles_raw,capture.DATA_ROOT
    module.run(backend=Backend())
    assert capture._collect_candles_raw is original_collect
    assert capture.DATA_ROOT==original_root
