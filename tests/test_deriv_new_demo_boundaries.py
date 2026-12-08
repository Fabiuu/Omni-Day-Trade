import ast
import asyncio
import importlib.util
from pathlib import Path
import pytest
from engine.data.deriv_demo_readonly import DemoReadOnlyError
from test_deriv_new_demo_readonly import Harness,Response


@pytest.mark.asyncio
@pytest.mark.parametrize('phase',['token','rest','socket'])
async def test_stop_at_auth_boundary_never_marks_verified(phase):
    h=Harness();s=h.adapter()
    original_token=h.token
    async def token():
        value=await original_token()
        if phase=='token': s.stop()
        return value
    # Provider is captured at construction, so replace through a new adapter.
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    def http():
        if phase=='rest': s.stop()
        return h
    def socket(url):
        base=h.socket(url)
        class C:
            async def __aenter__(self):
                value=await base.__aenter__()
                if phase=='socket': s.stop()
                return value
            async def __aexit__(self,*args): return await base.__aexit__(*args)
        return C()
    s=DemoReadOnlySession(token_provider=token,account_pin='DOT_FIXTURE',log=h.logs.append,
        http_factory=http,socket_factory=socket)
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    with pytest.raises(DemoReadOnlyError): await s.balance()
    assert 'demo_readonly_verified' not in h.logs
    assert h.opened==h.closed


@pytest.mark.asyncio
@pytest.mark.parametrize('raw,status',[(b'{"data":[],"data":[]}',200),
    (b'{"data":NaN}',200),(b'x'*65537,200),(b'{}',302),(b'{}',401)])
async def test_rest_security_failures_prevent_otp(raw,status):
    h=Harness()
    def stream(method,url,headers):
        h.rest.append((method,url));return Response(raw,status)
    h.stream=stream;s=h.adapter()
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    assert len(h.rest)==1 and h.opened==0


@pytest.mark.asyncio
async def test_failed_cleanup_retained_before_reconnect():
    h=Harness();attempts=[];base_socket=h.socket
    def socket(url):
        base=base_socket(url)
        class C:
            async def __aenter__(self): return await base.__aenter__()
            async def __aexit__(self,*args):
                attempts.append(1)
                if len(attempts)==1: raise RuntimeError('private-cleanup')
                return await base.__aexit__(*args)
        return C()
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    s=DemoReadOnlySession(token_provider=h.token,account_pin='DOT_FIXTURE',log=h.logs.append,
        http_factory=h.http,socket_factory=socket)
    await s.connect_and_verify()
    with pytest.raises(DemoReadOnlyError): await s.close()
    await s.connect_and_verify()
    assert len(attempts)==2 and h.closed==1 and h.opened==2
    await s.close()
    assert h.closed==2


@pytest.mark.asyncio
async def test_cancellation_during_receive_closes_and_propagates():
    h=Harness();s=h.adapter();await s.connect_and_verify()
    async def cancelled(): raise asyncio.CancelledError()
    h.sockets[0].recv=cancelled
    with pytest.raises(asyncio.CancelledError): await s.balance()
    assert h.closed==1


