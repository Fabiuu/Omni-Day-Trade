import asyncio
import json
from types import SimpleNamespace
import pytest
from engine.data.deriv_demo_readonly import DemoReadOnlySession,DemoReadOnlyError
from engine.deriv.reconexao import ReconnectPolicy,run_with_reconnect

PIN='DOT_FIXTURE'


class Response:
    def __init__(self,raw,status=200): self.raw,self.status_code=raw,status
    async def __aenter__(self): return self
    async def __aexit__(self,*a): pass
    async def aiter_bytes(self): yield self.raw


class Socket:
    def __init__(self,owner):
        self.owner=owner;self.state=SimpleNamespace(name='OPEN');self.sent=[]
    async def send(self,raw):
        self.sent.append(json.loads(raw))
        if self.owner.on_send: self.owner.on_send()
    async def recv(self):
        req=self.sent[-1];kind='balance' if 'balance' in req else 'proposal'
        if self.owner.reply_error: raise ConnectionError('fixture-private-secret')
        if self.owner.on_recv: self.owner.on_recv()
        value=dict(balance=10000,currency='USD') if kind=='balance' else dict(id='private-proposal',ask_price=1,payout=1.85)
        obj=dict(req_id=req['req_id'],msg_type=kind,echo_req=req,**{kind:value})
        if self.owner.mutate: self.owner.mutate(obj)
        return self.owner.raw if self.owner.raw is not None else json.dumps(obj)


class Harness:
    def __init__(self):
        self.tokens=[];self.rest=[];self.sockets=[];self.logs=[];self.headers=[]
        self.accounts={'data':[dict(account_id=PIN,account_type='demo',currency='USD',status='active')]}
        self.url='wss://api.derivws.com/trading/v1/options/ws/demo?otp=fixture-private-otp'
        self.on_send=self.on_recv=self.mutate=None;self.raw=None;self.reply_error=False;self.status=200
        self.opened=self.closed=0
    async def token(self):
        token='pat_'+('a' if not self.tokens else 'b')*64
        self.tokens.append(token);return token
    def http(self): return self
    async def __aenter__(self): return self
    async def __aexit__(self,*a): pass
    def stream(self,method,url,headers):
        self.rest.append((method,url));self.headers.append(dict(headers))
        data=self.accounts if method=='GET' else {'data':{'url':self.url}}
        return Response(json.dumps(data).encode(),self.status)
    def socket(self,url):
        assert url==self.url
        owner=self
        class Context:
            async def __aenter__(self):
                owner.opened+=1;ws=Socket(owner);owner.sockets.append(ws);self.ws=ws;return ws
            async def __aexit__(self,*a):
                owner.closed+=1
                if hasattr(self,'ws'): self.ws.state.name='CLOSED'
        return Context()
    def adapter(self,**kw):
        return DemoReadOnlySession(token_provider=self.token,account_pin=PIN,log=self.logs.append,
            http_factory=self.http,socket_factory=self.socket,**kw)


@pytest.mark.asyncio
async def test_existing_flow_verified_balance_and_one_underlying_proposal():
    h=Harness();s=h.adapter()
    assert h.rest==h.tokens==[]
    try:
        assert (await s.connect_and_verify())==dict(environment='demo',currency='USD',verified=True,can_buy=False,account_type='demo')  # v22x4: prova de tipo da API (decisão registrada)
        assert (await s.balance())['balance']=='10000'
        result=await s.proposal(symbol='frxEURUSD',direction='CALL')
        assert result['ask_price']=='1' and result['duration_s']==900 and result['can_buy'] is False
        assert h.rest==[('GET','https://api.derivws.com/trading/v1/options/accounts'),
            ('POST','https://api.derivws.com/trading/v1/options/accounts/'+PIN+'/otp')]
        assert len(h.sockets[0].sent)==2
        assert h.sockets[0].sent[1]==dict(proposal=1,amount=1,basis='stake',contract_type='CALL',currency='USD',duration=15,duration_unit='m',underlying_symbol='frxEURUSD',req_id=2)
        assert all(not hasattr(s,k) for k in ('request','call','buy','send','ws','authorize'))
        assert h.logs==['demo_readonly_verified']
        assert all(t not in str(result)+str(h.logs) for t in h.tokens)
        assert h.url not in str(result)+str(h.logs)
    finally: await s.close()
    assert h.closed==1


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['real','currency','inactive','duplicate','pin','conflict','currency_conflict','empty','errors'])
async def test_account_guard_before_otp_and_socket(change):
    h=Harness();row=h.accounts['data'][0]
    if change=='real': row['account_type']='real'
    elif change=='currency': row['currency']='EUR'
    elif change=='inactive': row['status']='disabled'
    elif change=='duplicate': h.accounts['data'].append(dict(row))
    elif change=='pin': row['account_id']='OTHER'
    elif change=='conflict': h.accounts['data'].append(dict(row,account_type='real'))
    elif change=='currency_conflict': h.accounts['data'].append(dict(row,currency='EUR'))
    elif change=='empty': h.accounts['data']=[]
    else: h.accounts['errors']=[]
    s=h.adapter()
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    assert h.opened==0 and len(h.rest)==1 and h.logs==['demo_readonly_failed']


