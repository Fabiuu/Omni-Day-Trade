import os, threading, time
import pytest
from engine.ops.demo_guard import RealModeBlocked
from engine.launcher.controller import Launcher, SingleInstance, AlreadyRunning
from engine.launcher import __main__ as entry


def idle(stop):
    while not stop.wait(0.01):
        pass


def test_real_blocked(tmp_path):
    for env in ("real", "", None, "prod"):
        with pytest.raises(RealModeBlocked):
            Launcher(idle, tmp_path / "l", environment=env)


def test_single_instance_and_stale(tmp_path):
    p = tmp_path / "l"
    a = SingleInstance(p, pid=111, alive=lambda x: True).acquire()
    with pytest.raises(AlreadyRunning):
        SingleInstance(p, pid=222, alive=lambda x: True).acquire()
    a.release()
    assert not p.exists()
    p.write_text("999")  # trava velha: processo morto
    b = SingleInstance(p, pid=222, alive=lambda x: False).acquire()
    assert b.held
    b.release()
    p.write_text("lixo")
    SingleInstance(p, pid=1, alive=lambda x: True).acquire().release()


def test_close_hides_keeps_worker_then_quit_clean(tmp_path):
    vis, done = [], []
    def on_status(status, *, state, error_class):
        done.append((status, state, error_class))
    L = Launcher(idle, tmp_path / "l", on_visibility=vis.append, on_status=on_status)
    L.start()
    assert L.state == "running" and L.worker_alive
    assert L.on_window_close() is False and L.window_visible  # sem tray: não esconde
    L.tray_ok = True
    assert L.on_window_close() is True
    assert not L.window_visible and L.worker_alive and L.state == "running"
    L.on_open()
    assert L.window_visible and vis == [False, True] and len(vis)==2
    assert L.quit() is True
    assert L.state == "stopped" and not L.worker_alive
    assert not (tmp_path / "l").exists()
    # Exact status sequence: running -> stopping -> stopped
    assert len(done) == 3
    assert done[0] == ("running", "running", "")
    assert done[1] == ("stopping", "stopping", "")
    assert done[2] == ("stopped", "stopped", "")
    assert L.quit() is True  # idempotente


def test_second_launcher_refused_until_quit(tmp_path):
    a = Launcher(idle, tmp_path / "l"); a.start()
    b = Launcher(idle, tmp_path / "l")
    with pytest.raises(AlreadyRunning):
        b.start()
    assert b.state == "stopped"
    a.quit()
    b.start(); b.quit()


def test_worker_error_class_only(tmp_path):
    def boom(stop): raise ValueError("segredo-xyz")
    L = Launcher(boom, tmp_path / "l"); L.start()
    time.sleep(0.1)
    assert L.error_class == "ValueError" and "segredo" not in repr(vars(L))
    L.quit()


def test_stuck_worker_reports_unclean(tmp_path):
    ev = threading.Event()
    L = Launcher(lambda s: ev.wait(2), tmp_path / "l", stop_timeout=0.05)
    L.start()
    try:
        assert L.quit() is False
        assert L.state == "stopping" and L.worker_alive
        assert L.clean_exit is False and (tmp_path / "l").exists()
    finally:
        ev.set()
        L._thread.join(2)
        assert L.quit() is True
    assert L.state == "stopped" and not L.worker_alive
    assert L.clean_exit is False and not (tmp_path / "l").exists()


def test_entry_runs_and_quits_via_tray(tmp_path):
    class FakeTray:
        def __init__(s, tip, on_open, on_quit): s.q = on_quit
        def run(s, on_ready): on_ready(True); s.q(); return True
        def stop(s): s.stopped = True
    assert entry.main(["--data-dir", str(tmp_path)], work=idle, tray_factory=FakeTray) == 0
    assert not (tmp_path / "omnidayt.lock").exists()


