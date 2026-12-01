"""Offline canaries on the actual candidate module; only websockets is a fake.
Run: python -m unittest -v test_public_candidate
No installed broker SDK or network is used.
"""
import asyncio
import json
import sys
import types
import unittest
from unittest.mock import patch

import websockets as transport
from engine.data.deriv_client import DerivClient, PublicDerivClient, PUBLIC_OPTIONS_WS, DerivError

class Socket:
    def __init__(self):
        self.state = types.SimpleNamespace(name="OPEN")
        self.closed = 0
        self.sent = []
        self.incoming = asyncio.Queue()
    def __aiter__(self): return self
    async def __anext__(self):
        item = await self.incoming.get()
        if item is None: raise StopAsyncIteration
        return json.dumps(item)
    async def send(self, message):
        request = json.loads(message)
        self.sent.append(request)
        if "req_id" in request:
            self.incoming.put_nowait({"msg_type":"ack", "req_id":request["req_id"]})
    async def close(self):
        self.closed += 1
        self.state.name = "CLOSED"
        self.incoming.put_nowait(None)

class PublicCanaries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sockets = []
        self.urls = []
        async def connect(url, **kwargs):
            self.urls.append(url)
            s = Socket(); self.sockets.append(s); return s
        self.mock = patch.object(transport, "connect", connect)
        self.mock.start()
        self.client = PublicDerivClient()
    async def asyncTearDown(self):
        await self.client.close()
        self.mock.stop()
    async def test_exact_endpoint(self):
        await self.client.connect()
        self.assertEqual(self.urls, [PUBLIC_OPTIONS_WS])
        self.assertNotIn("?", self.urls[0])
    async def test_private_calls_rejected_without_send(self):
        await self.client.connect()
        for request in ({"authorize":"sentinel"}, {"buy":1}, {"ticks":"frxEURUSD"}, {"ping":1}):
            with self.assertRaises(RuntimeError): await self.client.call(request)
        self.assertEqual(self.sockets[0].sent, [])
    async def test_reconnect_retires_old_socket_before_success(self):
        await self.client.connect()
        old = self.sockets[0]
        await self.client.connect()
        self.assertEqual(old.state.name, "CLOSED")
        self.assertEqual(old.closed, 1)
        self.assertEqual(len(self.client._conns), 1)
    async def test_tick_preserves_numeric_pip_size(self):
        await self.client.connect()
        it = self.client.subscribe_ticks("R_100")
        pending = asyncio.create_task(anext(it))
        for _ in range(4): await asyncio.sleep(0)
        request = self.sockets[0].sent[-1]
        self.sockets[0].incoming.put_nowait({"req_id":request['req_id'],"echo_req":request,"subscription":{"id":"test-sub"},"msg_type":"tick","tick":{"symbol":"R_100","epoch":1730000000,"quote":123.45,"pip_size":2.0}})
        tick = await asyncio.wait_for(pending, .2)
        self.assertEqual(tick.pip_size, 2.0)
        await it.aclose()
    async def test_http_blocks_latch_instance_without_new_transport(self):
        for status in (403,429,520):
            client = PublicDerivClient()
            calls = []
            exc = RuntimeError("blocked")
            exc.response = types.SimpleNamespace(status_code=status)
            async def fail(url, **kwargs):
                calls.append(url)
                raise exc
            with patch.object(transport,"connect",fail):
                for _ in range(2):
                    with self.assertRaises(DerivError) as caught:
                        await client.connect()
                    self.assertEqual(caught.exception.code,"PublicEndpointBlocked")
            self.assertEqual(len(calls),1)
            await client.close()
    async def test_failed_retire_marks_dirty_and_rejects_subscribe(self):
        await self.client.connect()
        async def bad_close(): raise OSError("close failure")
        self.sockets[0].close = bad_close
        with self.assertRaises(OSError): await self.client.connect()
        self.assertTrue(self.client.lifecycle_clean_state()["dirty"])
        with self.assertRaises(RuntimeError):
            await anext(self.client.subscribe_ticks("R_100"))
        # Restore only fake cleanup so teardown can verify both generations.
        first = self.sockets[0]
        async def good_close():
            first.closed += 1; first.state.name = "CLOSED"
        first.close = good_close
    async def test_eof_wakes_subscription_and_cleanup_is_confirmed(self):
        await self.client.connect()
        it = self.client.subscribe_ticks("R_100")
        pending = asyncio.create_task(anext(it))
        for _ in range(8): await asyncio.sleep(0)
        self.sockets[0].incoming.put_nowait(None)
        with self.assertRaises(StopAsyncIteration):
            await asyncio.wait_for(pending,.2)
        await self.client.close()
        self.assertEqual(self.client._conns,{})
        self.assertEqual(self.sockets[0].state.name,"CLOSED")
    async def test_public_raw_channels_and_other_symbols_rejected(self):
        await self.client.connect()
        with self.assertRaises(RuntimeError):
            await self.client.subscribe_channel({"authorize":"sentinel"})
        with self.assertRaises(ValueError):
            await anext(self.client.subscribe_ticks("XYZ_FAKE"))
        self.assertEqual(self.sockets[0].sent,[])
    async def test_legacy_endpoint_unchanged(self):
        legacy = DerivClient("wss://legacy.invalid/ws", 1089, "")
        await legacy.connect()
        self.assertEqual(self.urls[-1], "wss://legacy.invalid/ws?app_id=1089")
        await legacy.close()

if __name__ == "__main__": unittest.main()