@pytest.mark.asyncio
@pytest.mark.parametrize('url',[
 'wss://api.derivws.com/trading/v1/options/ws/real?otp=x',
 'wss://evil.invalid/trading/v1/options/ws/demo?otp=x',
 'ws://api.derivws.com/trading/v1/options/ws/demo?otp=x',
 'wss://api.derivws.com/trading/v1/options/ws/demo?otp=x&otp=y',
 'wss://api.derivws.com/trading/v1/options/ws/demo?otp=',
 'wss://api.derivws.com/trading/v1/options/ws/demo?otp=x#secret'])
async def test_otp_route_hard_guard(url):
    h=Harness();h.url=url;s=h.adapter()
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    assert h.opened==0 and h.logs==['demo_readonly_failed']


@pytest.mark.asyncio
@pytest.mark.parametrize('mutation',['req','type','echo','error','currency','nonfinite','duplicate','frame','private_error'])
async def test_correlated_balance_failure_closes_without_raw_log(mutation):
    h=Harness();s=h.adapter();await s.connect_and_verify()
    def change(obj):
        if mutation=='req': obj['req_id']=999
        elif mutation=='type': obj['msg_type']='buy'
        elif mutation=='echo': obj['echo_req']={'buy':1}
        elif mutation=='error': obj['error']={'message':'fixture-private-secret'}
        elif mutation=='currency': obj['balance']['currency']='EUR'
    h.mutate=change
    if mutation=='nonfinite': h.raw='{"balance":NaN}'
    if mutation=='duplicate': h.raw='{"req_id":1,"req_id":1}'
    if mutation=='frame': h.raw='x'*262145
    if mutation=='private_error': h.reply_error=True
    with pytest.raises(DemoReadOnlyError) as error: await s.balance()
    assert h.closed==1 and h.logs[-1]=='demo_readonly_failed'
    assert str(error.value)=='demo_readonly_failed'
    assert 'fixture-private-secret' not in str(h.logs)+str(error.value)
    await s.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('phase',['send','recv'])
async def test_stop_across_await_invalidates_same_generation(phase):
    h=Harness();s=h.adapter();await s.connect_and_verify()
    if phase=='send': h.on_send=s.stop
    else: h.on_recv=s.stop
    with pytest.raises(DemoReadOnlyError): await s.balance()
    assert h.closed==1
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    assert len(h.tokens)==1


@pytest.mark.asyncio
async def test_bounded_reconnect_renews_account_otp_and_credential(tmp_path):
    h=Harness();s=h.adapter();runs=[]
    async def observe():
        await s.connect_and_verify();runs.append(1)
        if len(runs)==1:
            h.sockets[0].state.name='CLOSED'
            with pytest.raises(DemoReadOnlyError): await s.balance()
            raise ConnectionError('mock only')
        return await s.balance()
    try:
        result=await asyncio.wait_for(run_with_reconnect(str(tmp_path/'reconnect.sqlite'),'newapi',observe,
            ReconnectPolicy(base_delay=.001,max_delay=.002,max_attempts=2,jitter='none')),3)
        assert result['can_buy'] is False and len(h.tokens)==2 and h.tokens[0]!=h.tokens[1]
        assert len(h.rest)==4 and h.opened==2 and h.closed==1
        assert h.sockets[0].sent==[] and len(h.sockets[1].sent)==1
    finally: await s.close()
    assert h.closed==2


@pytest.mark.asyncio
async def test_renewed_token_account_change_cannot_inherit_demo():
    h=Harness();s=h.adapter();await s.connect_and_verify()
    h.accounts['data'][0]['account_type']='real'
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    with pytest.raises(DemoReadOnlyError): await s.balance()
    assert len(h.tokens)==2 and h.opened==h.closed==1


