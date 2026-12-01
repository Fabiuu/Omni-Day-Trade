"""Reader EOF actually drives the retry. Completely fake socket and account."""
import asyncio
import pytest
from engine.data.deriv_client import DerivClient, DerivError
from engine.deriv.reconexao import ReconnectPolicy, ReconnectState, run_with_reconnect
from test_forex_acceptance_mocks import FakeSocket


@pytest.mark.asyncio
async def test_reader_eof_reconnects_once_without_replaying_order(tmp_path, monkeypatch):
    sockets, epochs, dropped, logs = [], [], [], []
    async def connect(url):
        assert url=='ws://offline.invalid?app_id=1234'
        sock=FakeSocket(); sockets.append(sock); return sock
    monkeypatch.setattr('engine.data.deriv_client.websockets.connect',connect)
    client=DerivClient('ws://offline.invalid',1234,'fixture-not-secret',log=lambda *args:logs.append(args))
    async def auth(req):
        assert req=={'authorize':'fixture-not-secret'}
        return {'authorize':dict(is_virtual=1,loginid='VRTC_FIXTURE',currency='USD')}
    monkeypatch.setattr(client,'call',auth)
    async def observe():
        await client.connect()
        epochs.append(client.epoch)
        assert client.auth_state() is None
        await client.authorize()
        assert client.readiness_state()['ready']
        if len(sockets)==2:
            assert sockets[0].state.name=='CLOSED'
            assert not client._sub_queues
            return 'mock_recovered_without_order'
        rid, queue=await client.subscribe_channel({'proposal_open_contract':1,'contract_id':42,'subscribe':1})
        await sockets[0].close()
        try:
            message=await asyncio.wait_for(queue.get(),1)
            assert client.auth_state() is None
            assert client.readiness_state()['ready'] is False
            assert message['error']['code']=='Disconnect'
            dropped.append(message['error']['code'])
            raise DerivError(message['error']['code'],message['error']['message'])
        finally:
            client.drop_channel(rid)
    try:
        result=await asyncio.wait_for(run_with_reconnect(str(tmp_path/'eof.sqlite'),'mock_eof',observe,
            ReconnectPolicy(base_delay=.001,max_delay=.002,max_attempts=2,jitter='none')),3)
        assert result=='mock_recovered_without_order'
        assert dropped==['Disconnect'] and len(epochs)==2 and epochs[1]>epochs[0]
        assert len(sockets[0].sent)==1 and sockets[1].sent==[]
        assert sockets[0].sent[0]==dict(proposal_open_contract=1,contract_id=42,subscribe=1,req_id=1)
        assert logs.count(('coletor_runtime','ws_queda'))==1
        assert ReconnectState(str(tmp_path/'eof.sqlite'),'mock_eof').load()['healthy']
    finally:
        await client.close()
    assert not client._conns and not client._sub_queues
    assert all(s.state.name=='CLOSED' for s in sockets)
