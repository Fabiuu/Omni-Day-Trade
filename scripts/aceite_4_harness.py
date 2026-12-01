#!/usr/bin/env python3
import os
import sys
import sqlite3
import tempfile
import shutil
import asyncio
import urllib.request
import urllib.error
import json

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.execution.executor import install_intent_schema
from engine.risk.forex_control import install_control
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from engine.application.forex_demo_owner_stop import DemoOwnerStop, create_demo_stop_command
from engine.application.forex_demo_stop_bridge import DemoStopBridge, create_demo_stop_bridge
from engine.application.forex_demo_stop_server import DemoStopServer, create_demo_stop_server

NOW = 1_800_000_000_000

def make_conn(path):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA synchronous=FULL")
    install_intent_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL)")
    return conn

def run_check(name, fn):
    try:
        fn()
        print(f"{name} PASS")
        return True
    except Exception as e:
        print(f"{name} FAIL: {type(e).__name__}: {e}")
        return False

def check_factories_off_default():
    assert create_demo_stop_command(enabled=False) is None
    assert create_demo_stop_bridge(enabled=False) is None
    assert create_demo_stop_server(enabled=False, bridge=object(), host='127.0.0.1', port=0) is None
    try:
        create_demo_stop_command(enabled=1)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

def check_owner_stop_refuses_missing_control():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.db")
    try:
        conn = make_conn(db_path)
        install_control(conn, 'OTHER', NOW)
        async def run():
            boundary = StopWriteBoundary()
            DemoOwnerStop(boundary=boundary, conn=conn, control_session_id='S1', utc_ms=lambda: NOW)
        asyncio.run(run())
        raise AssertionError("expected ValueError")
    except ValueError as e:
        if "stop_existing_control_required" not in str(e):
            raise
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

def check_owner_stop_persists_kill():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.db")
    conn = make_conn(db_path)
    install_control(conn, 'S1', NOW)
    try:
        async def run():
            boundary = StopWriteBoundary()
            cmd = DemoOwnerStop(boundary=boundary, conn=conn, control_session_id='S1', utc_ms=lambda: NOW)
            result = await cmd()
            expected = dict(stopped=True, persistent_kill=True, environment='demo', orders_retracted=False, execution_allowed=False, purchase_allowed=False)
            assert result == expected, f"got {result}"
        asyncio.run(run())
        kill = conn.execute("SELECT kill FROM forex_control WHERE session_id='S1'").fetchone()[0]
        assert kill == 1, f"kill={kill}"
        cnt = conn.execute("SELECT COUNT(*) FROM journal WHERE kind='forex_owner_stop'").fetchone()[0]
        assert cnt == 1, f"journal count={cnt}"
    finally:
        conn.close()
        shutil.rmtree(tmpdir, ignore_errors=True)

def check_bridge_ack_roundtrip():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.db")
    conn = make_conn(db_path)
    install_control(conn, 'S2', NOW)
    try:
        async def run():
            boundary = StopWriteBoundary()
            cmd = DemoOwnerStop(boundary=boundary, conn=conn, control_session_id='S2', utc_ms=lambda: NOW)
            bridge = DemoStopBridge(stop_command=cmd)
            result = await bridge()
            expected = dict(stopped=True, ack=True, persistent_kill=True, environment='demo', execution_allowed=False, purchase_allowed=False)
            assert result == expected, f"got {result}"
        asyncio.run(run())
    finally:
        conn.close()
        shutil.rmtree(tmpdir, ignore_errors=True)

def check_bridge_refuses_wrong_type():
    try:
        DemoStopBridge(stop_command=object())
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

def check_server_refuses_non_loopback():
    b = DemoStopBridge.__new__(DemoStopBridge)
    try:
        DemoStopServer(bridge=b, host='0.0.0.0', port=0)
        raise AssertionError("expected ValueError for 0.0.0.0")
    except ValueError:
        pass
    try:
        DemoStopServer(bridge=b, host='127.0.0.1', port=-1)
        raise AssertionError("expected ValueError for port -1")
    except ValueError:
        pass

def check_server_http_contract():
    saved_call = DemoStopBridge.__call__
    async def _fake(self):
        return dict(stopped=True, ack=True, persistent_kill=True, environment='demo', execution_allowed=False, purchase_allowed=False)
    DemoStopBridge.__call__ = _fake
    bridge = DemoStopBridge.__new__(DemoStopBridge)
    server = None
    try:
        server = DemoStopServer(bridge=bridge, host='127.0.0.1', port=0)
        server.start()
        port = server.port
        base = f"http://127.0.0.1:{port}"

        req = urllib.request.Request(f"{base}/forex/demo/stop", data=b'', method='POST')
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200, f"status {resp.status}"
            body = json.loads(resp.read().decode())
            expected = dict(stopped=True, ack=True, persistent_kill=True, environment='demo', execution_allowed=False, purchase_allowed=False)
            assert body == expected, f"body {body}"
            cc = resp.headers.get('Cache-Control')
            assert cc == 'no-store', f"Cache-Control {cc}"

        req = urllib.request.Request(f"{base}/nope", data=b'', method='POST')
        try:
            with urllib.request.urlopen(req) as resp:
                raise AssertionError(f"expected 404 got {resp.status}")
        except urllib.error.HTTPError as e:
            assert e.code == 404, f"code {e.code}"
            body = json.loads(e.read().decode())
            assert body == {"detail": "not found"}, f"body {body}"

        req = urllib.request.Request(f"{base}/forex/demo/stop", method='GET')
        try:
            with urllib.request.urlopen(req) as resp:
                raise AssertionError(f"expected 405 got {resp.status}")
        except urllib.error.HTTPError as e:
            assert e.code == 405, f"code {e.code}"
            body = json.loads(e.read().decode())
            assert body == {"detail": "method not allowed"}, f"body {body}"

    finally:
        if server:
            server.stop()
        DemoStopBridge.__call__ = saved_call

def main():
    checks = [
        ("factories_off_default", check_factories_off_default),
        ("owner_stop_refuses_missing_control", check_owner_stop_refuses_missing_control),
        ("owner_stop_persists_kill", check_owner_stop_persists_kill),
        ("bridge_ack_roundtrip", check_bridge_ack_roundtrip),
        ("bridge_refuses_wrong_type", check_bridge_refuses_wrong_type),
        ("server_refuses_non_loopback", check_server_refuses_non_loopback),
        ("server_http_contract", check_server_http_contract),
    ]
    passed = 0
    failed = 0
    for name, fn in checks:
        if run_check(name, fn):
            passed += 1
        else:
            failed += 1
    print(f"RESULT: {passed} PASS, {failed} FAIL")
    return 0 if failed == 0 else 1

if __name__ == '__main__':
    sys.exit(main())
