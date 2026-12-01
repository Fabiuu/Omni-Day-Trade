"""No external websocket or real credential. Verifies narrow VRTC adapter only."""
import asyncio
import pytest
from engine.data.deriv_client import DerivClient
from engine.ops.verified_demo_readonly import (VerifiedDemoReadOnly,DemoVerificationError,LEGACY_DEMO_ENDPOINT)
from test_forex_acceptance_mocks import FakeSocket


def setup(monkeypatch, auth=None):
    sockets, calls, tokens, logs=[],[],[],[]
    async def connect(url):
        assert url==LEGACY_DEMO_ENDPOINT+'?app_id=1234'
        ws=FakeSocket();sockets.append(ws);return ws
    monkeypatch.setattr('engine.data.deriv_client.websockets.connect',connect)
    client=DerivClient(LEGACY_DEMO_ENDPOINT,1234)
    async def provider():
        tokens.append('fixture-secret-'+str(len(tokens)))
        return tokens[-1]
    async def rpc(request):
        calls.append(dict(request))
        if 'authorize' in request:
            return {'authorize':auth if auth is not None else dict(is_virtual=1,loginid='VRTC12345',currency='USD')}
        if 'balance' in request:
            return {'balance':dict(balance=10000,currency='USD',loginid='VRTC12345')}
        if 'proposal' in request:
            return {'proposal':dict(id='fixture-proposal',ask_price=1,payout=1.85)}
        raise AssertionError('not read-only')
    monkeypatch.setattr(client,'call',rpc)
    adapter=VerifiedDemoReadOnly(client,token_provider=provider,log=logs.append)
    return adapter,client,sockets,calls,tokens,logs


@pytest.mark.asyncio
async def test_verified_virtual_balance_proposal_no_buy(monkeypatch):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    assert calls==tokens==sockets==[]
    try:
        assert (await adapter.connect_and_verify())['can_buy'] is False
        assert client.token==''
        assert (await adapter.balance())['balance']=='10000'
        assert (await adapter.proposal(symbol='frxEURUSD',direction='CALL'))['can_buy'] is False
        assert calls[-1]==dict(proposal=1,amount=1,basis='stake',currency='USD',duration=15,duration_unit='m',symbol='frxEURUSD',contract_type='CALL')
        assert not any(hasattr(adapter,key) for key in ('buy','call','authorize','send','subscribe_channel'))
        assert logs==['demo_readonly_verified']
        assert not any(t in str(logs) for t in tokens)
    finally: await adapter.close()
    assert all(ws.state.name=='CLOSED' for ws in sockets)


@pytest.mark.asyncio
# EMENDA t1e (decisão registrada): prefixo NAO e mais trava - DOT/CR/VRTC
# curto com resposta autenticada provando demo (is_virtual=1 + USD)
# sao ACEITOS; sairam da lista de aborto para o teste de aceite abaixo.
@pytest.mark.parametrize('auth',[
    dict(is_virtual=0,loginid='CR12345',currency='USD'),
    dict(is_virtual=True,loginid='VRTC12345',currency='USD'),
    dict(is_virtual=1.,loginid='VRTC12345',currency='USD'),
    dict(is_virtual='1',loginid='VRTC12345',currency='USD'),
    dict(is_virtual=1,loginid='VRTC12345',currency='EUR'),
    dict(loginid='VRTC12345',currency='USD'),{}])
async def test_hard_guard_aborts_logs_no_sensitive_content(monkeypatch,auth):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch,auth)
    with pytest.raises(DemoVerificationError) as error: await adapter.connect_and_verify()
    assert str(error.value)=='demo_session_verification_failed' and error.value.__suppress_context__
    assert logs==['demo_readonly_verification_failed']
    assert len(calls)==1 and 'authorize' in calls[0]
    assert client.token=='' and not client._conns and client.auth_state() is None
    assert all(s.state.name=='CLOSED' for s in sockets)
    assert not any(token in str(logs)+str(error.value) for token in tokens)


@pytest.mark.asyncio
@pytest.mark.parametrize('loginid',['DOT95078081','CR12345','VRTC1','VRW987654'])
async def test_hard_guard_aceita_qualquer_prefixo_com_prova_demo(monkeypatch,loginid):
    # t1e (decisão registrada): a prova de DEMO e a RESPOSTA autenticada
    # (is_virtual=1 + USD), nao o prefixo - qualquer prefixo na forma
    # passa quando a resposta prova demo.
    adapter,client,sockets,calls,tokens,logs=setup(
        monkeypatch,dict(is_virtual=1,loginid=loginid,currency='USD'))
    try:
        await adapter.connect_and_verify()
        assert client.auth_state() is not None
        assert not any(t in str(logs) for t in tokens)
    finally: await adapter.close()


@pytest.mark.asyncio
async def test_reconnect_refreshes_token_and_auth_for_new_generation(monkeypatch):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    try:
        await adapter.connect_and_verify();old=client.auth_state()
        await sockets[0].close()
        with pytest.raises(DemoVerificationError): await adapter.balance()
        assert client.auth_state() is None
        await adapter.connect_and_verify();new=client.auth_state()
        assert len(tokens)==2 and tokens[0]!=tokens[1]
        assert new['gen']>old['gen'] and new['epoch']>old['epoch']
        assert [c['authorize'] for c in calls if 'authorize' in c]==tokens
        assert (await adapter.balance())['can_buy'] is False
        assert client.token=='' and sockets[0].state.name=='CLOSED'
    finally: await adapter.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('transition',['stop','replace_connection','change_identity'])
async def test_change_while_rpc_awaited_rejects_stale_reply(monkeypatch,transition):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    await adapter.connect_and_verify()
    async def rpc(request):
        if transition=='stop': adapter.stop()
        elif transition=='replace_connection': await client.connect()
        else: client._auth['loginid']='CR12345'
        return {'balance':dict(balance=10000,currency='USD')}
    monkeypatch.setattr(client,'call',rpc)
    with pytest.raises(DemoVerificationError): await adapter.balance()
    assert not client._conns and client.token==''
    assert logs[-1]=='demo_readonly_verification_failed'


@pytest.mark.asyncio
async def test_stop_during_token_provider_prevents_authorize(monkeypatch):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    async def provider():
        adapter.stop();return 'fixture-secret-stop'
    other=VerifiedDemoReadOnly(client,token_provider=provider,log=logs.append)
    # STOP must target the same adapter whose provider was awaited.
    async def stopped_provider():
        other.stop();return 'fixture-secret-stop'
    other=VerifiedDemoReadOnly(client,token_provider=stopped_provider,log=logs.append)
    with pytest.raises(DemoVerificationError): await other.connect_and_verify()
    assert calls==[] and not client._conns and client.token==''


@pytest.mark.asyncio
@pytest.mark.parametrize('kind',['balance','proposal'])
async def test_bad_response_invalidates_session(monkeypatch,kind):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    await adapter.connect_and_verify()
    async def bad(request):
        return {'balance':dict(balance='NaN',currency='USD'),'proposal':dict(id='x',ask_price=2,payout=3)}
    monkeypatch.setattr(client,'call',bad)
    with pytest.raises(DemoVerificationError):
        if kind=='balance': await adapter.balance()
        else: await adapter.proposal(symbol='frxEURUSD',direction='PUT')
    assert not client._conns


def test_endpoint_not_interchangeable_with_dot_new_api():
    with pytest.raises(DemoVerificationError):
        VerifiedDemoReadOnly(DerivClient('wss://api.derivws.com/trading/v1/options/ws/demo',1234),token_provider=lambda:None)
