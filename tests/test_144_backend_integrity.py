import gzip
import sqlite3
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from engine.jobs.backup import export_database
from engine.api.private_server import create_private_app


def test_backup_restores_live_wal_committed_rows(tmp_path):
    src = tmp_path / "live.db"
    conn = sqlite3.connect(src)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE evidence (v TEXT)")
    conn.commit()
    conn.execute("INSERT INTO evidence VALUES ('committed-in-wal')")
    conn.commit()
    backup = export_database(str(src), str(tmp_path / "backups"))
    restored = tmp_path / "restored.db"
    restored.write_bytes(gzip.decompress(backup.read_bytes()))
    with sqlite3.connect(restored) as check:
        assert check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert check.execute("SELECT v FROM evidence").fetchone()[0] == "committed-in-wal"
    conn.close()


def test_invalid_retention_rejected(tmp_path):
    src = tmp_path / "x.db"
    sqlite3.connect(src).close()
    with pytest.raises(ValueError):
        export_database(str(src), str(tmp_path), keep=0)


def test_private_dashboard_denies_remote_and_does_not_trust_forwarded_ip():
    with TestClient(create_private_app(), client=("203.0.113.9", 5000)) as client:
        assert client.get("/mode", headers={"x-forwarded-for": "127.0.0.1"}).status_code == 403


def test_private_dashboard_requires_token_when_configured():
    with TestClient(create_private_app(token="x" * 32), client=("127.0.0.1", 5000)) as client:
        assert client.get("/mode").status_code == 401
        assert client.get("/mode", headers={"Authorization": "Bearer " + "x" * 32}).status_code != 401
