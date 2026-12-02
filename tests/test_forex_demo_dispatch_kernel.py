import asyncio,json,sqlite3
from decimal import Decimal
import pytest
from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
from engine.data.deriv_demo_write_boundary import StopWriteBoundary,WriteBoundaryError
from engine.data.deriv_demo_reconciliation import DemoSettlementEvidence
from engine.risk.forex_control import set_kill
from test_forex_demo_dispatch_ledger import reserved
from test_forex_decision_evidence import fixture,NOW
from test_forex_session_net_risk import risk
from test_deriv_demo_write_boundary import socket,frames


async def setup(tmp_path):
    con,ctx,binding,ref=await reserved(tmp_path);ws=socket();boundary=StopWriteBoundary()
    args=fixture();args.pop('conn').close();args['entry_ms']=NOW
    kernel=create_demo_dispatch_kernel(enabled=True,conn=con,binding=binding,context=ctx,risk=risk(),
        boundary=boundary,ws=ws,evidence_provider=lambda *_a:args,session_guard=lambda ref,ws:True,
        utc_ms=lambda:NOW,request_id=7)
    return con,ctx,binding,ref,ws,boundary,args,kernel


def buy(cid=804):return json.dumps(dict(req_id=7,msg_type='buy',buy=dict(contract_id=cid,buy_price=1)))


def test_default_off_no_dependencies_and_strict_boolean():
    assert create_demo_dispatch_kernel(conn=object()) is None
    with pytest.raises(ValueError):create_demo_dispatch_kernel(enabled=1)


@pytest.mark.asyncio
async def test_one_real_frame_unknown_committed_then_exact_receipt_idempotent(tmp_path):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    result=await kernel.dispatch_once()
    assert result['status']=='written_unknown_awaiting_receipt' and result['broker_acceptance_verified'] is False
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('unknown',None)
    assert json.loads(frames(ws)[0].data)==dict(buy=binding.proposal_id,price=1,req_id=7)
    for _ in range(2):assert kernel.record_buy_receipt(buy())['status']=='bought_unrecorded_awaiting_settlement'
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('bought_unrecorded',804)
    with pytest.raises(ValueError):kernel.record_buy_receipt(buy(805))
    with pytest.raises(ValueError,match='already_consumed'):await kernel.dispatch_once()
    assert len(ws.transport.sent)==1;con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['stop','kill','session','source','early','decision','db'])
async def test_fail_closed_zero_frames_and_no_retry(mode,tmp_path):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    if mode=='stop':boundary.stop(persist_stop=lambda:None)
    elif mode=='kill':set_kill(con,ctx.control_session_id,NOW,True)
    elif mode=='session':kernel._session=lambda ref,ws:False
    elif mode=='source':args['source_stamps']=()
    elif mode=='early':args['entry_ms']=NOW+1
    elif mode=='decision':con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    else:con.execute('PRAGMA query_only=ON')
    with pytest.raises((ValueError,WriteBoundaryError,sqlite3.Error)):await kernel.dispatch_once()
    assert ws.transport.sent==[]
    with pytest.raises(ValueError,match='already_consumed'):await kernel.dispatch_once()
    con.close()


