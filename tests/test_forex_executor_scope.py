"""FakeClient hook proof, not broker authorization or pair reservation wiring."""
import builtins,json
from unittest.mock import Mock
import pytest
from engine.execution import executor as mod
from engine.execution.executor import Executor,scope_for
from test_09_executor import FakeClient,setup_db
START=1700000000

class ForexFake(FakeClient):
    async def call(self,request):
        result=await super().call(request)
        if 'proposal' in request:result['proposal']['ask_price']=1
        if 'buy' in request:result['buy']['buy_price']=1
        return result

async def prepare(tmp_path,monkeypatch,symbol='frxEURUSD',context=True):
    conn,decision,_=setup_db(tmp_path)
    decision.candidate.signal.symbol=symbol
    forex=symbol.startswith('frx')
    duration=900 if forex else 120
    decision.candidate.duration_s=duration;decision.stake=1 if forex else .5
    conn.execute('UPDATE signals SET symbol=?',(symbol,))
    conn.execute('UPDATE decisions SET duration_s=?,stake=?',(duration,decision.stake));conn.commit()
    client=ForexFake() if forex else FakeClient()
    client.session_provenance=dict(origin='deriv_demo_broker',environment='demo',loginid='VRTC9999')
    ctx=None
    if forex and context:
        from engine.risk.forex_control import install_control
        from engine.risk.forex_streak import install_streak
        from test_forex_session_net_risk import risk
        base=scope_for(client.session_provenance)
        scopes={p:base+':forex:'+p for p in ('frxEURUSD','frxGBPUSD','frxUSDJPY')}
        ctx=dict(risk=risk(),control_session_id='s',pair_scopes=scopes,session_start_ms=START*1000)
    ex=Executor(client,conn,forex_settlement_context=ctx)
    monkeypatch.setattr(mod.time,'time_ns',lambda:START*10**9)
    if ctx:
        ic=ex._ic();install_control(ic,'s',START*1000);install_streak(ic,'s')
    order=await ex.execute(decision)
    monkeypatch.setattr(mod.time,'time_ns',lambda:(START+901)*10**9)
    terminal={'proposal_open_contract':dict(contract_id=77,is_sold=1,profit=.4,sell_time=START+901,status='won')}
    return conn,client,ex,order,terminal

@pytest.mark.asyncio
@pytest.mark.parametrize('symbol',['R_100','frxEURUSD'])
async def test_settlement_scope_and_replay(tmp_path,monkeypatch,symbol):
    conn,client,ex,order,terminal=await prepare(tmp_path,monkeypatch,symbol)
    if symbol=='frxEURUSD':
        from engine.risk import forex_settlement
        spy=Mock(wraps=forex_settlement.observe_forex_settlement_in_tx)
        monkeypatch.setattr(forex_settlement,'observe_forex_settlement_in_tx',spy)
        key=conn.execute('SELECT idempotency_key FROM order_intents').fetchone()[0]
    else:
        original=builtins.__import__;imports=[]
        def checked(name,*args,**kwargs):
            imports.append(name)
            if name=='engine.risk.forex_settlement':raise AssertionError('R100 imported forex observer')
            return original(name,*args,**kwargs)
        import_spy=Mock(side_effect=checked);monkeypatch.setattr(builtins,'__import__',import_spy)
    for _ in range(2):
        client.contract_replies=[terminal]
        result=await ex.wait_result(order)
        assert result.won and result.profit==.4
    rows=conn.execute("SELECT payload FROM journal WHERE kind='result'").fetchall();assert len(rows)==1
    payload=json.loads(rows[0][0]);assert payload['evaluation_scope']['duration_s']==(900 if symbol.startswith('frx') else 120)
    assert payload['evaluation_scope']['symbol']==symbol
    assert conn.execute("SELECT wins FROM agent_scores WHERE agent_name='agent-a'").fetchone()[0]==1
    if symbol.startswith('frx'):
        assert spy.call_count==1 and spy.call_args.kwargs['idempotency_key']==key
        assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==1
    else:
        assert import_spy.call_count>0
        assert 'engine.risk.forex_settlement' not in imports
    ex.close();conn.close()

@pytest.mark.asyncio
@pytest.mark.parametrize('missing',['all','pair'])
async def test_missing_forex_context_pre_subscribe(tmp_path,monkeypatch,missing):
    conn,client,ex,order,terminal=await prepare(tmp_path,monkeypatch,context=True)
    if missing=='pair':del ex.forex_settlement_context['pair_scopes']['frxEURUSD']
    else:ex.forex_settlement_context=None
    before=list(client.requests)
    with pytest.raises(ValueError,match='pair_scope_required'):await ex.wait_result(order)
    assert client.requests==before
    assert conn.execute('SELECT state FROM order_intents').fetchone()[0]=='bought'
    ex.close();conn.close()