def module():
    path=Path(__file__).resolve().parents[1]/'scripts/deriv_new_demo_readonly_smoke.py'
    spec=importlib.util.spec_from_file_location('newsmoke',path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod


@pytest.mark.asyncio
@pytest.mark.parametrize('failed',['none','verify','balance','proposal'])
async def test_smoke_exact_one_proposal_and_finally_cleanup(monkeypatch,failed):
    mod=module();calls=[]
    class Session:
        def __init__(self,**kwargs): pass
        async def connect_and_verify(self):
            calls.append('verify')
            if failed=='verify': raise DemoReadOnlyError()
            return {'can_buy':False}
        async def balance(self):
            calls.append('balance')
            if failed=='balance': raise DemoReadOnlyError()
            return {'balance':'10000','currency':'USD'}
        async def proposal(self,**kwargs):
            calls.append(('proposal',kwargs))
            if failed=='proposal': raise DemoReadOnlyError()
            return {'ask_price':'1','payout':'1.85','can_buy':False}
        async def close(self): calls.append('close')
    monkeypatch.setattr(mod,'DemoReadOnlySession',Session)
    if failed=='none':
        result=await mod.smoke(token_provider=lambda:None,account_pin='DOT_FIXTURE')
        assert result['orders_sent']==0 and not result['can_buy'] and not result['reception_acceptance_1']
        assert calls==['verify','balance',('proposal',{'symbol':'frxEURUSD','direction':'CALL'}),'close']
    else:
        with pytest.raises(DemoReadOnlyError): await mod.smoke(token_provider=lambda:None,account_pin='DOT_FIXTURE')
        assert calls[-1]=='close'


def test_smoke_windows_gate_no_secret_prompt_or_network(monkeypatch,capsys):
    mod=module();monkeypatch.setattr(mod.sys,'platform','linux')
    monkeypatch.setattr('builtins.input',lambda *args:pytest.fail('prompt'))
    assert mod.main()==2
    assert 'windows_credential_manager_required' in capsys.readouterr().out


def test_allowlist_no_public_generic_transport_or_buy():
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    import inspect
    tree=ast.parse(inspect.getsource(DemoReadOnlySession))
    public={node.name for node in tree.body[0].body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and not node.name.startswith('_')}
    # 'stake'/'set_stake' publicos = stake ativo + pendente via
    # proposal de validacao (v22x36f stake_watch, aprovado); NUNCA
    # buy/transport generico.
    # v22x36zt (d4169218): socket_aberto() = leitura LOCAL do estado do
    # socket, zero chamada de API, so leitura; NAO e transporte generico
    # nem buy. Lista exata mantida: qualquer outro publico segue falhando.
    # v22x37c envios_recentes(window_s) = leitura local do contador da cura
    # (balde 80/min), sem chamada de API; NAO transporte generico nem buy.
    # v22x38 item 8 (aprovado): transacao_compra() = trava de transacao da
    # sessao: so segura o lock, nunca envia. NAO transporte generico nem buy.
    assert public=={'stop','connect_and_verify','balance','proposal','close','stake','set_stake','socket_aberto','envios_recentes','transacao_compra'}


def test_envios_recentes_estatico_sem_send_buy_proposal_sell():
    import inspect
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    tree=ast.parse(inspect.getsource(DemoReadOnlySession))
    session=next(node for node in tree.body
                 if isinstance(node,ast.ClassDef) and node.name=='DemoReadOnlySession')
    method=next(node for node in session.body
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
                and node.name=='envios_recentes')
    calls=[node for node in ast.walk(method) if isinstance(node,ast.Call)]
    forbidden={'send','_send','buy','proposal','sell'}
    bad=[ast.unparse(call.func) for call in calls
         if ast.unparse(call.func).split('.')[-1] in forbidden]
    assert not bad, f'envios_recentes contem chamadas proibidas: {bad!r}'


def test_envios_recentes_com_socket_que_explode_em_send():
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    criados=[]
    class ExplodingSocket:
        def send(self,*args,**kwargs): raise AssertionError('send')
        def __getattr__(self,name):
            if name in {'send','buy','proposal','sell','_send'}:
                raise AssertionError(name)
            raise AttributeError(name)
    def factory(*args,**kwargs):
        criados.append((args,kwargs))
        return ExplodingSocket()
    s=DemoReadOnlySession(token_provider=lambda:None,account_pin='DOT_FIXTURE',socket_factory=factory)
    first=s.envios_recentes(60.0)
    second=s.envios_recentes()
    assert type(first) is int and first>=0, f'retorno janela: {first!r}'
    assert type(second) is int and second>=0, f'retorno padrao: {second!r}'
    assert criados==[], f'sockets criados: {criados!r}'
