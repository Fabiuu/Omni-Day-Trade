"""Extra independent canaries. Does not change reviewed candidate bytes."""
import asyncio
import types
import unittest
from unittest.mock import patch
import websockets
from engine.data.deriv_client import PublicDerivClient, PUBLIC_OPTIONS_WS, PublicEndpointBlocked
from test_public_candidate import Socket

class ExtraPublicCanaries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sockets=[];self.urls=[]
        async def connect(url, **kwargs):
            self.urls.append(url);s=Socket();self.sockets.append(s);return s
        self.patcher=patch.object(websockets,'connect',connect);self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.client=PublicDerivClient()
    async def asyncTearDown(self):
        await self.client.close()
    async def test_concurrent_connects_serialize_one_remaining_generation(self):
        await asyncio.gather(self.client.connect(),self.client.connect(),self.client.connect())
        self.assertEqual(len(self.client._conns),1)
        self.assertEqual([s.state.name for s in self.sockets],['CLOSED','CLOSED','OPEN'])
    async def test_cancel_close_keeps_referenced_pending_task(self):
        await self.client.connect()
        entered=asyncio.Event();release=asyncio.Event();calls=[]
        s=self.sockets[0]
        async def close():
            calls.append(1);entered.set();await release.wait();s.state.name='CLOSED'
        s.close=close
        shutdown=asyncio.create_task(self.client.close())
        await asyncio.wait_for(entered.wait(),.2)
        shutdown.cancel()
        with self.assertRaises(asyncio.CancelledError): await shutdown
        self.assertEqual(len(self.client._conns),1)
        self.assertEqual(len(self.client._close_tasks),1)
        release.set()
        await self.client.close()
        self.assertEqual(calls,[1])
        self.assertEqual(self.client._conns,{})
    async def test_unconfirmed_socket_close_cannot_claim_clean(self):
        await self.client.connect()
        s=self.sockets[0]
        async def no_confirmation(): pass
        s.close=no_confirmation
        with self.assertRaises(RuntimeError): await self.client.close()
        self.assertFalse(self.client.lifecycle_clean_state()['clean'])
        self.assertEqual(len(self.client._conns),1)
        async def confirmation(): s.state.name='CLOSED'
        s.close=confirmation
    async def test_failed_connect_does_not_replace_live_generation(self):
        await self.client.connect()
        original=self.client._ws
        async def fail(url, **kwargs): raise OSError('offline')
        with patch.object(websockets,'connect',fail):
            with self.assertRaises(OSError): await self.client.connect()
        self.assertIs(self.client._ws,original)
        self.assertEqual(len(self.client._conns),1)
        self.assertEqual(original.state.name,'OPEN')
    async def test_mutable_token_url_appid_never_enter_transport(self):
        self.client.token='sentinel-not-secret'
        self.client.ws_url='wss://wrong.invalid'
        self.client.app_id=999999
        await self.client.connect()
        self.assertEqual(self.urls,[PUBLIC_OPTIONS_WS])
        with self.assertRaises(RuntimeError): await self.client.authorize()
        self.assertEqual(self.sockets[0].sent,[])
    async def test_block_latch_survives_close(self):
        calls=[]
        async def fail(url, **kwargs):
            calls.append(url);e=OSError('blocked');e.response=types.SimpleNamespace(status_code=429);raise e
        with patch.object(websockets,'connect',fail):
            with self.assertRaises(PublicEndpointBlocked): await self.client.connect()
            await self.client.close()
            with self.assertRaises(PublicEndpointBlocked): await self.client.connect()
        self.assertEqual(len(calls),1)
    async def test_subscribe_cancel_cleans_maps_and_pending_requests(self):
        await self.client.connect()
        entered=asyncio.Event();release=asyncio.Event()
        async def blocked_send(message): entered.set();await release.wait()
        self.sockets[0].send=blocked_send
        iterator=self.client.subscribe_ticks('R_100')
        task=asyncio.create_task(anext(iterator))
        await asyncio.wait_for(entered.wait(),.2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(self.client._tick_queues,{})
        self.assertEqual(self.client._tick_gen,{})
        self.assertEqual(self.client._pending,{})
    async def test_unauthorized_tick_subscription_never_sends(self):
        await self.client.connect()
        for symbol in ('XYZ_FAKE','R_75','',None,True,['R_100']):
            with self.assertRaises(ValueError):
                await anext(self.client.subscribe_ticks(symbol))
        self.assertEqual(self.sockets[0].sent,[])

if __name__=='__main__':unittest.main()


def test_f9q_feed_publico_keepalive_30s():
    # f9q (decisão registrada): o socket do feed publico manda
    # ping a cada 30s (o docstring ja dizia; estava None). Keepalive
    # detecta socket ocioso morto -> reconexao existente entra.
    import inspect
    fonte = inspect.getsource(PublicDerivClient._connect_locked)
    assert 'ping_interval=30' in fonte
    assert 'ping_timeout=20' in fonte
