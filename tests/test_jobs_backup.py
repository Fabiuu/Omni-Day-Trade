import gzip
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from engine.jobs import backup as jb
from engine.ops import backup_durable as d

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "robo.db"
    c = sqlite3.connect(p)
    c.execute("create table t(a)")
    c.executemany("insert into t values(?)", [(i,) for i in range(50)])
    c.commit()
    c.close()
    return p


def gz_names(out):
    return sorted(p.name for p in Path(out).iterdir() if jb._NAME_RE.match(p.name))


def fake(out, name, good=True):
    p = Path(out) / name
    data = gzip.compress(b"x" * 1000)
    p.write_bytes(data if good else data[: len(data) // 2])
    return p


def test_db_backup_roundtrip_and_no_part_left(db, tmp_path):
    out = tmp_path / "bk"
    res = jb.export_database_report(str(db), str(out))
    raw = gzip.open(res["path"]).read()
    (tmp_path / "r.db").write_bytes(raw)
    assert sqlite3.connect(tmp_path / "r.db").execute("select count(*) from t").fetchone()[0] == 50
    assert not [p for p in out.iterdir() if p.name.endswith(".part")]


def test_sql_backup_ends_with_commit(db, tmp_path):
    res = jb.export_database_report(str(db), str(tmp_path / "bk"), "sql")
    assert gzip.open(res["path"], "rt").read().rstrip().endswith("COMMIT;")


def test_new_backup_has_strict_manifest_and_verifies(db, tmp_path):
    res = jb.export_database_report(str(db), str(tmp_path / "bk"))
    man = res["path"].with_name(res["path"].name + jb.MANIFEST_SUFFIX)
    m = json.loads(man.read_text())
    assert set(m) == jb._MAN_KEYS_DB and m["verified"] == "sqlite_integrity_ok+sha256"
    assert m["sha256"] == jb._sha_file(res["path"]) and m["file"] == res["path"].name
    assert m["created_utc"] == res["path"].name.split("_", 1)[1].split(".")[0]
    mm = jb._manifest_strict(res["path"], datetime.now(timezone.utc))
    assert mm == m and jb._verify_db(res["path"], mm)


def test_dev_a_repro_fake_future_name_never_deletes_real_backups(db, tmp_path):
    out = tmp_path / "bk"
    first = jb.export_database_report(str(db), str(out), keep=1)["path"]
    time.sleep(0.01)
    second = jb.export_database_report(str(db), str(out), keep=2)["path"]
    fakep = out / "backup_99999999_999999_999999.db.gz"
    fakep.write_bytes(gzip.compress(b"not a sqlite database"))
    res = jb.export_database_report(str(db), str(out), keep=1)
    names = gz_names(out)
    assert fakep.name in names                       # nunca apagado
    assert fakep.name in res["recovery"]["unmanaged"]
    assert res["path"].name in names                 # novo
    assert second.name not in names and first.name not in names
    # fake não deslocou: o novo e o gerenciado mais novo seguem (keep=1 => só 1 gerenciado)
    managed = [n for n in names if n != fakep.name]
    assert len(managed) == 1 and managed[0] == res["path"].name


def test_unmanaged_legacy_and_forged_never_counted_nor_deleted(db, tmp_path):
    out = tmp_path / "bk"
    out.mkdir()
    legacy = [fake(out, f"backup_20260101_00000{i}_000000.db.gz") for i in range(3)]
    bad = fake(out, "backup_20261231_235959_000000.db.gz", good=False)
    now = time.time()
    os.utime(bad, (now + 100, now + 100))
    forged = fake(out, "backup_20260201_000000_000000.db.gz")
    (out / (forged.name + jb.MANIFEST_SUFFIX)).write_text(json.dumps(
        {"version": 1, "file": forged.name, "format": "db", "bytes": 1, "sha256": "0" * 64}))
    orphan = out / "backup_20260301_000000_000000.db.gz.manifest.json"
    orphan.write_text("{}")
    res = jb.export_database_report(str(db), str(out), keep=1)
    names = sorted(p.name for p in out.iterdir())
    for p in legacy + [bad, forged, orphan]:
        assert p.name in names, p.name
    un = res["recovery"]["unmanaged"]
    assert bad.name in un and forged.name in un and orphan.name in un
    assert all(l.name in un for l in legacy)
    assert res["recovery"]["pruned"] == []


def test_managed_beyond_keep_is_pruned_with_manifest(db, tmp_path):
    out = tmp_path / "bk"
    paths = []
    for _ in range(3):
        paths.append(jb.export_database_report(str(db), str(out), keep=5)["path"])
        time.sleep(0.01)
    res = jb.export_database_report(str(db), str(out), keep=2)
    left = gz_names(out)
    assert len(left) == 2 and res["path"].name in left and paths[2].name in left
    assert not (out / (paths[0].name + jb.MANIFEST_SUFFIX)).exists()
    assert sorted(res["recovery"]["pruned"]) == sorted([paths[0].name, paths[1].name])


def test_failed_export_does_not_rotate_out_good_backups(db, tmp_path, monkeypatch):
    out = tmp_path / "bk"
    for _ in range(3):
        jb.export_database_report(str(db), str(out), keep=5)
        time.sleep(0.01)
    before = sorted(p.name for p in out.iterdir())
    monkeypatch.setattr(jb, "_gz_ok", lambda p, sql=False: False)
    with pytest.raises(ValueError):
        jb.export_database_report(str(db), str(out), keep=1)
    assert sorted(p.name for p in out.iterdir()) == before
    assert not [p for p in out.iterdir() if p.name.endswith(".part")]


def test_kill_between_gz_and_manifest_leaves_unmanaged_gz_not_deleted(db, tmp_path):
    out = tmp_path / "bk"
    code = f"""
        import os
        from engine.jobs import backup as jb
        from engine.ops import backup_durable as d
        d.durable_write_exclusive = lambda *a, **k: os._exit(9)   # gz publicado, manifesto não
        jb.export_database_report({str(db)!r}, {str(out)!r}, keep=1)
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    assert subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                          cwd=str(REPO), timeout=60).returncode == 9
    orphan = gz_names(out)
    assert len(orphan) == 1 and not (out / (orphan[0] + jb.MANIFEST_SUFFIX)).exists()
    res = jb.export_database_report(str(db), str(out), keep=1)
    assert orphan[0] in gz_names(out)
    assert orphan[0] in res["recovery"]["unmanaged"] and res["recovery"]["pruned"] == []


def test_kill_during_write_publishes_nothing_and_next_run_cleans_exact_part(db, tmp_path):
    out = tmp_path / "bk"
    good = jb.export_database_report(str(db), str(out), keep=7)["path"]
    time.sleep(0.01)
    code = f"""
        import os
        from engine.jobs import backup as jb
        jb._sync_fd = lambda fd: os._exit(9)
        jb.export_database_report({str(db)!r}, {str(out)!r}, keep=1)
    """
    e = dict(os.environ, PYTHONPATH=str(REPO))
    p = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], env=e,
                       cwd=str(REPO), timeout=60)
    assert p.returncode == 9
    assert gz_names(out) == [good.name]            # nada novo publicado, bom intacto
    parts = [x.name for x in out.iterdir() if x.name.endswith(".part")]
    assert len(parts) == 1
    (out / ".outro.part").write_text("terceiro")
    res = jb.export_database_report(str(db), str(out), keep=7)
    assert res["recovery"]["removed_part"] == parts
    assert (out / ".outro.part").exists()
    assert good.name in gz_names(out)


def test_writer_busy_when_lease_held(db, tmp_path):
    out = tmp_path / "bk"
    out.mkdir()
    with d.writer_lease(out):
        # flock é por descritor aberto: outro open na mesma máquina conflita
        with pytest.raises(d.WriterBusy):
            jb.export_database_report(str(db), str(out))
    assert gz_names(out) == []


def test_pair_state_unknown_when_dir_sync_fails_nothing_deleted(db, tmp_path, monkeypatch):
    out = tmp_path / "bk"
    monkeypatch.setattr(d, "_sync_dir", lambda p: (_ for _ in ()).throw(OSError(5, "io")))
    with pytest.raises(d.PairStateUnknown):
        jb.export_database_report(str(db), str(out))
    assert len(gz_names(out)) == 1                 # payload publicado fica; não repetir às cegas


def test_manifest_write_failure_oserror_removes_payload_only_if_marker_absent(db, tmp_path, monkeypatch):
    out = tmp_path / "bk"
    monkeypatch.setattr(d, "durable_write_exclusive", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(OSError):
        jb.export_database_report(str(db), str(out))
    assert gz_names(out) == []


def test_collision_is_not_reported_as_created(db, tmp_path, monkeypatch):
    monkeypatch.setattr(jb, "publish_file_with_marker", lambda *a, **k: False)
    with pytest.raises(FileExistsError):
        jb.export_database_report(str(db), str(tmp_path / "bk"))


def test_dev_a_repro_text_gzip_with_minimal_manifest_never_prunes_real(db, tmp_path):
    out = tmp_path / "bk"
    real = jb.export_database_report(str(db), str(out), keep=5)["path"]
    fk2 = out / "backup_20260601_000000_000000.db.gz"
    fk2.write_bytes(gzip.compress(b"texto qualquer, nao e sqlite"))
    minimal = {"version": 1, "file": fk2.name, "format": "db",
               "bytes": fk2.stat().st_size, "sha256": jb._sha_file(fk2)}
    (out / (fk2.name + jb.MANIFEST_SUFFIX)).write_text(json.dumps(minimal))
    res = jb.export_database_report(str(db), str(out), keep=2)
    assert real.name in gz_names(out) and fk2.name in gz_names(out)
    assert fk2.name in res["recovery"]["unmanaged"] and res["recovery"]["pruned"] == []


def test_forged_full_manifest_as_newest_does_not_displace_real_backups(db, tmp_path):
    out = tmp_path / "bk"
    real = jb.export_database_report(str(db), str(out), keep=5)["path"]
    time.sleep(0.01)
    raw = b"texto qualquer, nao e sqlite " * 100
    ts = (datetime.now(timezone.utc) + timedelta(hours=12)).strftime("%Y%m%d_%H%M%S_%f")
    fk = out / f"backup_{ts}.db.gz"                  # "mais novo", dentro da folga
    fk.write_bytes(gzip.compress(raw))
    man = {"version": 1, "file": fk.name, "format": "db", "bytes": fk.stat().st_size,
           "raw_bytes": len(raw), "sha256": jb._sha_file(fk), "created_utc": ts,
           "verified": "sqlite_integrity_ok+sha256"}
    (out / (fk.name + jb.MANIFEST_SUFFIX)).write_text(json.dumps(man))
    assert jb._manifest_strict(fk, datetime.now(timezone.utc)) == man   # schema passa...
    assert not jb._verify_db(fk, man)                                   # ...conteudo nao
    res = jb.export_database_report(str(db), str(out), keep=2)
    names = gz_names(out)
    assert fk.name in names and real.name in names and res["path"].name in names
    assert fk.name in res["recovery"]["unmanaged"] and res["recovery"]["pruned"] == []


def test_forged_schema_variants_rejected(db, tmp_path):
    out = tmp_path / "bk"
    path = jb.export_database_report(str(db), str(out))["path"]
    mp = path.with_name(path.name + jb.MANIFEST_SUFFIX)
    good = json.loads(mp.read_text())
    now = datetime.now(timezone.utc)
    for key, val in [("created_utc", "20260101_000000_000000"), ("verified", "x"),
                     ("version", True), ("bytes", str(good["bytes"])), ("raw_bytes", -1)]:
        bad = dict(good, **{key: val})
        mp.write_text(json.dumps(bad))
        assert jb._manifest_strict(path, now) is None, key
    mp.write_text(json.dumps(dict(good, extra=1)))
    assert jb._manifest_strict(path, now) is None


def test_sql_backups_are_never_pruned_automatically(db, tmp_path):
    out = tmp_path / "bk"
    sqls = []
    for _ in range(3):
        sqls.append(jb.export_database_report(str(db), str(out), "sql", keep=1)["path"])
        time.sleep(0.01)
    res = jb.export_database_report(str(db), str(out), "sql", keep=1)
    assert len([n for n in gz_names(out) if n.endswith(".sql.gz")]) == 4
    assert res["recovery"]["pruned"] == []


def test_symlink_output_dir_refused(db, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "lnk"
    link.symlink_to(real)
    with pytest.raises(ValueError):
        jb.export_database_report(str(db), str(link))


def test_cli_returns_3_on_writer_busy(db, tmp_path, monkeypatch):
    monkeypatch.setattr(jb, "export_database", lambda *a, **k: (_ for _ in ()).throw(d.WriterBusy("x")))
    import types
    monkeypatch.setitem(sys.modules, "engine.config", types.SimpleNamespace(
        get_settings=lambda: types.SimpleNamespace(database_path=str(db))))
    assert jb.main(["--output-dir", str(tmp_path / "o")]) == 3
