"""Prova multiprocesso (Linux) do DemoOwnerStop: o kill persistido por um
processo e lido de volta por OUTRO processo (interprete Python separado) que
abre o mesmo arquivo SQLite, constroi um novo owner e herda o latch de STOP
no proprio StopWriteBoundary (bytes locais bloqueados).

A prova em Windows segue PENDENTE (documentada no Diario): o mecanismo e
SQLite + arquivo, mas locking/permissions diferem entre sistemas.
"""
import asyncio
import json
import os
import subprocess
import sys

import pytest

from engine.application.forex_demo_owner_stop import create_demo_stop_command
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from test_forex_demo_dispatch_ledger import reserved
from test_forex_decision_evidence import NOW

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD_SRC = r'''
import asyncio, json, sqlite3, sys
db, session = sys.argv[1], sys.argv[2]
sys.path.insert(0, {repo!r})
sys.path.insert(0, {repo!r} + "/tests")
from engine.data.deriv_demo_write_boundary import StopWriteBoundary, WriteBoundaryError
from engine.application.forex_demo_owner_stop import create_demo_stop_command
from test_deriv_demo_write_boundary import socket

async def main():
    con = sqlite3.connect(db, isolation_level=None)
    con.execute("PRAGMA synchronous=FULL")
    kill = con.execute(
        "SELECT kill FROM forex_control WHERE session_id=?", (session,)
    ).fetchone()[0]
    journal = con.execute(
        "SELECT count(*) FROM journal WHERE kind='forex_owner_stop'"
    ).fetchone()[0]
    boundary = StopWriteBoundary()
    owner = create_demo_stop_command(
        enabled=True, boundary=boundary, conn=con,
        control_session_id=session, utc_ms=lambda: 0,
    )
    ws = socket()
    blocked = ""
    try:
        await boundary.write_once(
            ws=ws, text="cross-process-should-not-go",
            final_guard=lambda: True, persist_unknown=lambda: True,
        )
    except WriteBoundaryError as exc:
        blocked = str(exc)
    print(json.dumps(dict(
        kill=kill, journal=journal, blocked=blocked,
        sent=len(ws.transport.sent), owner_type=type(owner).__name__,
    )))
    con.close()

asyncio.run(main())
'''


@pytest.mark.asyncio
async def test_kill_persisted_by_one_process_is_loaded_and_blocks_bytes_in_another(tmp_path):
    con, ctx, _, _ = await reserved(tmp_path)
    con.execute(
        'CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,ts INTEGER NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL)'
    )
    boundary = StopWriteBoundary()
    stop = create_demo_stop_command(
        enabled=True, boundary=boundary, conn=con,
        control_session_id=ctx.control_session_id, utc_ms=lambda: NOW,
    )
    result = await stop()
    assert result['stopped'] is True and result['persistent_kill'] is True
    con.close()

    db_path = str(tmp_path / 'local.sqlite')
    env = dict(os.environ)
    env['PYTHONPATH'] = REPO + os.pathsep + os.path.join(REPO, 'tests') + os.pathsep + env.get('PYTHONPATH', '')
    proc = subprocess.run(
        [sys.executable, '-c', CHILD_SRC.format(repo=REPO), db_path, ctx.control_session_id],
        capture_output=True, text=True, timeout=60, env=env, cwd=REPO,
    )
    assert proc.returncode == 0, proc.stderr
    proof = json.loads(proc.stdout.strip().splitlines()[-1])
    assert proof['kill'] == 1
    assert proof['journal'] == 1
    assert proof['owner_type'] == 'DemoOwnerStop'
    assert proof['blocked'] == 'stopped'
    assert proof['sent'] == 0


@pytest.mark.asyncio
async def test_second_process_concurrent_during_stop_sees_committed_kill(tmp_path):
    # Leitura concorrente: enquanto o processo pai persiste, um segundo processo
    # abre o mesmo arquivo e, apos o commit (autocommit), le kill=1 sem erro de lock.
    con, ctx, _, _ = await reserved(tmp_path)
    con.execute(
        'CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,ts INTEGER NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL)'
    )
    boundary = StopWriteBoundary()
    stop = create_demo_stop_command(
        enabled=True, boundary=boundary, conn=con,
        control_session_id=ctx.control_session_id, utc_ms=lambda: NOW,
    )
    await stop()
    db_path = str(tmp_path / 'local.sqlite')
    env = dict(os.environ)
    env['PYTHONPATH'] = REPO + os.pathsep + env.get('PYTHONPATH', '')
    reader = (
        "import sqlite3,sys,json;"
        "c=sqlite3.connect(sys.argv[1],isolation_level=None,timeout=10);"
        "c.execute('PRAGMA busy_timeout=10000');"
        "print(json.dumps(c.execute('SELECT kill FROM forex_control WHERE session_id=?',(sys.argv[2],)).fetchone()))"
    )
    proc = subprocess.run(
        [sys.executable, '-c', reader, db_path, ctx.control_session_id],
        capture_output=True, text=True, timeout=60, env=env, cwd=REPO,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.strip()) == [1]
    con.close()
