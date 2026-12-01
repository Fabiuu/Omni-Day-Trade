"""Actual factory/config/recorder/SQLite/reconnect tests; only transport is fake."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import types
import unittest
from unittest.mock import patch
import websockets
from engine.coletor import forcar_escopo_publico
from engine.config import get_settings
from engine.collector_work import _build_recorder
from engine.data.deriv_client import PublicDerivClient, PUBLIC_OPTIONS_WS, PublicEndpointBlocked
from engine.data.tick_recorder import TickRecorder
from engine.deriv import reconexao
from test_public_candidate import Socket

class Integration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ,{},clear=True);self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(get_settings.cache_clear)
        get_settings.cache_clear()
    async def test_hostile_environment_and_dotenv_actual_factory(self):
        old = os.getcwd();self.addCleanup(os.chdir,old)
        os.chdir(self.tmp.name)
        Path('.env').write_text('DERIV_API_TOKEN=hostile\nDERIV_WS_URL=wss://evil.invalid\nDERIV_SYMBOLS=frxEURUSD\nDATABASE_PATH=wrong.db\n')
        os.environ.update(DERIV_API_TOKEN='hostile', DERIV_SYMBOLS='BAD', DERIV_WS_URL='wss://evil.invalid')
        forcar_escopo_publico(self.tmp.name)
        settings = get_settings()
        self.assertEqual(settings.deriv_api_token,'')
        self.assertEqual(settings.deriv_ws_url,PUBLIC_OPTIONS_WS)
        self.assertEqual(settings.symbols,['R_100'])
        recorder = _build_recorder()
        self.assertIsInstance(recorder.client,PublicDerivClient)
        self.assertEqual(recorder.symbols,['R_100'])
        self.assertEqual(recorder.client.token,'')
        self.assertEqual(recorder.db_path,str(Path(self.tmp.name)/'coletor.db'))
    async def test_live_stream_one_connection_one_subscribe_and_sqlite(self):
        s = Socket(); urls=[]
        async def send(message):
            r=json.loads(message);s.sent.append(r)
            s.incoming.put_nowait({'req_id':r['req_id']})
            for n in range(25):
                s.incoming.put_nowait({'req_id':r['req_id'],'echo_req':r,'subscription':{'id':'test-sub'},'msg_type':'tick','tick':{'symbol':'R_100','epoch':1700000000+n,'quote':123.45+n/100,'pip_size':2.0}})
        s.send=send
        async def connect(url, **kwargs): urls.append(url);return s
        dbpath=str(Path(self.tmp.name)/'stream.db')
        with patch.object(websockets,'connect',connect):
            recorder=TickRecorder(PublicDerivClient(),dbpath,['R_100'])
            self.assertEqual(await asyncio.wait_for(recorder.run_once(max_ticks=25),1),25)
        self.assertEqual(urls,[PUBLIC_OPTIONS_WS])
        self.assertEqual(len(s.sent),1)
        self.assertEqual(s.sent[0]['ticks'],'R_100')
        self.assertEqual(s.sent[0]['subscribe'],1)
        self.assertEqual(s.state.name,'CLOSED')
        with closing(sqlite3.connect(dbpath)) as conn:
            self.assertEqual(conn.execute('select count(*) from ticks').fetchone()[0],25)
    async def test_public_http_403_429_520_no_retry_actual_recorder(self):
        for status in (403,429,520):
            urls=[];sleeps=[]
            async def connect(url, **kwargs):
                urls.append(url)
                exc=RuntimeError('HTTP block')
                exc.response=types.SimpleNamespace(status_code=status)
                raise exc
            async def sleep(delay): sleeps.append(delay)
            recorder=TickRecorder(PublicDerivClient(),str(Path(self.tmp.name)/f'blocked-{status}.db'),['R_100'])
            with patch.object(websockets,'connect',connect),patch.object(reconexao.asyncio,'sleep',sleep):
                with self.assertRaises(PublicEndpointBlocked):
                    await recorder.run_forever()
            self.assertEqual(len(urls),1)
            self.assertEqual(sleeps,[])
    async def test_transient_errors_three_attempts_fixed_backoff(self):
        urls=[];sleeps=[]
        async def connect(url, **kwargs): urls.append(url);raise OSError('transient')
        async def sleep(delay): sleeps.append(delay)
        recorder=TickRecorder(PublicDerivClient(),str(Path(self.tmp.name)/'retry.db'),['R_100'])
        with patch.object(websockets,'connect',connect),patch.object(reconexao.asyncio,'sleep',sleep):
            with self.assertRaises(OSError): await recorder.run_forever()
        self.assertEqual(len(urls),3)
        self.assertEqual(sleeps,[5.0,10.0])
    async def test_legacy_factory_still_legacy(self):
        os.environ.update(DERIV_WS_URL='wss://legacy.invalid',DERIV_API_TOKEN='',DERIV_SYMBOLS='R_75',DATABASE_PATH=str(Path(self.tmp.name)/'legacy.db'))
        recorder=_build_recorder()
        self.assertNotIsInstance(recorder.client,PublicDerivClient)
        self.assertEqual(recorder.symbols,['R_75'])

if __name__=='__main__': unittest.main()