@pytest.mark.asyncio
@pytest.mark.parametrize('value',[None,'','pat_bad',True])
async def test_credential_invalid_no_network(value):
    h=Harness()
    async def provider(): return value
    s=DemoReadOnlySession(token_provider=provider,account_pin=PIN,http_factory=h.http,socket_factory=h.socket)
    with pytest.raises(DemoReadOnlyError): await s.connect_and_verify()
    assert h.rest==[] and h.opened==0


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['amount','payout','missing_id','invalid_symbol'])
async def test_proposal_is_not_purchase_authority(change):
    h=Harness();s=h.adapter();await s.connect_and_verify()
    def mutate(obj):
        p=obj['proposal']
        if change=='amount': p['ask_price']=2
        elif change=='payout': p['payout']='NaN'
        elif change=='missing_id': del p['id']
    h.mutate=mutate
    with pytest.raises(DemoReadOnlyError):
        await s.proposal(symbol='R_100' if change=='invalid_symbol' else 'frxEURUSD',direction='CALL')
    assert h.closed==1
    assert not any('buy' in r for ws in h.sockets for r in ws.sent)


@pytest.mark.asyncio
async def test_balance_socket_morto_preserva_causa_mascarada():
    # f9p (Driver 07:46): socket morto -> causa preservada em atributos
    # mascarados; str() INTACTO e NUNCA texto do provedor.
    from websockets.exceptions import ConnectionClosed
    from websockets.frames import Close
    h=Harness()
    def _mata():
        raise ConnectionClosed(Close(1006,'fixture-private-reason'),None)
    h.on_recv=_mata
    s=h.adapter()
    await s.connect_and_verify()
    try:
        await s.balance();assert False
    except DemoReadOnlyError as exc:
        assert str(exc)=='demo_readonly_failed'
        assert exc.classe=='ConnectionClosed'
        assert exc.ws_close==1006
        assert exc.codigo is None
        assert 'private' not in repr(exc)
    assert h.logs==['demo_readonly_verified','demo_readonly_failed']


@pytest.mark.asyncio
async def test_balance_erro_api_codigo_deriv_preservado():
    # f9p (Driver 07:46): erro de APLICACAO Deriv chega com o codigo
    # sanitizado - a sonda classifica fatal/transitorio por ele.
    h=Harness()
    def _erro(obj):
        obj.pop('balance',None)
        obj['error']={'code':'InvalidToken','message':'fixture-private-msg'}
    h.mutate=_erro
    s=h.adapter()
    await s.connect_and_verify()
    try:
        await s.balance();assert False
    except DemoReadOnlyError as exc:
        assert str(exc)=='demo_readonly_failed'
        assert exc.codigo=='InvalidToken'
        assert exc.classe=='ErroApi'
        assert 'private' not in repr(exc)


def test_diagnostico_socket_close_code_websockets17():
    # f9q (Driver 08:20): ClientConnection (websockets 17.x) NAO tem
    # .rcvd - o codigo vem de close_code; conexao CLOSED expoe o code.
    from types import SimpleNamespace
    h=Harness()
    s=h.adapter()
    stub=SimpleNamespace(state=SimpleNamespace(name='CLOSED'),
                         close_code=1000, latency=None)
    s._DemoReadOnlySession__ws=stub
    snap=s._diagnostico_socket()
    assert snap['estado']=='CLOSED'
    assert snap['ws_close_codigo']==1000
    assert snap['ultimo_pong_latencia_s'] is None
    # fallback: protocol.close_rcvd.code
    stub2=SimpleNamespace(state=SimpleNamespace(name='CLOSED'),
                          close_code=None,
                          protocol=SimpleNamespace(
                              close_rcvd=SimpleNamespace(code=1006)),
                          latency=0.042)
    s._DemoReadOnlySession__ws=stub2
    snap2=s._diagnostico_socket()
    assert snap2['ws_close_codigo']==1006
    assert snap2['ultimo_pong_latencia_s']==0.042
    # sem socket: tudo None, nunca quebra
    s._DemoReadOnlySession__ws=None
    snap3=s._diagnostico_socket()
    assert snap3['estado'] is None and snap3['ws_close_codigo'] is None


