"""A stale PID file cannot authorize terminating an unrelated process."""
from types import SimpleNamespace
from scripts import launcher_demo_continuo as L


def config(tmp_path):
    return SimpleNamespace(work_root=tmp_path,runner_root=tmp_path/'app',stop_port=8137)


def args(cfg):
    return [L._python_sem_console(),'-I','-B','-u','-c',
            'import sys;from engine.application import forex_demo_stop_server as m;m.main(sys.argv[2:])',
            str(cfg.runner_root),'--work-root',str(cfg.work_root),'--port','8137']


def test_pid_file_alone_cannot_kill(tmp_path):
    cfg=config(tmp_path); (tmp_path/'stop-server.pid').write_text('654321')
    killed=[]
    assert not L._stop_server_reap_proprio(cfg,args_reader=lambda pid:['unrelated'],terminate=killed.append)
    assert killed==[]


def test_exact_own_child_reaped_and_port_checked(tmp_path,monkeypatch):
    cfg=config(tmp_path); (tmp_path/'stop-server.pid').write_text('654321')
    monkeypatch.setattr(L,'_registra',lambda *a:None)
    killed=[]
    assert L._stop_server_reap_proprio(cfg,args_reader=lambda pid:args(cfg),terminate=killed.append,porta_livre=lambda p:True)
    assert killed==[654321]
    assert not (tmp_path/'stop-server.pid').exists()


def test_changed_pid_identity_never_killed(tmp_path):
    cfg=config(tmp_path); (tmp_path/'stop-server.pid').write_text('654321')
    identities=iter([args(cfg),['other']]); killed=[]
    assert not L._stop_server_reap_proprio(cfg,args_reader=lambda pid:next(identities),terminate=killed.append)
    assert killed==[]


def test_wrong_root_port_or_binary_never_matches(tmp_path):
    cfg=config(tmp_path)
    for index in (0,6,8,10):
        a=args(cfg);a[index]='different'
        assert not L._stop_child_matches(a,cfg)


def test_port_occupied_by_unknown_still_refuses(tmp_path):
    cfg=config(tmp_path)
    assert L._stop_server_sobe(cfg,porta_livre=lambda p:False,reap=lambda c:False)==(None,'porta_ocupada')