@pytest.mark.asyncio
async def test_observer_exception_rolls_back_everything(tmp_path,monkeypatch):
    conn,client,ex,order,terminal=await prepare(tmp_path,monkeypatch)
    from engine.risk import forex_settlement
    real=forex_settlement.observe_forex_settlement_in_tx
    def fail_after(*args,**kwargs):
        real(*args,**kwargs)
        raise RuntimeError('injected after observer')
    spy=Mock(side_effect=fail_after);monkeypatch.setattr(forex_settlement,'observe_forex_settlement_in_tx',spy)
    before=[tuple(r) for r in conn.execute('SELECT * FROM order_intents')]
    journal=[tuple(r) for r in conn.execute('SELECT * FROM journal')]
    scores=[tuple(r) for r in conn.execute('SELECT * FROM agent_scores')]
    client.contract_replies=[terminal]
    with pytest.raises(RuntimeError,match='injected'):await ex.wait_result(order)
    assert spy.call_count==1
    assert [tuple(r) for r in conn.execute('SELECT * FROM order_intents')]==before
    assert [tuple(r) for r in conn.execute('SELECT * FROM journal')]==journal
    assert [tuple(r) for r in conn.execute('SELECT * FROM agent_scores')]==scores
    assert conn.execute('SELECT status FROM orders').fetchone()[0]=='open'
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==0
    assert tuple(conn.execute('SELECT streak,pause_until_ms FROM forex_streak_state').fetchone())==(0,0)
    ex.close();conn.close()


@pytest.mark.asyncio
async def test_three_pairs_reserve_and_settle_replay(tmp_path,monkeypatch):
    conn,client,ex,order,terminal=await prepare(tmp_path,monkeypatch)
    # First EUR already open. New IDs from FakeClient, no network.
    original_call=client.call
    next_cid=[77]
    async def unique_call(request):
        result=await original_call(request)
        if 'proposal' in request:result['proposal']['id']='p'+str(next_cid[0]+1)
        if 'buy' in request:
            next_cid[0]+=1;result['buy']['contract_id']=next_cid[0]
        return result
    client.call=unique_call
    orders=[order]
    from engine.models import Candidate,Decision,SignalSet,Direction,Regime
    def new_decision(symbol,epoch):
        cur=conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,'trend','{}')",(symbol,epoch))
        conn.execute("INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,'CALL',.9,900,1,1,'[]')",(cur.lastrowid,));conn.commit()
        return Decision(Candidate(SignalSet(symbol,epoch,regime=Regime.TREND),Direction.CALL,.9,900),[],True,1)
    monkeypatch.setattr(mod.time,'time_ns',lambda:START*10**9)
    for i,pair in enumerate(('frxGBPUSD','frxUSDJPY')):
        orders.append(await ex.execute(new_decision(pair,200+i)))
    scopes=[r[0] for r in conn.execute('SELECT scope FROM order_intents')]
    assert len(scopes)==len(set(scopes))==3
    assert conn.execute("SELECT count(*) FROM order_intents WHERE state='bought'").fetchone()[0]==3
    buys=lambda:sum('buy' in r for r in client.requests)
    before=buys()
    # Mesmo slot: idempotencia bloqueia duplicata (empilhar e em
    # borda nova na mesma direcao, nao no mesmo slot).
    with pytest.raises(ValueError,match='slot_ja_reservado'):await ex.execute(new_decision('frxEURUSD',300))
    assert buys()==before
    monkeypatch.setattr(mod.time,'time_ns',lambda:(START+901)*10**9)
    for item in orders:
        for _ in range(2):
            client.contract_replies=[{'proposal_open_contract':dict(contract_id=item.contract_id,is_sold=1,profit=.4,sell_time=START+901,status='won')}]
            await ex.wait_result(item)
    assert conn.execute('SELECT count(*) FROM forex_streak_events').fetchone()[0]==3
    assert conn.execute("SELECT count(*) FROM journal WHERE kind='result'").fetchone()[0]==3
    assert conn.execute("SELECT count(*) FROM order_intents WHERE state='settled'").fetchone()[0]==3
    ex.close();conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['missing','foreign','kill','stake','duration','ask'])
async def test_forex_denials_never_buy(tmp_path,monkeypatch,change):
    conn,client,ex,order,terminal=await prepare(tmp_path,monkeypatch)
    # Reuse an already approved decision. Denials must happen before another buy.
    decision=order.decision
    before=len([r for r in client.requests if 'buy' in r]);requests=len(client.requests)
    if change=='missing':ex.forex_settlement_context=None
    elif change=='foreign':ex.forex_settlement_context['pair_scopes']['frxEURUSD']='other-account'
    elif change=='kill':
        from engine.risk.forex_control import set_kill
        set_kill(ex._ic(),'s',(START+901)*1000,True)
    elif change=='stake':decision.stake=2
    elif change=='duration':decision.candidate.duration_s=120
    elif change=='ask':
        original=client.call
        async def wrong_ask(req):
            result=await original(req)
            if 'proposal' in req:result['proposal']['ask_price']=2
            return result
        client.call=wrong_ask
    with pytest.raises(ValueError):await ex.execute(decision)
    assert len([r for r in client.requests if 'buy' in r])==before
    if change in ('missing','foreign','stake','duration'):assert len(client.requests)==requests
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    ex.close();conn.close()
