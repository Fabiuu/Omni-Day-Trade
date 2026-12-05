import sqlite3
import pytest
from engine.execution.executor import install_intent_schema
from engine.risk.forex_persistent_session import load_or_create_risk_context
from engine.risk.forex_control import set_kill
from test_forex_session_net_risk import risk

DAY=86400000
PAIRS={p:'dot-'+'a'*32+':forex:'+p for p in ('frxEURUSD','frxGBPUSD','frxUSDJPY')}


def db(path):
    c=sqlite3.connect(path,isolation_level=None);install_intent_schema(c);return c


def test_reopen_keeps_original_window_and_kill_pause_latch(tmp_path):
    path=tmp_path/'risk.sqlite';c=db(path)
    original=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+1000)
    set_kill(c,original.control_session_id,DAY+2000,True)
    c.execute('UPDATE forex_control SET loss_latched=1')
    c.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=?',(DAY+3600000,))
    c.close();c=db(path)
    restored=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+3000)
    assert restored==original and restored.session_start_ms==DAY+1000
    assert c.execute('SELECT kill,loss_latched FROM forex_control').fetchone()==(1,1)
    assert c.execute('SELECT streak,pause_until_ms FROM forex_streak_state').fetchone()==(5,DAY+3600000)
    assert c.execute('PRAGMA synchronous').fetchone()[0]==2
    assert c.execute('PRAGMA quick_check').fetchall()==[('ok',)]
    c.close()


# v22x36za (o dono + decisão registrada item 3): o restart NAO esconde
# a perda diaria anterior - o loss_latched segue REGISTRADO - mas na DEMO o
# limite diario NUNCA bloqueia a reserva (o teste original exigia o bloqueio
# com 'loss_latched'; regra nova da decisão registrada.
def test_new_restart_registra_perda_diaria_sem_bloquear_na_demo(tmp_path):
    path=tmp_path/'risk.sqlite';c=db(path)
    ctx=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+1000)
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'fixture',1,?,'settled','-10',?,'digest','lost')",('loss',PAIRS['frxEURUSD'],DAY+2000,DAY//1000+3))
    c.close();c=db(path)
    restored=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+5000)
    from engine.risk.manager import RiskManager,RiskLimits
    from engine.risk.forex_stake_cfg import cfg_do_env
    risk10=lambda:RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True,forex_cfg=cfg_do_env({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD':'10'}))  # limite diario 10 EXPLICITO (padrao e sem limite)
    # limite diario MANUAL (10) configurado: a perda de hoje bloqueia a reserva (ordem do dono 03:10)
    with pytest.raises(ValueError,match='forex_daily_net_loss_limit'):
        risk10().reserve_forex_intent(c,pair_scopes=dict(restored.pair_scopes),session_start_ms=restored.session_start_ms,
            day_start_ms=DAY,symbol='frxGBPUSD',decision_id=2,proposal_id='fixture2',created_ms=DAY+6000,
            control_session_id=restored.control_session_id)
    assert c.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    assert c.execute('SELECT loss_latched FROM forex_control WHERE session_id=?',(restored.control_session_id,)).fetchone()[0]==1
    c.close()


def test_orphaned_intents_are_not_silently_adopted(tmp_path):
    c=db(tmp_path/'risk.sqlite')
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state) VALUES('unknown',?,1,'fixture',1,?,'unknown')",(PAIRS['frxEURUSD'],DAY+1000))
    with pytest.raises(ValueError,match='context_migration'):
        load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+2000)
    assert c.execute("SELECT state FROM order_intents").fetchone()[0]=='unknown'
    c.close()


@pytest.mark.parametrize('change',['mixed','legacy','booltime','rewind','tamper'])
def test_invalid_or_conflicting_context_refused(tmp_path,change):
    c=db(tmp_path/'risk.sqlite');pairs=dict(PAIRS);now=DAY+1000
    if change in ('rewind','tamper'):
        load_or_create_risk_context(c,pair_scopes=pairs,now_ms=now)
        if change=='rewind':now-=1
        else:c.execute('UPDATE forex_risk_sessions SET session_start_ms=?',(now+1,))
    elif change=='mixed':pairs['frxEURUSD']=pairs['frxEURUSD'].replace('a'*32,'b'*32)
    elif change=='legacy':pairs['frxEURUSD']='vrtc-legacy'
    else:now=True
    with pytest.raises(ValueError):load_or_create_risk_context(c,pair_scopes=pairs,now_ms=now)
    c.close()


def test_interrupted_initializer_resumes_without_reset(tmp_path,monkeypatch):
    from engine.risk import forex_persistent_session as mod
    c=db(tmp_path/'risk.sqlite');actual=mod.install_streak
    monkeypatch.setattr(mod,'install_streak',lambda *a:(_ for _ in ()).throw(RuntimeError('simulated interruption')))
    with pytest.raises(RuntimeError):load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+1000)
    c.execute('UPDATE forex_control SET kill=1')
    monkeypatch.setattr(mod,'install_streak',actual)
    restored=load_or_create_risk_context(c,pair_scopes=PAIRS,now_ms=DAY+3000)
    assert restored.session_start_ms==DAY+1000
    assert c.execute('SELECT kill FROM forex_control').fetchone()[0]==1
    assert c.execute('SELECT count(*) FROM forex_streak_state').fetchone()[0]==1
    c.close()
