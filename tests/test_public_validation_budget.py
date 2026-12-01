"""Negative payload + persisted public budget tests on actual source/SQLite."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch
import websockets
from engine.data.deriv_client import PublicDerivClient, DerivError
from engine.data.tick_recorder import TickRecorder, PUBLIC_COLLECTOR_KEY, PublicRetryBudgetError
from engine.deriv.reconexao import ReconnectState
from engine.storage import db
from test_public_candidate import Socket

class ValidationBudget(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dbpath=str(Path(self.tmp.name)/'test.db')
    def seed(self, value, namespace=PUBLIC_COLLECTOR_KEY, error=None):
        c=db.connect(self.dbpath)
        try:
            db.set_engine_state(c,namespace+'.attempts',value)
            if error is not None: db.set_engine_state(c,namespace+'.last_error',error)
        finally:c.close()
    async def test_explicit_transport_configuration(self):
        seen=[];s=Socket()
        async def connect(url,**kwargs):seen.append((url,kwargs));return s
        c=PublicDerivClient()
        with patch.object(websockets,'connect',connect):await c.connect()
        self.assertEqual(seen[0][1],dict(proxy=None,open_timeout=15,close_timeout=2,
            ping_interval=30,ping_timeout=20,compression=None,max_size=65536,max_queue=4))  # EMENDA f9q (decisão registrada): keepalive 30s/20s no feed publico
        await c.close()
    async def test_invalid_tick_fields_and_envelopes_never_reach_sqlite(self):
        badfields=[('epoch',True),('epoch',0),('epoch',-1),('epoch',1.0),
                   ('quote',float('nan')),('quote',float('inf')),('quote',0),('quote',True),
                   ('pip_size',-9),('pip_size',float('nan')),('pip_size',False),('symbol','R_75')]
        for field,value in badfields:
            with self.subTest(field=field,value=value):
                s=Socket()
                async def send(message):
                    r=json.loads(message)
                    t=dict(symbol='R_100',epoch=1700000000,quote=123.45,pip_size=2.0);t[field]=value
                    s.incoming.put_nowait(dict(msg_type='tick',req_id=r['req_id'],echo_req=r,
                        subscription={'id':'sub-test'},tick=t))
                s.send=send
                async def connect(url,**kwargs):return s
                rec=TickRecorder(PublicDerivClient(),self.dbpath,['R_100'])
                with patch.object(websockets,'connect',connect):
                    with self.assertRaises(DerivError):await asyncio.wait_for(rec.run_once(max_ticks=1),.5)
                c=db.connect(self.dbpath)
                try:self.assertEqual(c.execute('select count(*) from ticks').fetchone()[0],0)
                finally:c.close()
                self.assertEqual(s.state.name,'CLOSED')
    async def test_correlation_subscription_and_symbol_checks(self):
        request=dict(ticks='R_100',subscribe=1,req_id=1)
        good=dict(msg_type='tick',req_id=1,echo_req=request,subscription={'id':'test-sub'},
                  tick=dict(symbol='R_100',epoch=1700000000,quote=123.45,pip_size=2.0))
        for mutate in [lambda m:m.update(req_id=True),lambda m:m.update(req_id=2),
                       lambda m:m.update(echo_req={}),lambda m:m.update(subscription={}),
                       lambda m:m.update(subscription={'id':''})]:
            c=PublicDerivClient();c._public_requests[1]={1: (request,None)}
            message=copy.deepcopy(good);mutate(message)
            with self.assertRaises(DerivError):c._validate_public_tick(message,1)
        c=PublicDerivClient();c._public_requests[1]={1: (request,'original-sub')}
        with self.assertRaises(DerivError):c._validate_public_tick(good,1)
    async def test_tick_with_error_envelope_is_rejected_even_after_subscription(self):
        request=dict(ticks='R_100',subscribe=1,req_id=1)
        c=PublicDerivClient();c._public_requests[1]=(request,'test-sub')
        message=dict(msg_type='tick',req_id=1,echo_req=request,
                     subscription={'id':'test-sub'},error={'code':'x','message':'not copied'},
                     tick=dict(symbol='R_100',epoch=1700000000,quote=123.45,pip_size=2.0))
        with self.assertRaises(DerivError):c._validate_public_tick(message,1)
    async def test_exhausted_invalid_negative_state_opens_zero_connections(self):
        for raw in ['3','4','999','-1','bad','1.5',' 1','01','+1']:
            with self.subTest(raw=raw):
                self.seed(raw);calls=[]
                async def connect(url,**kw):calls.append(url);raise AssertionError('must not connect')
                rec=TickRecorder(PublicDerivClient(),self.dbpath,['R_100'])
                with patch.object(websockets,'connect',connect):
                    with self.assertRaises(PublicRetryBudgetError):await rec.run_forever()
                self.assertEqual(calls,[])
    async def test_persisted_budget_two_permits_only_one_and_repeat_zero(self):
        self.seed('2');calls=[]
        async def connect(url,**kw):calls.append(url);raise OSError('transient')
        with patch.object(websockets,'connect',connect):
            with self.assertRaises(OSError):await TickRecorder(PublicDerivClient(),self.dbpath,['R_100']).run_forever()
            with self.assertRaises(PublicRetryBudgetError):await TickRecorder(PublicDerivClient(),self.dbpath,['R_100']).run_forever()
        self.assertEqual(len(calls),1)
    async def test_legacy_budget_not_migrated_or_reset(self):
        self.seed('3',namespace='tick_recorder');self.seed('2');calls=[]
        async def connect(url,**kw):calls.append(url);raise OSError('transient')
        with patch.object(websockets,'connect',connect):
            with self.assertRaises(OSError):await TickRecorder(PublicDerivClient(),self.dbpath,['R_100']).run_forever()
        self.assertEqual(len(calls),1)
        c=db.connect(self.dbpath)
        try:self.assertEqual(db.get_engine_state(c,'tick_recorder.attempts'),'3')
        finally:c.close()
    async def test_attempt_reserved_before_connect_and_cancel_survives_restart(self):
        entered=asyncio.Event()
        async def connect(url,**kw):
            c=db.connect(self.dbpath)
            try:self.assertEqual(db.get_engine_state(c,PUBLIC_COLLECTOR_KEY+'.attempts'),'1')
            finally:c.close()
            entered.set();await asyncio.Event().wait()
        rec=TickRecorder(PublicDerivClient(),self.dbpath,['R_100'])
        with patch.object(websockets,'connect',connect):
            task=asyncio.create_task(rec.run_forever());await asyncio.wait_for(entered.wait(),.5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
        c=db.connect(self.dbpath)
        try:self.assertEqual(db.get_engine_state(c,PUBLIC_COLLECTOR_KEY+'.attempts'),'1')
        finally:c.close()
    async def test_persisted_http_block_never_reopens(self):
        self.seed('1',error='PublicEndpointBlocked: HTTP 403');calls=[]
        async def connect(url,**kw):calls.append(url);raise AssertionError('must not connect')
        with patch.object(websockets,'connect',connect):
            with self.assertRaises(PublicRetryBudgetError):await TickRecorder(PublicDerivClient(),self.dbpath,['R_100']).run_forever()
        self.assertEqual(calls,[])

if __name__=='__main__':unittest.main()
