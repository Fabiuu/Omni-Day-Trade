import sqlite3
import pytest
from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.execution.executor import install_intent_schema
from engine.risk.forex_control import install_control,set_kill
from engine.risk.forex_streak import install_streak
from test_forex_decision_evidence import fixture,NOW
from test_deriv_new_demo_readonly import Harness
from test_forex_session_net_risk import risk


def setup(tmp_path):
    args=fixture();source=args.pop('conn');con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    source.backup(con);source.close()
    install_intent_schema(con);install_control(con,'s',NOW-1000);install_streak(con,'s')
    h=Harness();port=h.adapter()
    kwargs=dict(enabled=True,conn=con,quote_port=port,risk=risk(),evidence_provider=lambda:dict(args),
        local_key=b'x'*32,session_start_ms=NOW-1000,control_session_id='s')
    return args,con,h,port,kwargs


@pytest.mark.asyncio
async def test_off_touches_no_dependencies():
    class Bomb:
        def __getattribute__(self,name):raise AssertionError('off touched')
    result=await prepare_demo_reservation(conn=Bomb(),quote_port=Bomb(),risk=Bomb(),evidence_provider=Bomb())
    assert result['status']=='disabled' and not result['purchase_allowed']


@pytest.mark.asyncio
async def test_typed_evidence_quote_and_existing_atomic_reservation_only(tmp_path):
    args,con,h,port,kwargs=setup(tmp_path);await port.connect_and_verify()
    try:
        result=await prepare_demo_reservation(**kwargs)
        assert result['status']=='local_intent_reserved_no_dispatch'
        assert not result['execution_allowed'] and not result['purchase_allowed'] and result['orders_sent']==0
        row=con.execute('SELECT proposal_id,ask_price,state,decision_id,scope FROM order_intents').fetchone()
        assert row[:4]==('private-proposal',1,'intent',1)
        assert row[4].startswith('dot-') and 'DOT_FIXTURE' not in row[4]
        assert 'private-proposal' not in str(result)
        # Intent ativa ambigua (sem buy confirmado) bloqueia recompra
        # no par; empilhar e com contrato bought na mesma direcao.
        with pytest.raises(ValueError,match='active_pair'):await prepare_demo_reservation(**kwargs)
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
        assert all('buy' not in r for r in h.sockets[0].sent)
    finally:await port.close();con.close()


# v22x36z (o dono + decisão registrada itens 1-3): 'pause' e
# 'daily_loss' sairam deste teste de NEGACAO - pausa por streak e
# limite diario NAO bloqueiam mais a DEMO; o teste novo abaixo afirma
# a nova regra (reserva passa, nenhum buy sai, latch registrado).
@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['kill','kill_during_quote','source_expired','tokei_during_quote','decision_mutation','atomic_mutation','stopped_quote'])
async def test_guards_rollback_or_deny_no_dispatch(tmp_path,mode):
    args,con,h,port,kwargs=setup(tmp_path);await port.connect_and_verify()
    if mode=='kill':set_kill(con,'s',NOW,True)
    elif mode=='kill_during_quote':h.on_recv=lambda:set_kill(con,'s',NOW,True)
    elif mode=='pause':
        con.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=? WHERE session_id=?',(NOW+3600000,'s'))
    elif mode=='daily_loss':
        await prepare_demo_reservation(**kwargs)
        con.execute("UPDATE order_intents SET state='settled',settle_profit='-10',settle_epoch=?,settle_digest='synthetic',settle_status='lost'",(NOW//1000,))
    elif mode=='source_expired':
        h.on_recv=lambda:args.update(now_ms=NOW+1001)
    elif mode=='tokei_during_quote':
        h.on_recv=lambda:args['role_inputs'].update(broker_market_open=None)
    elif mode=='decision_mutation':
        h.on_recv=lambda:con.execute("UPDATE decisions SET direction='PUT' WHERE id=1")
    elif mode=='atomic_mutation':
        original=kwargs['risk'].reserve_forex_intent
        def mutate(*a,**kw):
            con.execute('UPDATE decisions SET stake=2 WHERE id=1');return original(*a,**kw)
        kwargs['risk'].reserve_forex_intent=mutate
    elif mode=='stopped_quote':h.on_recv=port.stop
    try:
        with pytest.raises(Exception):await prepare_demo_reservation(**kwargs)
        assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==0
        assert not con.in_transaction
        assert all('buy' not in r for ws in h.sockets for r in ws.sent)
        if mode=='daily_loss':assert con.execute("SELECT loss_latched FROM forex_control WHERE session_id='s'").fetchone()[0]==1
    finally:await port.close();con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['pause','daily_loss'])
async def test_guards_pausa_automatica_nao_negam_dispatch_na_demo(tmp_path,mode):
    # v22x36z (o dono + decisão registrada itens 1-3): pausa por
    # streak e limite diario NAO bloqueiam a DEMO - a reserva passa e
    # NENHUM buy sai; o loss_latched segue registrado (observabilidade).
    args,con,h,port,kwargs=setup(tmp_path);await port.connect_and_verify()
    from engine.risk.manager import RiskManager,RiskLimits
    from engine.risk.forex_stake_cfg import cfg_do_env
    risk10=lambda:RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True,forex_cfg=cfg_do_env({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD':'10'}))  # limite diario 10 EXPLICITO (padrao e sem limite)
    if mode=='daily_loss':kwargs['risk']=risk10()
    if mode=='pause':
        con.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=? WHERE session_id=?',(NOW+3600000,'s'))
    else:
        # perda de -10 ja liquidada na sessao (net no teto) ANTES da 2a
        # reserva: o latch arma, mas a reserva NAO pode ser negada. A
        # 1a reserva so serve para obter o escopo real (dot-<hmac>);
        # o intent e removido para a 2a nao colidir na chave.
        await prepare_demo_reservation(**kwargs)
        scope=con.execute('SELECT scope FROM order_intents').fetchone()[0]
        con.execute('DELETE FROM order_intents')
        con.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES('prior',?,99,'p0',1,?,'settled','-10',?,'synthetic','lost')",(scope,NOW-1000,NOW//1000))
    try:
        if mode=='daily_loss':
            # limite diario MANUAL (10) configurado bloqueia a reserva (ordem do dono 03:10)
            with pytest.raises(ValueError,match='forex_daily_net_loss_limit'):await prepare_demo_reservation(**kwargs)
            assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==0
            assert not con.in_transaction
            assert all('buy' not in r for ws in h.sockets for r in ws.sent)
            assert con.execute("SELECT loss_latched FROM forex_control WHERE session_id='s'").fetchone()[0]==1
            return
        await prepare_demo_reservation(**kwargs)
        assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==1
        assert not con.in_transaction
        assert all('buy' not in r for ws in h.sockets for r in ws.sent)
        if mode=='daily_loss':
            assert con.execute("SELECT loss_latched FROM forex_control WHERE session_id='s'").fetchone()[0]==1
    finally:await port.close();con.close()
