import asyncio
import pytest
from engine.deriv.reconexao import ReconnectPolicy,run_with_reconnect
from engine.ops.verified_demo_readonly import DemoVerificationError
from test_verified_demo_readonly import setup


@pytest.mark.asyncio
async def test_bounded_automatic_reconnect_renews_and_validates_token(tmp_path,monkeypatch):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    runs=[]
    async def observe():
        await adapter.connect_and_verify()
        runs.append(client.epoch)
        if len(runs)==1:
            await sockets[-1].close()
            # Only reconnection of read-only observation is retried. No buy exists.
            with pytest.raises(DemoVerificationError): await adapter.balance()
            raise ConnectionError('mock link lost')
        return await adapter.balance()
    try:
        result=await asyncio.wait_for(run_with_reconnect(str(tmp_path/'mock.sqlite'),'readonly',observe,
            ReconnectPolicy(base_delay=.001,max_delay=.002,max_attempts=2,jitter='none')),3)
        assert result['can_buy'] is False and result['balance']=='10000'
        assert len(runs)==len(tokens)==2 and runs[1]>runs[0]
        assert len([r for r in calls if 'authorize' in r])==2
        assert all(set(r) in ({'authorize'},{'balance'}) for r in calls)
        assert client.token==''
    finally: await adapter.close()
    assert all(s.state.name=='CLOSED' for s in sockets)


@pytest.mark.asyncio
# EMENDA t1e (decisão registrada): 'dot' (prefixo novo com is_virtual=1)
# saiu dos negativos - conta demo nova e ACEITA quando a resposta
# re-prova demo; virou teste proprio abaixo.
@pytest.mark.parametrize('renewal',['real','error','empty','provider_error'])
async def test_renewed_token_cannot_inherit_previous_virtual_proof(monkeypatch,renewal):
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    await adapter.connect_and_verify()
    original=client.call
    async def renewed(request):
        if 'authorize' in request:
            if renewal=='error': raise RuntimeError('fixture-private-do-not-log')
            return {'authorize':dict(is_virtual=0 if renewal=='real' else 1,
                                     loginid='DOT95078081' if renewal=='dot' else 'CR12345',currency='USD')}
        return await original(request)
    monkeypatch.setattr(client,'call',renewed)
    # Invalid providers are exercised on separate instances sharing the same client.
    if renewal in ('empty','provider_error'):
        from engine.ops.verified_demo_readonly import VerifiedDemoReadOnly
        async def provider():
            if renewal=='provider_error': raise RuntimeError('fixture-private-do-not-log')
            return ''
        adapter=VerifiedDemoReadOnly(client,token_provider=provider,log=logs.append)
    with pytest.raises(DemoVerificationError) as error: await adapter.connect_and_verify()
    assert str(error.value)=='demo_session_verification_failed'
    assert client.auth_state() is None and client.token=='' and not client._conns
    assert 'fixture-private-do-not-log' not in str(logs)+str(error.value)
    assert logs[-1]=='demo_readonly_verification_failed'
    with pytest.raises(DemoVerificationError): await adapter.balance()
    assert len([c for c in calls if 'balance' in c])==0


@pytest.mark.asyncio
async def test_renewed_token_com_prefixo_novo_reprova_demo(monkeypatch):
    # t1e (decisão registrada): conta demo nova (prefixo DOT/VRW) na
    # renovacao e ACEITA quando a resposta re-prova demo - a prova NAO
    # e herdada: authorize novo e chamado e is_virtual=1 re-verificado.
    adapter,client,sockets,calls,tokens,logs=setup(monkeypatch)
    await adapter.connect_and_verify()
    original=client.call
    auths=[]
    async def renewed(request):
        if 'authorize' in request:
            auths.append(request['authorize'])
            return {'authorize':dict(is_virtual=1,loginid='DOT95078081',
                                     currency='USD')}
        return await original(request)
    monkeypatch.setattr(client,'call',renewed)
    await sockets[0].close()
    import pytest as _pt
    from engine.ops.verified_demo_readonly import DemoVerificationError as _DVE
    with _pt.raises(_DVE):
        await adapter.balance()
    await adapter.connect_and_verify()
    assert len(tokens)==2 and tokens[0]!=tokens[1]
    # authorize NOVO com o token FRESCO (a prova nao foi herdada)
    assert auths==[tokens[-1]]
    await adapter.close()
