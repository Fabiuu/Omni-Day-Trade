import sqlite3
from dataclasses import replace
import pytest
from engine.risk.forex_strict_database import provision_demo_risk_database,open_demo_risk_database,RiskProvisionReceipt
from engine.risk.forex_control import set_kill
from test_forex_persistent_session import PAIRS,DAY


def setup(tmp_path):
    path=tmp_path/'risk.sqlite'
    receipt=provision_demo_risk_database(path=path,pair_scopes=PAIRS,now_ms=DAY+1000)
    return path,receipt


def restore(path,receipt,**kw):return open_demo_risk_database(path=path,receipt=receipt,pair_scopes=kw.pop('pair_scopes',PAIRS),now_ms=kw.pop('now_ms',DAY+5000),**kw)


def test_strict_reopen_retains_exact_window_kill_loss_pause(tmp_path):
    path,r=setup(tmp_path);c=restore(path,r)
    set_kill(c,r.context.control_session_id,DAY+2000,True)
    c.execute('UPDATE forex_control SET loss_latched=1')
    c.execute('UPDATE forex_streak_state SET streak=5,pause_until_ms=?',(DAY+3600000,));c.close()
    c=restore(path,r);assert r.context.session_start_ms==DAY+1000
    assert c.execute('SELECT kill,loss_latched FROM forex_control').fetchone()==(1,1)
    assert c.execute('SELECT streak,pause_until_ms FROM forex_streak_state').fetchone()==(5,DAY+3600000)
    c.close()
    # Reopening on another day must not silently clear the latch or roll day.
    c=restore(path,r,now_ms=DAY*2+1000)
    assert c.execute('SELECT utc_day,loss_latched FROM forex_control').fetchone()==(1,1);c.close()


def test_deleted_database_not_recreated(tmp_path):
    path,r=setup(tmp_path);path.unlink()
    with pytest.raises(ValueError,match='missing'):restore(path,r)
    assert not path.exists()


@pytest.mark.parametrize('mode',['empty','other','identity','context','ready','control','streak','events','corrupt','clock','scope','receipt'])
def test_replacement_or_missing_state_never_reprovisions(tmp_path,mode):
    path,r=setup(tmp_path)
    if mode=='empty':path.unlink();path.touch()
    elif mode=='corrupt':path.write_bytes(b'not sqlite')
    elif mode=='other':
        other=tmp_path/'other.sqlite';new=provision_demo_risk_database(path=other,pair_scopes=PAIRS,now_ms=DAY+1000)
        path.unlink();other.rename(path);assert new.database_id!=r.database_id
    elif mode=='receipt':r=replace(r,database_id='a'*32)
    elif mode in ('clock','scope'):pass
    else:
        c=sqlite3.connect(path)
        sql={'identity':'DELETE FROM forex_strict_database','context':'DELETE FROM forex_risk_sessions','ready':'DELETE FROM forex_risk_ready','control':'DELETE FROM forex_control','streak':'DELETE FROM forex_streak_state','events':'DROP TABLE forex_streak_events'}[mode]
        c.execute(sql);c.commit();c.close()
    before=path.read_bytes()
    args={'now_ms':DAY+999} if mode=='clock' else {'pair_scopes':dict(PAIRS,frxEURUSD=PAIRS['frxEURUSD'].replace('a'*32,'b'*32))} if mode=='scope' else {}
    with pytest.raises((ValueError,RuntimeError,sqlite3.Error)):restore(path,r,**args)
    assert path.read_bytes()==before


def test_provision_never_adopts_existing_file_and_restore_needs_external_receipt(tmp_path):
    path,r=setup(tmp_path);before=path.read_bytes()
    with pytest.raises(FileExistsError):provision_demo_risk_database(path=path,pair_scopes=PAIRS,now_ms=DAY+1000)
    with pytest.raises(ValueError):restore(path,object())
    assert path.read_bytes()==before


def test_no_restore_ddl_or_dml(tmp_path,monkeypatch):
    path,r=setup(tmp_path)
    import engine.risk.forex_strict_database as mod
    connect=mod.sqlite3.connect;statements=[]
    def traced(*a,**kw):
        c=connect(*a,**kw);c.set_trace_callback(statements.append);return c
    monkeypatch.setattr(mod.sqlite3,'connect',traced)
    c=restore(path,r);c.close()
    assert statements and not any(s.lstrip().split()[0].upper() in ('CREATE','DROP','INSERT','UPDATE','DELETE','ALTER','REPLACE') for s in statements)


def test_symlink_not_adopted(tmp_path):
    path,r=setup(tmp_path);alias=tmp_path/'alias.sqlite';alias.symlink_to(path)
    with pytest.raises(ValueError,match='symlink'):restore(alias,r)