@pytest.mark.asyncio
async def test_erro_sonda_expoe_payload_sanitizado_v22x36u():
    # v22x36u (decisão registrada + ): o erro da sonda carrega o
    # payload bruto SANITIZADO (mensagem, req_id, ts) para o cycle-log
    # provar a causa; texto com cara de segredo NUNCA passa no filtro.
    h = Harness(); s = h.adapter(); await s.connect_and_verify()
    def m(obj):
        obj['error'] = {'code': 'ContractBuyValidationError',
                        'message': 'Trading is not available from 21:50:00 to 23:00:00.',
                        'details': {'field': 'date_start'}}
    h.mutate = m
    with pytest.raises(DemoReadOnlyError) as error:
        await s.balance()
    e = error.value
    assert e.codigo == 'ContractBuyValidationError'
    assert e.mensagem == 'Trading is not available from 21:50:00 to 23:00:00.'
    assert e.req_id == 1 and type(e.ts) is int and e.ts > 0
    assert e.janela_de == '21:50:00' and e.janela_ate == '23:00:00'
    assert str(e) == 'demo_readonly_failed'
    await s.close()
    # mensagem sem espaco (cara de segredo) vira None
    h2 = Harness(); s2 = h2.adapter(); await s2.connect_and_verify()
    def m2(obj):
        obj['error'] = {'code': 'InvalidToken',
                        'message': 'fixture-private-secret'}
    h2.mutate = m2
    with pytest.raises(DemoReadOnlyError) as error2:
        await s2.balance()
    assert error2.value.mensagem is None
    assert 'fixture-private-secret' not in str(vars(error2.value)) + str(h2.logs)
    await s2.close()
    # Stop interno: o requisito common.require flui para o diagnostico
    h3 = Harness(); s3 = h3.adapter(); await s3.connect_and_verify()
    h3.raw = '{"balance":NaN}'
    with pytest.raises(DemoReadOnlyError) as error3:
        await s3.balance()
    assert error3.value.classe == 'Stop'
    assert error3.value.requisito == 'NONFINITE'
    await s3.close()


@pytest.mark.asyncio
async def test_universo_25_quote_e_escopo_de_reserva_v22x36x():
    # v22x36x (Driver 22:46, dry do 9744d6e8): a sessao readonly cobre
    # os 25 pares do universo autorizado de 12/11 - quote passa para os
    # 25 (PROPOSAL_SCOPE so para fora do universo) e o escopo de reserva
    # dos 22 novos e ':forex:' (NUNCA ':synthetic_index:').
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    from engine.data.deriv_demo_readonly import PAIRS as SESSAO_PAIRS
    h = Harness()
    s = h.adapter(forex_extra=FOREX_UNIVERSE_20261112 - SESSAO_PAIRS,
                  reserve_universe=FOREX_UNIVERSE_20261112)
    await s.connect_and_verify()
    try:
        for sym in sorted(FOREX_UNIVERSE_20261112):
            out = await s.proposal(symbol=sym, direction='CALL')
            assert out['symbol'] == sym
        handle = await s._prepare_reservation_quote(symbol='frxAUDCAD',
                                                    direction='CALL')
        seen = {}
        s._consume_reservation_quote(
            handle, symbol='frxAUDCAD', direction='CALL',
            local_key=b'k' * 16,
            reserve=lambda pid, scopes: seen.update(scopes) or 'ok')
        assert all(seen[sym].endswith(':forex:' + sym)
                   for sym in FOREX_UNIVERSE_20261112)
        # negativo por ultimo: o abort envenena a sessao (v22x30)
        with pytest.raises(DemoReadOnlyError):
            await s.proposal(symbol='frxNOTREAL', direction='CALL')
    finally:
        await s.close()


