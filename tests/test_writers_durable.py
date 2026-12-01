import csv
import importlib
import io
import json
import os
import subprocess
import sys
import textwrap
import threading
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.ops import durable_json as dj
from engine.ops.secret_store import SecretStore
from engine.ops.setup_state import SetupState

REPO = Path(__file__).resolve().parents[1]


def child(body):
    e = dict(os.environ, PYTHONPATH=str(REPO))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(body)], env=e,
                          cwd=str(REPO), timeout=60).returncode


def tmps(d):
    return [p.name for p in Path(d).iterdir() if p.name.endswith(dj.TMP_SUFFIX)]


# ---------- secret_store ----------
def store(tmp_path):
    return SecretStore(tmp_path / "s", protect=lambda b: b"P" + b,
                       unprotect=lambda b: b[1:])


def test_secret_store_roundtrip_overwrite_delete_and_names_ignore_locks(tmp_path):
    s = store(tmp_path)
    s.store("api", "v1")
    s.store("api", "v2")
    assert s.load("api") == "v2" and s.names() == ["api"]
    assert not tmps(tmp_path / "s")
    assert s.delete("api") is True and s.delete("api") is False
    assert s.load("api") is None and s.names() == []


def test_secret_store_kill_before_replace_keeps_old_and_cleans_exact_orphan(tmp_path):
    s = store(tmp_path)
    s.store("api", "old")
    rc = child(f"""
        import os
        from engine.ops.secret_store import SecretStore
        from engine.ops import durable_json as dj
        s = SecretStore({str(tmp_path / 's')!r}, protect=lambda b: b"P" + b, unprotect=lambda b: b[1:])
        os.replace = lambda a, b: os._exit(9)
        s.store("api", "new")
    """)
    assert rc == 9
    assert s.load("api") == "old"
    assert len(tmps(tmp_path / "s")) == 1
    s.store("api", "new")
    assert not tmps(tmp_path / "s") and s.load("api") == "new"


