"""Real websockets17.4 client/server on loopback only. No external endpoint."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import websockets
from engine.data.deriv_client import PublicDerivClient, PUBLIC_OPTIONS_WS, DerivError
from engine.data.tick_recorder import TickRecorder
from engine.storage import db

class RealLoopback(unittest.IsolatedAsyncioTestCase):
    async def test_real_protocol_first_tick_ack_and_subscription_envelope(self):
        requests=[]
        async def handler(ws):
            try:
                async for raw in ws:
                    request=json.loads(raw);requests.append(request)
                    for n in range(3):
                        await ws.send(json.dumps(dict(msg_type='tick',req_id=request['req_id'],
                            echo_req=request,subscription={'id':'local-subscription'},
                            tick=dict(symbol='R_100',epoch=1700000000+n,quote=123.45+n,pip_size=2.0))))
            except websockets.ConnectionClosed:pass
        async with websockets.serve(handler,'127.0.0.1',0) as server:
            local=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}'
            real_connect=websockets.connect;seen=[]
            async def connect(url,**kwargs):
                seen.append((url,kwargs));return await real_connect(local,**kwargs)
            with tempfile.TemporaryDirectory() as td:
                path=str(Path(td)/'ticks.db')
                with patch.object(websockets,'connect',connect):
                    count=await TickRecorder(PublicDerivClient(),path,['R_100']).run_once(max_ticks=3)
                self.assertEqual(count,3)
                c=db.connect(path)
                try:self.assertEqual(c.execute('select count(*) from ticks').fetchone()[0],3)
                finally:c.close()
            self.assertEqual(len(seen),1)
            self.assertEqual(seen[0][0],PUBLIC_OPTIONS_WS)
            self.assertEqual(requests,[dict(ticks='R_100',subscribe=1,req_id=1)])
    async def test_real_protocol_bad_numeric_rejected_before_persist(self):
        async def handler(ws):
            async for raw in ws:
                r=json.loads(raw)
                await ws.send(json.dumps(dict(msg_type='tick',req_id=r['req_id'],echo_req=r,
                    subscription={'id':'local-subscription'},
                    tick=dict(symbol='R_100',epoch=True,quote=float('nan'),pip_size=-9))))
        async with websockets.serve(handler,'127.0.0.1',0) as server:
            local=f'ws://127.0.0.1:{server.sockets[0].getsockname()[1]}'
            real_connect=websockets.connect
            async def connect(url,**kwargs):return await real_connect(local,**kwargs)
            with tempfile.TemporaryDirectory() as td:
                path=str(Path(td)/'bad.db')
                with patch.object(websockets,'connect',connect):
                    with self.assertRaises(DerivError):
                        await TickRecorder(PublicDerivClient(),path,['R_100']).run_once(max_ticks=1)
                c=db.connect(path)
                try:self.assertEqual(c.execute('select count(*) from ticks').fetchone()[0],0)
                finally:c.close()

if __name__=='__main__':unittest.main()
