import sqlite3
import pytest
from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.risk.forex_control import set_kill
from test_forex_demo_reservation import setup
from test_forex_decision_evidence import NOW
from test_deriv_new_demo_readonly import Harness


def persistent(kwargs):
    kwargs=dict(kwargs);kwargs.pop('session_start_ms');kwargs.pop('control_session_id')
    kwargs['persistent_risk']=True
    return kwargs


# v22x36za (o dono + decisão registrada itens 1-3): 'loss' saiu deste
# teste de NEGACAO - o limite diario NAO bloqueia mais a DEMO (segue
# registrado via loss_latched); o teste novo abaixo afirma a nova regra.
# v22x36zb (auditoria pos-v4, ordem 01:57): 'pause' sai tambem - desde o
# v22x36q a pausa por streak NUNCA bloqueia a DEMO e este caso so passava
# pelo motivo errado (active_pair: o 1o intent seguia no par; provado por
# probe isolado, ValueError active_pair). O teste novo abaixo afirma a
# regra no caminho persistente: pausa pre-gravada NAO nega apos restart.
@pytest.mark.asyncio
@pytest.mark.parametrize('guard',['kill','missing','changed_key'])
async def test_preparation_restart_uses_persistent_risk_not_caller_window(tmp_path,guard):
    args,con,h,port,kwargs=setup(tmp_path);kwargs=persistent(kwargs)
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    sid,start=con.execute('SELECT control_session_id,session_start_ms FROM forex_risk_sessions').fetchone()
    if guard=='kill':set_kill(con,sid,NOW,True)
    elif guard=='loss':con.execute("UPDATE order_intents SET state='settled',settle_profit='-10',settle_epoch=?,settle_digest='synthetic',settle_status='lost'",(NOW//1000,))
    elif guard=='pause':con.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=? WHERE session_id=?',(NOW+3600000,sid))
    elif guard=='missing':con.execute('DELETE FROM forex_control WHERE session_id=?',(sid,))
    else:kwargs['local_key']=b'y'*32
    await port.close();con.close()
    con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    h=Harness();port=h.adapter();await port.connect_and_verify()
    kwargs.update(conn=con,quote_port=port)
    try:
        with pytest.raises(ValueError):await prepare_demo_reservation(**kwargs)
        assert con.execute('SELECT control_session_id,session_start_ms FROM forex_risk_sessions').fetchone()==(sid,start)
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
        assert all('buy' not in request for socket in h.sockets for request in socket.sent)
    finally:await port.close();con.close()


@pytest.mark.asyncio
async def test_restart_com_pausa_pre_gravada_nao_nega_na_demo(tmp_path):
    # v22x36zb (auditoria pos-v4, ordem 01:57): espelho do
    # test_guards_pausa_automatica_nao_negam_dispatch_na_demo no caminho
    # persistente - uma pause_until_ms JA gravada (estado legado) NAO nega
    # a reserva apos o restart; o intent do 1o boot e removido para a 2a
    # reserva nao colidir na chave do par (active_pair).
    args,con,h,port,kwargs=setup(tmp_path);kwargs=persistent(kwargs)
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    sid,start=con.execute('SELECT control_session_id,session_start_ms FROM forex_risk_sessions').fetchone()
    con.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=? WHERE session_id=?',(NOW+3600000,sid))
    con.execute('DELETE FROM order_intents')
    await port.close();con.close()
    con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    h=Harness();port=h.adapter();await port.connect_and_verify()
    kwargs.update(conn=con,quote_port=port)
    try:
        result=await prepare_demo_reservation(**kwargs)
        assert result['status']=='local_intent_reserved_no_dispatch'
        assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==1
        assert con.execute('SELECT streak,pause_until_ms FROM forex_streak_state WHERE session_id=?',(sid,)).fetchone()==(5,NOW+3600000)
        assert all('buy' not in request for socket in h.sockets for request in socket.sent)
    finally:await port.close();con.close()


@pytest.mark.asyncio
async def test_restart_com_perda_diaria_registra_latch_sem_negar_na_demo(tmp_path):
    # v22x36za (o dono + decisão registrada itens 1-3): o restart NAO
    # esconde a perda diaria anterior - o loss_latched segue REGISTRADO -
    # mas na DEMO o limite diario NUNCA bloqueia a reserva. A 1a reserva
    # so serve para obter o escopo real (dot-<hmac>); o intent e trocado
    # por uma perda settled de -10 para a 2a nao colidir na chave.
    args,con,h,port,kwargs=setup(tmp_path);kwargs=persistent(kwargs)
    from engine.risk.manager import RiskManager,RiskLimits
    from engine.risk.forex_stake_cfg import cfg_do_env
    risk10=lambda:RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True,forex_cfg=cfg_do_env({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD':'10'}))  # limite diario 10 EXPLICITO (padrao e sem limite)
    kwargs['risk']=risk10()
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    sid,start=con.execute('SELECT control_session_id,session_start_ms FROM forex_risk_sessions').fetchone()
    scope=con.execute('SELECT scope FROM order_intents').fetchone()[0]
    con.execute('DELETE FROM order_intents')
    con.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES('prior',?,99,'p0',1,?,'settled','-10',?,'synthetic','lost')",(scope,start,start//1000))
    await port.close();con.close()
    con=sqlite3.connect(tmp_path/'local.sqlite',isolation_level=None)
    h=Harness();port=h.adapter();await port.connect_and_verify()
    kwargs.update(conn=con,quote_port=port)
    try:
        # limite diario MANUAL (10) configurado bloqueia a reserva (ordem do dono 03:10)
        with pytest.raises(ValueError,match='forex_daily_net_loss_limit'):await prepare_demo_reservation(**kwargs)
        assert con.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==0
        assert con.execute('SELECT loss_latched FROM forex_control WHERE session_id=?',(sid,)).fetchone()[0]==1
        assert con.execute('SELECT control_session_id,session_start_ms FROM forex_risk_sessions').fetchone()==(sid,start)
        assert all('buy' not in request for socket in h.sockets for request in socket.sent)
    finally:await port.close();con.close()


@pytest.mark.asyncio
async def test_context_mutation_inside_reserve_is_denied_atomically(tmp_path):
    args,con,h,port,kwargs=setup(tmp_path);kwargs=persistent(kwargs)
    real=kwargs['risk'].reserve_forex_intent
    def mutate(*a,**kw):
        con.execute('UPDATE forex_risk_sessions SET session_start_ms=session_start_ms+1')
        return real(*a,**kw)
    kwargs['risk'].reserve_forex_intent=mutate
    await port.connect_and_verify()
    try:
        with pytest.raises(ValueError,match='context_changed_before_reservation'):
            await prepare_demo_reservation(**kwargs)
        assert con.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
        assert all('buy' not in request for socket in h.sockets for request in socket.sent)
    finally:await port.close();con.close()


@pytest.mark.asyncio
async def test_persistent_mode_rejects_supplied_window_before_proposal(tmp_path):
    args,con,h,port,kwargs=setup(tmp_path);kwargs['persistent_risk']=True
    try:
        with pytest.raises(ValueError,match='rejects_caller_window'):
            await prepare_demo_reservation(**kwargs)
        assert h.sockets==[]
    finally:con.close()


@pytest.mark.asyncio
async def test_disabled_persistent_mode_still_touches_nothing():
    result=await prepare_demo_reservation(persistent_risk=True)
    assert result['status']=='disabled' and result['orders_sent']==0
