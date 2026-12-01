import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from engine.agents import memory_capacity as mc
from engine.ops import backup_durable as d

REPO = Path(__file__).resolve().parents[1]
DDL = """
CREATE TABLE decision_snapshots(decision_id TEXT PRIMARY KEY, operation_id TEXT,
  scope_key TEXT, payload TEXT, payload_sha256 TEXT, captured_ts INTEGER,
  ingested_ts INTEGER);
CREATE TABLE agent_votes(event_id TEXT, decision_id TEXT, agent_id TEXT,
  round_id INTEGER, vote TEXT);
"""
JAN = 1767225600  # 2026-01-01 UTC


class FakeLedger:
    def __init__(self, path=":memory:"):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(DDL)
        self.conn.execute(
            "INSERT INTO decision_snapshots VALUES('d1','o1','s','{}','h',?,?)",
            (JAN + 100, JAN + 101))
        self.conn.execute("INSERT INTO agent_votes VALUES('e1','d1','a1',1,'CALL')")
        self.conn.commit()
        self.t = JAN + 1000

    def clock(self):
        return self.t

    @contextlib.contextmanager
    def _atomic(self):
        yield
        self.conn.commit()


def child(code):
    env = dict(os.environ, PYTHONPATH=str(REPO))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=env,
                          capture_output=True, timeout=60, cwd=str(REPO))


def names(p, hide_lock=True):
    return sorted(x.name for x in Path(p).iterdir()
                  if not (hide_lock and x.name == d.LEASE_NAME))


def test_backup_roundtrip_unchanged_behavior(tmp_path):
    led = FakeLedger()
    m = mc.backup_online(led, str(tmp_path / "bk"))
    assert os.path.exists(m["path"]) and os.path.exists(m["path"] + ".manifest.json")
    assert mc.verify_backup(m["path"] + ".manifest.json")["ok"] is True
    out = tmp_path / "restored.sqlite"
    assert mc.restore_to(m["path"] + ".manifest.json", str(out))["restored"]
    assert [p for p in names(tmp_path) if p.endswith(".part")] == []


def test_backup_leaves_no_part_and_0600(tmp_path):
    m = mc.backup_online(FakeLedger(), str(tmp_path / "bk"))
    assert not [n for n in names(tmp_path / "bk") if n.endswith(".part")]
    if os.name != "nt":
        assert (os.stat(m["path"]).st_mode & 0o777) == 0o600
        assert (os.stat(m["path"] + ".manifest.json").st_mode & 0o777) == 0o600


def test_manifest_is_written_atomically_never_partial(tmp_path):
    """Antes: manifesto aberto no nome final e escrito depois (kill = JSON
    truncado com nome final). Agora: kill no meio nao deixa manifesto."""
    bk = tmp_path / "bk"
    code = f"""
        import os, sys
        sys.path.insert(0, {str(Path(__file__).parent)!r})
        from test_memory_capacity_durable import FakeLedger
        from engine.agents import memory_capacity as mc
        from engine.ops import backup_durable as d
        real = d._sync_fd
        n = [0]
        def sync(fd):
            n[0] += 1
            if n[0] == 2:          # 1: payload; 2: manifesto
                os._exit(5)
            real(fd)
        d._sync_fd = sync
        mc.backup_online(FakeLedger(), {str(bk)!r})
    """
    assert child(code).returncode == 5
    files = names(bk)
    assert any(f.endswith(".sqlite") for f in files)
    assert not any(f.endswith(".manifest.json") for f in files)
    assert any(f.endswith(".part") for f in files)          # manifesto parcial so como .part
    rep = mc.recover_backup_dir(str(bk))
    assert len(rep["removed_part"]) == 1 and len(rep["uncommitted_enc"]) == 1
    assert any(f.endswith(".sqlite") for f in names(bk))    # nao apagado por padrao
    rep = mc.recover_backup_dir(str(bk), remove_uncommitted=True)
    assert len(rep["removed_orphan_enc"]) == 1 and names(bk) == []


def test_kill_during_sqlite_copy_leaves_only_exact_part(tmp_path):
    bk = tmp_path / "bk"
    code = f"""
        import os, sys
        sys.path.insert(0, {str(Path(__file__).parent)!r})
        from test_memory_capacity_durable import FakeLedger
        from engine.agents import memory_capacity as mc
        led = FakeLedger()
        real = mc._file_sha
        mc._file_sha = lambda p: os._exit(6)
        mc.backup_online(led, {str(bk)!r})
    """
    assert child(code).returncode == 6
    files = names(bk)
    assert len(files) == 1 and files[0].startswith(".memory_backup-") and files[0].endswith(".part")
    (bk / ".unrelated.part").write_text("terceiro")
    (bk / ".memory_backup-1.part").write_text("nome fora do protocolo")
    rep = mc.recover_backup_dir(str(bk))
    assert rep["removed_part"] == [files[0]]
    assert set(names(bk)) == {".unrelated.part", ".memory_backup-1.part"}