def test_secret_store_write_failure_does_not_double_close_fd(tmp_path, monkeypatch):
    s = store(tmp_path)
    closed = []
    real = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real(fd))[1])
    monkeypatch.setattr(dj.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(OSError):
        s.store("api", "x")
    monkeypatch.undo()
    assert len(closed) == len(set(closed))            # nenhum fd fechado duas vezes
    assert s.load("api") is None and not tmps(tmp_path / "s")


def test_secret_store_concurrent_stores_same_name_do_not_collide(tmp_path):
    s = store(tmp_path)
    errs = []

    def w(k):
        try:
            for i in range(30):
                s.store("api", f"{k}-{i}")
        except Exception as exc:              # noqa: BLE001
            errs.append(exc)
    th = [threading.Thread(target=w, args=(k,)) for k in range(3)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert not errs and s.load("api").split("-")[0] in "012"
    assert not tmps(tmp_path / "s")


def test_secret_store_delete_reports_dir_sync_failure(tmp_path, monkeypatch):
    s = store(tmp_path)
    s.store("api", "x")
    monkeypatch.setattr(dj, "_sync_dir", lambda d: (_ for _ in ()).throw(OSError(5, "io")))
    with pytest.raises(dj.DurabilityUnknown):
        s.delete("api")
    assert s.load("api") is None


def test_secret_store_symlink_still_refused(tmp_path):
    s = store(tmp_path)
    (tmp_path / "x.dpapi").write_bytes(b"Pz")
    (tmp_path / "s" / "api.dpapi").symlink_to(tmp_path / "x.dpapi")
    with pytest.raises(ValueError):
        s.load("api")
    assert s.delete("api") is False and (tmp_path / "x.dpapi").exists()


# ---------- setup_state ----------
def test_setup_state_roundtrip_and_kill_keeps_previous_state(tmp_path):
    p = tmp_path / "st" / "setup.json"
    st = SetupState(p)
    st.mark("deriv_demo", "ok", proof="teste_ok", now=1700000000)
    assert st.status()["deriv_demo"]["status"] == "ok"
    rc = child(f"""
        import os
        from engine.ops.setup_state import SetupState
        st = SetupState({str(p)!r})
        os.replace = lambda a, b: os._exit(9)
        st.mark("google", "falha", reason="x", now=1700000001)
    """)
    assert rc == 9
    assert SetupState(p).status()["deriv_demo"]["status"] == "ok"
    assert SetupState(p).status()["google"]["status"] == "pendente"
    st.mark("google", "falha", reason="x", now=1700000001)
    assert not tmps(p.parent)


def test_setup_state_write_failure_no_double_close(tmp_path, monkeypatch):
    p = tmp_path / "setup.json"
    st = SetupState(p)
    closed = []
    real = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real(fd))[1])
    monkeypatch.setattr(dj.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(OSError):
        st.mark("google", "falha", reason="x", now=1700000001)
    monkeypatch.undo()
    assert len(closed) == len(set(closed)) and not tmps(tmp_path)


# ---------- public_capture ----------
def load_pc():
    try:
        return importlib.import_module("engine.relay.public_capture")
    except ImportError:
        pass
    stubs = {
        "websockets": types.ModuleType("websockets"),
        "websockets.exceptions": types.SimpleNamespace(InvalidStatus=Exception, WebSocketException=Exception),
        "engine.models": types.SimpleNamespace(Candle=object),
        "engine.relay.guarded_runner": types.SimpleNamespace(
            GuardedRunner=object, GuardedRunnerConfig=object, GuardedRunnerError=Exception),
        "engine.relay.resource_guard": types.SimpleNamespace(ResourceGuard=object),
        "engine.storage": types.ModuleType("engine.storage"),
        "engine.storage.db": types.ModuleType("engine.storage.db"),
    }
    stubs["websockets"].WebSocketClientProtocol = object
    stubs["engine.storage"].db = stubs["engine.storage.db"]
    for k, v in stubs.items():
        sys.modules.setdefault(k, v)
    return importlib.import_module("engine.relay.public_capture")


def test_public_capture_csv_and_provenance_durable_no_capture_tmp(tmp_path):
    pc = load_pc()
    dbp = tmp_path / "cap.db"
    candles = [SimpleNamespace(symbol="R_100", granularity_s=60, epoch=1700000000 + i,
                               open=1.5, high=2.0, low=1.0, close=1.7) for i in range(3)]
    pc._save_csv(candles, dbp)
    pc._save_provenance(SimpleNamespace(to_json=lambda: json.dumps({"a": "ç"})), dbp)
    rows = list(csv.reader(io.StringIO((tmp_path / "cap.csv").read_bytes().decode())))
    assert rows[0][0] == "symbol" and len(rows) == 4
    assert json.loads((tmp_path / "cap.provenance.json").read_text()) == {"a": "ç"}
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".capture-")]
    assert not tmps(tmp_path)
    assert b"\r\n" in (tmp_path / "cap.csv").read_bytes()       # newline="" preservado


def test_public_capture_symlink_refused_and_kill_keeps_old(tmp_path):
    pc = load_pc()
    real = tmp_path / "real.csv"
    real.write_text("x")
    (tmp_path / "cap.csv").symlink_to(real)
    with pytest.raises(pc.PathError):
        pc._atomic_text(tmp_path / "cap.csv", lambda s: s.write("y"))
    assert real.read_text() == "x"
    out = tmp_path / "o.json"
    pc._atomic_text(out, lambda s: s.write('{"v":"old"}'))
    rc = child(f"""
        import os, sys, types
        sys.path.insert(0, {str(REPO / 'tests')!r})
        from test_writers_durable import load_pc
        pc = load_pc()
        os.replace = lambda a, b: os._exit(9)
        from pathlib import Path
        pc._atomic_text(Path({str(out)!r}), lambda s: s.write('{{"v":"new"}}'))
    """)
    assert rc == 9 and json.loads(out.read_text()) == {"v": "old"}