def test_entry_refuses_real(tmp_path):
    assert entry.main(["--data-dir", str(tmp_path), "--environment", "real"],
                      tray_factory=object) == 2
    assert not (tmp_path / "omnidayt.lock").exists()


def test_no_autostart_code():
    import pathlib, re
    src = "".join(p.read_text() for p in pathlib.Path("engine/launcher").glob("*.py"))
    assert not re.search(r"winreg|CurrentVersion|schtasks|shell:startup", src)


def test_restart_after_quit(tmp_path):
    L = Launcher(idle, tmp_path / "l")
    L.start(); L.quit()
    L.start()
    assert L.state == "running" and L.worker_alive
    with pytest.raises(RuntimeError):
        L.start()  # sem segundo worker
    L.quit()


def test_worker_exits_on_its_own_quit_still_clean(tmp_path):
    L = Launcher(lambda s: None, tmp_path / "l")
    L.start(); time.sleep(0.05)
    assert not L.worker_alive
    assert L.quit() is True and not (tmp_path / "l").exists()


def test_concurrent_quit_calls(tmp_path):
    L = Launcher(idle, tmp_path / "l"); L.start()
    res = []
    ts = [threading.Thread(target=lambda: res.append(L.quit())) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert L.state == "stopped" and not (tmp_path / "l").exists()
    assert all(r in (True, False) for r in res) and True in res


def test_unclean_quit_releases_lock_but_flags(tmp_path):
    # Proposta pendente: trava so e liberada depois do fim do recurso vivo.
    ev = threading.Event()
    L = Launcher(lambda s: ev.wait(2), tmp_path / "l", stop_timeout=0.05)
    L.start()
    try:
        assert L.quit() is False and L.clean_exit is False
        assert L.state == "stopping" and L.worker_alive
        assert (tmp_path / "l").exists()
    finally:
        ev.set()
        L._thread.join(2)
        assert L.quit() is True
    assert L.state == "stopped" and not L.worker_alive
    assert L.clean_exit is False and not (tmp_path / "l").exists()


def test_second_entry_exit_4(tmp_path):
    ev = threading.Event()
    seen = []
    class T:
        def __init__(s, tip, on_open, on_quit): s.q = on_quit
        def run(s, on_ready):
            seen.append(entry.main(["--data-dir", str(tmp_path)], work=idle, tray_factory=T2))
            s.q()
        def stop(s): pass
    class T2(T):
        def run(s, on_ready): raise AssertionError("não deveria abrir bandeja")
    entry.main(["--data-dir", str(tmp_path)], work=idle, tray_factory=T)
    assert seen == [4]


def test_tray_add_failure_never_hides(tmp_path):
    """NIM_ADD falhou: tray_ok fica False, X não esconde, sai com erro 6."""
    box = {}
    class Bad:
        def __init__(s, tip, on_open, on_quit): pass
        def run(s, on_ready):
            on_ready(False)
            box["close"] = box["app"].on_window_close()
            return False
        def stop(s): pass
    real = entry.Launcher
    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); box["app"] = self
    entry.Launcher = Spy
    try:
        rc = entry.main(["--data-dir", str(tmp_path)], work=idle, tray_factory=Bad)
    finally:
        entry.Launcher = real
    assert rc == 6 and box["close"] is False and box["app"].window_visible
    assert not (tmp_path / "omnidayt.lock").exists()


def test_tray_ok_only_after_ready(tmp_path):
    box = {}
    class T:
        def __init__(s, tip, on_open, on_quit): pass
        def run(s, on_ready):
            box["before"] = box["app"].tray_ok
            on_ready(True)
            box["after"] = box["app"].tray_ok
            return True
        def stop(s): pass
    real = entry.Launcher
    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); box["app"] = self
    entry.Launcher = Spy
    try:
        assert entry.main(["--data-dir", str(tmp_path)], work=idle, tray_factory=T) == 0
    finally:
        entry.Launcher = real
    assert box["before"] is False and box["after"] is True