def test_recover_backup_never_deletes_committed_or_corrupt(tmp_path):
    bk = tmp_path / "bk"
    m = mc.backup_online(FakeLedger(), str(bk))
    rep = mc.recover_backup_dir(str(bk), remove_uncommitted=True)
    assert rep == {"removed_part": [], "removed_orphan_enc": [], "corrupt": [],
                   "uncommitted_enc": [], "skipped": None}
    with open(m["path"], "r+b") as f:        # corrompe 1 byte
        f.seek(100)
        f.write(b"\xff")
    rep = mc.recover_backup_dir(str(bk), remove_uncommitted=True)
    assert rep["corrupt"] == [os.path.basename(m["path"])]
    assert os.path.exists(m["path"])
    (Path(m["path"] + ".manifest.json")).write_text("{truncado")
    assert mc.recover_backup_dir(str(bk))["corrupt"]


def test_writer_lease_blocks_second_writer_and_recovery(tmp_path):
    bk = tmp_path / "bk"
    bk.mkdir()
    part = bk / ".memory_backup-1-0123456789ab.part"
    part.write_text("em uso")
    os.utime(part, (1, 1))
    with d.writer_lease(bk):
        with pytest.raises(d.WriterBusy):
            mc.backup_online(FakeLedger(), str(bk))
        with pytest.raises(d.WriterBusy):
            mc.archive_month(FakeLedger(), "2026-01", str(bk))
        assert mc.recover_backup_dir(str(bk))["skipped"] == "writer_busy"
    assert part.exists()


def test_name_and_month_validation(tmp_path):
    for bad in ("../x", "a b", "", "x" * 41, "a.b"):
        with pytest.raises(ValueError):
            mc.backup_online(FakeLedger(), str(tmp_path), name=bad)
        with pytest.raises(ValueError):
            mc.recover_backup_dir(str(tmp_path), name=bad)
    for bad in ("2026-13", "26-01", "2026-1", "../..", "2026-01/x"):
        with pytest.raises(ValueError):
            mc.archive_month(FakeLedger(), bad, str(tmp_path))


def test_archive_idempotent_and_registered(tmp_path):
    led = FakeLedger()
    a1 = mc.archive_month(led, "2026-01", str(tmp_path / "ar"))
    a2 = mc.archive_month(led, "2026-01", str(tmp_path / "ar"))
    assert a1 == a2 and a1["rows"] == 1 and len(mc.list_archives(led)) == 1
    assert [n for n in names(tmp_path / "ar") if n.endswith(".part")] == []


def test_kill_after_archive_publish_before_registration_is_recoverable(tmp_path):
    ar = tmp_path / "ar"
    db = tmp_path / "l.db"
    FakeLedger(str(db))
    code = f"""
        import os, sys
        sys.path.insert(0, {str(Path(__file__).parent)!r})
        import sqlite3
        from test_memory_capacity_durable import FakeLedger
        from engine.agents import memory_capacity as mc
        led = FakeLedger.__new__(FakeLedger)
        led.conn = sqlite3.connect({str(db)!r}); led.t = {JAN + 1000}
        import contextlib
        led.clock = lambda: led.t
        @contextlib.contextmanager
        def at():
            os._exit(8)              # morre antes de registrar
            yield
        led._atomic = at
        mc.archive_month(led, "2026-01", {str(ar)!r})
    """
    assert child(code).returncode == 8
    files = names(ar)
    assert len(files) == 1 and files[0].startswith("memory-2026-01-")
    led = FakeLedger.__new__(FakeLedger)
    led.conn = sqlite3.connect(str(db))
    led.t = JAN + 1000
    led._atomic = FakeLedger._atomic.__get__(led)
    led.clock = lambda: led.t
    r = mc.archive_month(led, "2026-01", str(ar))      # reexecucao idempotente
    assert r["rows"] == 1 and names(ar) == files
    assert len(mc.list_archives(led)) == 1


def test_recover_archive_dir_exact_names_and_corrupt_report(tmp_path):
    ar = tmp_path / "ar"
    a = mc.archive_month(FakeLedger(), "2026-01", str(ar))
    mine = ar / ".memory-2026-01-0123456789ab.part"
    mine.write_text("x")
    other = ar / ".memory-notes.part"
    other.write_text("terceiro")
    rep = mc.recover_archive_dir(str(ar))
    assert rep["removed_part"] == [mine.name] and other.exists()
    assert rep["corrupt"] == [] and os.path.exists(a["path"])
    with open(a["path"], "ab") as f:
        f.write(b"x")
    rep = mc.recover_archive_dir(str(ar))
    assert rep["corrupt"] == [os.path.basename(a["path"])] and os.path.exists(a["path"])


def test_archive_publish_sync_failure_not_treated_as_unpublished(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "_sync_dir", lambda p: (_ for _ in ()).throw(OSError()))
    with pytest.raises(d.DurabilityUnknown):
        mc.archive_month(FakeLedger(), "2026-01", str(tmp_path / "ar"))
    assert [n for n in names(tmp_path / "ar") if n.startswith("memory-2026-01-")]


def test_restore_refuses_overwrite_and_cleans_tmp(tmp_path):
    m = mc.backup_online(FakeLedger(), str(tmp_path / "bk"))
    mf = m["path"] + ".manifest.json"
    t = tmp_path / "r.sqlite"
    t.write_text("existente")
    with pytest.raises(FileExistsError):
        mc.restore_to(mf, str(t))
    assert t.read_text() == "existente"
    assert [n for n in names(tmp_path) if n.endswith(".part")] == []