def test_factory_universo_25_passa_forex_extra_v22x36x(monkeypatch, tmp_path):
    # v22x36x: _real_session_factory passa forex_extra/reserve_universe
    # do universo 25 para a sessao; PAIRS pura e sintetico byte-identicos.
    import importlib.util
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    from engine.data.deriv_demo_readonly import PAIRS as SESSAO_PAIRS
    spec = importlib.util.spec_from_file_location(
        'aceite1_factory_probe_v22x36x', 'scripts/aceite_1_live_demo.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    captured = {}

    class FakeSession:
        def __init__(self, **kw):
            captured.update(kw)

    monkeypatch.setattr(mod, 'DemoReadOnlySession', FakeSession)
    monkeypatch.setattr(mod, '_windows_token', lambda *a: (lambda: 'tok'))
    monkeypatch.setattr(mod.real_config, 'carregar', lambda root: None)
    monkeypatch.setattr(mod.real_config, 'ativo_e_valido', lambda cfg: False)
    base = dict(service='s', username='u', pin='DOT_FIXTURE',
                work_root=str(tmp_path))
    from types import SimpleNamespace as NS
    mod._real_session_factory(NS(synthetic_r100=False,
                                 universo_forex_25=True, **base))
    assert captured['extra_symbols'] is None
    assert captured['forex_extra'] == FOREX_UNIVERSE_20261112 - SESSAO_PAIRS
    assert captured['reserve_universe'] == FOREX_UNIVERSE_20261112
    captured.clear()
    mod._real_session_factory(NS(synthetic_r100=False,
                                 universo_forex_25=False, **base))
    assert captured['extra_symbols'] is None
    assert captured['forex_extra'] is None
    assert captured['reserve_universe'] is None
    captured.clear()
    mod._real_session_factory(NS(synthetic_r100=True,
                                 universo_forex_25=True, **base))
    assert captured['extra_symbols'] == frozenset({'R_100'})
    assert captured['forex_extra'] is None
    assert captured['reserve_universe'] == frozenset({'R_100'})


@pytest.mark.asyncio
async def test_socket_nao_open_carrega_snapshot_pre_abort():
    # v22x36zf (Driver 23:32): Stop por socket nao-OPEN carrega o
    # snapshot do ws capturado ANTES do abort - estado, ultimo
    # trafego, pong, close_code e idade da conexao (o probe_ws_close
    # null do incidente b369 nao se repete). Fail-closed intacto.
    h=Harness()
    s=h.adapter()
    await s.connect_and_verify()
    ws=h.sockets[0]
    ws.state=SimpleNamespace(name='CLOSED')
    ws.close_code=1006
    ws.latency=0.042
    try:
        await s.balance();assert False
    except DemoReadOnlyError as exc:
        assert str(exc)=='demo_readonly_failed'
        assert exc.classe=='Stop' and exc.requisito=='SOCKET_INVALID'
        snap=exc.ws_estado
        assert snap is not None
        assert snap['estado']=='CLOSED'
        assert snap['ws_close_codigo']==1006
        assert snap['ultimo_pong_latencia_s']==0.042
        assert snap['conexao_idade_s'] is not None
        assert snap['conexao_idade_s']>=0
        assert snap['pings']=='a_cada_30s'
        assert snap['ultimo_trafego_epoch'] is None  # sem trafego ainda
    assert h.logs==['demo_readonly_verified','demo_readonly_failed']


@pytest.mark.asyncio
async def test_socket_morto_apos_trafego_snapshot_com_timestamp():
    # v22x36zf: com trafego previo, o snapshot prova o epoch do ultimo
    # trafego (last_traffic do pedido do Driver) e o close_code.
    h=Harness()
    s=h.adapter()
    await s.connect_and_verify()
    await s.balance()
    ws=h.sockets[0]
    ws.state=SimpleNamespace(name='CLOSED')
    ws.close_code=1001
    try:
        await s.balance();assert False
    except DemoReadOnlyError as exc:
        assert exc.requisito=='SOCKET_INVALID'
        snap=exc.ws_estado
        assert snap['estado']=='CLOSED'
        assert snap['ultimo_trafego_epoch'] is not None
        assert snap['ws_close_codigo']==1001


def test_ws_estado_default_none_sem_snapshot():
    # v22x36zf: erro sem snapshot (ex.: guarda de rota OTP) segue com
    # ws_estado None - comportamento legado intacto.
    exc=DemoReadOnlyError()
    assert exc.ws_estado is None


async def test_socket_aberto_estado_local():
    # v22x36zt (decisão registrada): socket_aberto() = leitura LOCAL do
    # estado do socket (ZERO chamada de API): False antes de abrir,
    # True com OPEN, False com CLOSED, True de novo ao reabrir - a
    # checagem pre-sonda do runner dispara o reconnect uma unica vez
    # por queda. Aditivo: nenhum fluxo existente muda.
    h=Harness();s=h.adapter()
    assert s.socket_aberto() is False
    try:
        await s.connect_and_verify()
        assert s.socket_aberto() is True
        enviados=len(h.sockets[0].sent)
        s.socket_aberto();s.socket_aberto()
        assert len(h.sockets[0].sent)==enviados  # nenhuma chamada de API
        h.sockets[0].state.name='CLOSED'
        assert s.socket_aberto() is False
        h.sockets[0].state.name='OPEN'
        assert s.socket_aberto() is True
    finally:
        await s.close()