@pytest.mark.asyncio
async def test_cancel_drain_can_save_correlated_receipt_but_never_resend(tmp_path):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path);ws.paused=True
    task=asyncio.create_task(kernel.dispatch_once());await asyncio.sleep(0);assert len(ws.transport.sent)==1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='unknown'
    assert kernel.record_buy_receipt(buy())['status']=='bought_unrecorded_awaiting_settlement'
    with pytest.raises(ValueError):await kernel.dispatch_once()
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('sale,status,profit',[('1.80','WIN',Decimal('.80')),('0','LOSS',Decimal('-1')),('1','TIE',Decimal('0'))])
async def test_reconcile_exact_contract_preserves_tie_and_keeps_exposure_until_application(tmp_path,sale,status,profit):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    await kernel.dispatch_once();kernel.record_buy_receipt(buy())
    raw=json.dumps(dict(req_id=8,msg_type='profit_table',profit_table=dict(count=1,transactions=[
        dict(contract_id=804,transaction_id=902,buy_price=1,sell_price=sale,purchase_time=NOW//1000,sell_time=NOW//1000+900)])))
    result=kernel.reconcile_profit_table(raw,request_id=8,observed_ms=NOW+910000)
    assert type(result) is DemoSettlementEvidence and result.status==status and result.profit==profit
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='bought_unrecorded'
    con.close()


@pytest.mark.asyncio
async def test_unknown_id_or_missing_settlement_never_means_no_buy(tmp_path):
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path);await kernel.dispatch_once()
    unknown=kernel.reconcile_profit_table('not inspected',request_id=8,observed_ms=NOW+1200000)
    assert unknown['status']=='manual_review_unknown_contract_id' and unknown['retry_buy'] is unknown['no_buy_proven'] is False
    kernel.record_buy_receipt(buy())
    raw=json.dumps(dict(req_id=8,msg_type='profit_table',profit_table=dict(count=0,transactions=[])))
    missing=kernel.reconcile_profit_table(raw,request_id=8,observed_ms=NOW+1200000)
    assert missing['status']=='manual_review_missing_settlement' and missing['retry_buy'] is missing['no_buy_proven'] is False
    assert len(ws.transport.sent)==1;con.close()


@pytest.mark.asyncio
async def test_clock_advancing_entre_leituras_nao_derruba_dispatch(tmp_path):
    # v22x18 (Driver 07:31, decisão registrada): repro da falha REAL das
    # 07:30 - relogio avanca 1ms entre leituras. O guard captura
    # now_ms UMA vez e passa ao provider (que carimba ESTE instante);
    # o caminho real kernel -> write boundary completa SEM ordem real
    # (transporte em memoria). Com a comparacao de duas leituras
    # antiga, este teste falha (1ms de corrida).
    con,ctx,binding,ref,ws,boundary,args,_=await setup(tmp_path)
    clock={'ms':NOW}
    def ticking():
        clock['ms']+=1
        return clock['ms']
    kernel=create_demo_dispatch_kernel(enabled=True,conn=con,binding=binding,context=ctx,risk=risk(),
        boundary=boundary,ws=ws,evidence_provider=lambda now:dict(args,now_ms=now),
        session_guard=lambda ref,ws:True,utc_ms=ticking,request_id=7)
    result=await kernel.dispatch_once()
    assert result['status']=='written_unknown_awaiting_receipt'
    assert kernel.dispatch_state=='written'
    assert con.execute('SELECT state FROM order_intents').fetchone()==('unknown',)
    assert len(ws.transport.sent)==1
    con.close()


@pytest.mark.asyncio
async def test_evidencia_velha_recusada_pre_send_classificacao(tmp_path):
    # v22x18 (Driver 07:31): provider que NAO carimba o instante
    # passado (evidencia velha/cacheada) segue RECUSADO - agora como
    # 'refused_pre_send' (PROVADO sem UNKNOWN e sem frame), nunca
    # 'attempted_unknown'. Boundary nao usada, intent intacto, retry
    # segue proibido (one-shot do kernel).
    con,ctx,binding,ref,ws,boundary,args,_=await setup(tmp_path)
    # now_ms fora do instante passado (NOW+1 passa o binder, mas NAO
    # e o instante carimbado pelo guard) - recusa exata de decisao.
    velho=dict(args,now_ms=NOW+1)
    kernel=create_demo_dispatch_kernel(enabled=True,conn=con,binding=binding,context=ctx,risk=risk(),
        boundary=boundary,ws=ws,evidence_provider=lambda *_a:velho,
        session_guard=lambda ref,ws:True,utc_ms=lambda:NOW,request_id=7)
    with pytest.raises(ValueError,match='dispatch_exact_current_decision_required'):
        await kernel.dispatch_once()
    assert kernel.dispatch_state=='refused_pre_send'
    assert boundary.used is False
    assert ws.transport.sent==[]
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()!=('unknown',None)
    with pytest.raises(ValueError,match='already_consumed'):
        await kernel.dispatch_once()
    con.close()


@pytest.mark.asyncio
async def test_recibo_buy_completo_formato_deriv_demo(tmp_path):
    # v22x18 (decisão registrada): e2e do caminho de BUY real DEMO com a
    # resposta COMPLETA da API Deriv (todos os campos documentados do
    # msg_type buy: balance_after/buy_price/contract_id/longcode/
    # payout/purchase_time/shortcode/start_time/transaction_id), SEM
    # enviar ordem (transporte em memoria). O parser deve aceitar o
    # envelope real e persistir contract_id (bought_unrecorded).
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    await kernel.dispatch_once()
    raw=json.dumps({
        'echo_req':{'buy':binding.proposal_id,'price':1,'req_id':7},
        'buy':{
            'balance_after':9997.17,
            'buy_price':1,
            'contract_id':271304582888,
            'longcode':'Win payout if EUR/USD is strictly higher than entry spot at 15 minutes after contract start time.',
            'payout':1.83,
            'purchase_time':1795429800,
            'shortcode':'CALL_FRXEURUSD_1.83_1795429800_1795430700F_S0P_0',
            'start_time':1795429800,
            'transaction_id':542609873048},
        'msg_type':'buy',
        'req_id':7})
    out=kernel.record_buy_receipt(raw)
    assert out['status']=='bought_unrecorded_awaiting_settlement'
    assert con.execute('SELECT state,contract_id FROM order_intents').fetchone()==('bought_unrecorded',271304582888)
    # idempotente com o MESMO recibo completo
    assert kernel.record_buy_receipt(raw)['status']=='bought_unrecorded_awaiting_settlement'
    con.close()


@pytest.mark.asyncio
async def test_reconcile_poc_fonte_principal_e_sem_recibo(tmp_path):
    # v22x30 (decisão registrada): reconcile_poc espelha o profit_table:
    # sem recibo = manual_review_unknown_contract_id; com recibo =
    # evidencia com a fonte POC; exposicao so sai no apply.
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    assert kernel.contract_id is None
    sem=kernel.reconcile_poc('nao inspecionado',request_id=8,observed_ms=NOW+910000)
    assert sem['status']=='manual_review_unknown_contract_id'
    assert sem['retry_buy'] is sem['no_buy_proven'] is False
    await kernel.dispatch_once();kernel.record_buy_receipt(buy())
    assert kernel.contract_id==804
    raw=json.dumps(dict(req_id=8,msg_type='proposal_open_contract',
        proposal_open_contract=dict(contract_id=804,status='lost',is_sold=1,
            buy_price=1,sell_price=0,purchase_time=NOW//1000,
            sell_time=NOW//1000+900,transaction_ids=dict(buy=901,sell=902))))
    result=kernel.reconcile_poc(raw,request_id=8,observed_ms=NOW+910000)
    assert type(result) is DemoSettlementEvidence
    assert result.status=='LOSS' and result.profit==Decimal('-1')
    assert result.source=='Deriv_proposal_open_contract'
    assert con.execute('SELECT state FROM order_intents').fetchone()[0]=='bought_unrecorded'
    con.close()


async def test_adopt_reconciled_recupera_recibo_perdido(tmp_path):
    from decimal import Decimal
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    await kernel.dispatch_once()
    r=kernel.adopt_reconciled(contract_id=805,buy_price=Decimal('1'))
    assert r['status']=='bought_unrecorded_awaiting_settlement' and r['reconciled'] is True
    assert kernel.contract_id==805
    with pytest.raises(ValueError):kernel.adopt_reconciled(contract_id=806,buy_price=Decimal('1'))
    with pytest.raises(ValueError):kernel.adopt_reconciled(contract_id=805,buy_price='1')


async def test_adopt_reconciled_exige_dispatch_written(tmp_path):
    from decimal import Decimal
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    with pytest.raises(ValueError,match='adopt_requires_written'):
        kernel.adopt_reconciled(contract_id=805,buy_price=Decimal('1'))


async def test_adopt_reconciled_grava_preco_real_e_ask_separado(tmp_path):
    # Criterio do dono (issue 70): o recibo grava o buy_price REAL lido do
    # portfolio (verdade da Deriv); o ask da proposta fica em campo
    # SEPARADO (proposal_ask) para auditoria.
    from decimal import Decimal
    con,ctx,binding,ref,ws,boundary,args,kernel=await setup(tmp_path)
    await kernel.dispatch_once()
    r=kernel.adopt_reconciled(contract_id=805,buy_price=Decimal('0.55'))
    assert r['proposal_ask']==Decimal(1) and r['proposal_ask']!=Decimal('0.55')
    assert kernel.contract_id==805
    row=con.execute('SELECT stake FROM contract_stake WHERE contract_id=805').fetchone()
    assert row is not None and Decimal(row[0])==Decimal('0.55'), row
    con.close()
