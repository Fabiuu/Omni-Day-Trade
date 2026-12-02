import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from engine.ops import backup as b
from engine.ops import backup_durable as d

REPO = Path(__file__).resolve().parents[1]


def _env(**extra):
    e = dict(os.environ, PYTHONPATH=str(REPO))
    e.update(extra)
    return e


def run_child(code, **env):
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)],
                          env=_env(**env), capture_output=True, timeout=60)


def test_write_is_exclusive_0600_and_leaves_no_part(tmp_path):
    p = tmp_path / "a.enc"
    d.durable_write_exclusive(p, b"x" * 100)
    assert p.read_bytes() == b"x" * 100
    if os.name != "nt":
        assert (p.stat().st_mode & 0o777) == 0o600
    with pytest.raises(FileExistsError):
        d.durable_write_exclusive(p, b"y")
    assert p.read_bytes() == b"x" * 100
    assert [x.name for x in tmp_path.iterdir()] == ["a.enc"]


def test_sync_requested_before_link_not_proof_of_power_loss_safety(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(d, "_sync_fd", lambda fd: order.append("sync"))
    real = os.link
    monkeypatch.setattr(os, "link", lambda a, c: (order.append("link"), real(a, c)))
    d.durable_write_exclusive(tmp_path / "f", b"1")
    assert order == ["sync", "link"]


def test_abrupt_kill_before_publish_leaves_no_final_file(tmp_path):
    code = f"""
        import os
        from engine.ops import backup_durable as d
        d._sync_fd = lambda fd: os._exit(9)      # processo morre apos o write
        d.durable_write_exclusive({str(tmp_path / 'backup-1.enc')!r}, b'z' * 5000)
    """
    r = run_child(code)
    assert r.returncode == 9
    assert not (tmp_path / "backup-1.enc").exists()
    parts = [p.name for p in tmp_path.iterdir() if p.name.endswith(".part")]
    assert len(parts) == 1
    rep = d.recover_orphans(tmp_path)
    assert rep["removed_part"] == parts and list(tmp_path.iterdir()) == [
        tmp_path / d.LEASE_NAME]


def test_kill_between_enc_and_manifest_reported_then_removed_on_request(tmp_path):
    out = tmp_path / "bk"
    out.mkdir()
    code = f"""
        import os
        from engine.ops import backup_durable as d
        real = d.durable_write_exclusive
        n = [0]
        def w(p, data):
            n[0] += 1
            if n[0] == 2:
                os._exit(7)
            real(p, data)
        d.durable_write_exclusive = w
        d.publish_pair({str(out / 'backup-5.enc')!r}, b'E' * 10,
                       {str(out / 'backup-5.manifest.json')!r}, b'{{}}')
    """
    assert run_child(code).returncode == 7
    assert (out / "backup-5.enc").exists()
    rep = d.recover_orphans(out)                      # padrão: só reporta
    assert rep["uncommitted_enc"] == ["backup-5.enc"]
    assert (out / "backup-5.enc").exists()
    rep = d.recover_orphans(out, remove_uncommitted_enc=True)
    assert rep["removed_orphan_enc"] == ["backup-5.enc"]
    d.publish_pair(out / "backup-5.enc", b"E", out / "backup-5.manifest.json", b"{}")


def test_repro_sync_dir_failure_after_manifest_link_keeps_both_files(tmp_path, monkeypatch):
    """Repro do dev A: falha de _sync_dir depois do link do manifesto não pode
    apagar o .enc."""
    calls = []

    def sync_dir(directory):
        calls.append(1)
        if len(calls) >= 2:            # 1a: após enc; 2a: após manifesto
            raise OSError("sync falhou")
    monkeypatch.setattr(d, "_sync_dir", sync_dir)
    with pytest.raises(d.PairStateUnknown):
        d.publish_pair(tmp_path / "backup-1.enc", b"E",
                       tmp_path / "backup-1.manifest.json", b"{}")
    assert (tmp_path / "backup-1.enc").exists()
    assert (tmp_path / "backup-1.manifest.json").exists()
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".part")]


def test_sync_dir_failure_after_enc_link_leaves_enc_no_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "_sync_dir", lambda x: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(d.PairStateUnknown):
        d.publish_pair(tmp_path / "backup-1.enc", b"E",
                       tmp_path / "backup-1.manifest.json", b"{}")
    assert (tmp_path / "backup-1.enc").exists()
    assert not (tmp_path / "backup-1.manifest.json").exists()


def test_manifest_failure_before_link_removes_enc_only_when_marker_absent(tmp_path, monkeypatch):
    real = d.durable_write_exclusive
    calls = []

    def w(p, data):
        calls.append(p)
        if len(calls) == 2:
            raise OSError("disco cheio")
        real(p, data)
    monkeypatch.setattr(d, "durable_write_exclusive", w)
    with pytest.raises(OSError):
        d.publish_pair(tmp_path / "backup-1.enc", b"E",
                       tmp_path / "backup-1.manifest.json", b"{}")
    assert list(tmp_path.iterdir()) == []


def test_manifest_failure_but_marker_present_keeps_enc(tmp_path, monkeypatch):
    real = d.durable_write_exclusive
    calls = []

    def w(p, data):
        calls.append(p)
        if len(calls) == 2:
            real(p, data)                  # o marcador foi publicado...
            raise OSError("erro depois")   # ...e a chamada reporta falha
        real(p, data)
    monkeypatch.setattr(d, "durable_write_exclusive", w)
    with pytest.raises(OSError):
        d.publish_pair(tmp_path / "backup-1.enc", b"E",
                       tmp_path / "backup-1.manifest.json", b"{}")
    assert (tmp_path / "backup-1.enc").exists()


def test_recover_does_not_touch_unrelated_part_files(tmp_path):
    """Repro do dev A: .unrelated.part nao e do protocolo."""
    for name in (".unrelated.part", ".backup-1.enc.part", "x.part",
                 ".backup-1.enc.ZZZZZZZZZZZZ.part"):
        (tmp_path / name).write_text("terceiro")
        os.utime(tmp_path / name, (1, 1))          # muito antigo
    mine = tmp_path / ".backup-7.enc.0123456789ab.part"
    mine.write_text("meu")
    rep = d.recover_orphans(tmp_path)
    assert rep["removed_part"] == [mine.name]
    assert sorted(p.name for p in tmp_path.iterdir() if p.name != d.LEASE_NAME) == sorted(
        [".unrelated.part", ".backup-1.enc.part", "x.part",
         ".backup-1.enc.ZZZZZZZZZZZZ.part"])


def test_recover_skips_when_a_live_writer_holds_the_lease(tmp_path):
    part = tmp_path / ".backup-7.enc.0123456789ab.part"
    part.write_text("em uso")
    os.utime(part, (1, 1))                         # velho nao prova nada
    with d.writer_lease(tmp_path):
        rep = d.recover_orphans(tmp_path)
    assert rep["skipped"] == "writer_busy" and part.exists()
    assert d.recover_orphans(tmp_path)["removed_part"] == [part.name]


def test_lease_is_released_when_holder_process_dies(tmp_path):
    code = f"""
        import os
        from engine.ops import backup_durable as d
        with d.writer_lease({str(tmp_path)!r}):
            os._exit(4)
    """
    assert run_child(code).returncode == 4
    with d.writer_lease(tmp_path):                 # SO liberou o lease
        pass


def test_second_writer_gets_writer_busy(tmp_path):
    with d.writer_lease(tmp_path):
        with pytest.raises(d.WriterBusy):
            with d.writer_lease(tmp_path):
                pass


def test_recover_never_deletes_committed_pair_only_reports_corrupt(tmp_path):
    (tmp_path / "backup-1.enc").write_bytes(b"abc")
    (tmp_path / "backup-1.manifest.json").write_text(json.dumps(
        {"file": "backup-1.enc", "bytes_enc": 3, "sha256_enc": "0" * 64}))
    rep = d.recover_orphans(tmp_path, remove_uncommitted_enc=True)
    assert rep["corrupt"] == ["backup-1.enc"]
    assert (tmp_path / "backup-1.enc").exists()


def test_recover_ignores_symlinks_and_missing_dir(tmp_path):
    (tmp_path / "keep.txt").write_text("x")
    if os.name != "nt":
        (tmp_path / "backup-2.enc").symlink_to(tmp_path / "keep.txt")
    rep = d.recover_orphans(tmp_path, remove_uncommitted_enc=True)
    assert rep["removed_orphan_enc"] == [] and (tmp_path / "keep.txt").exists()
    assert d.recover_orphans(tmp_path / "nao_existe")["corrupt"] == []


# ---- integração com create_backup / verify_restore ------------------------
@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNI_BACKUP_PASS", "uma-senha-de-teste-longa")
    root = tmp_path / "proj"
    root.mkdir()
    (root / "dados.json").write_text('{"a": 1}')
    return root


def test_create_backup_roundtrip_still_verifies(proj, tmp_path):
    out = proj / "bk"
    ext = b.create_backup([proj / "dados.json"], proj, out, now=100)
    assert sorted(p.name for p in out.iterdir() if p.name != d.LEASE_NAME) == [
        "backup-100.enc", "backup-100.manifest.json"]
    rep = b.verify_restore(out / "backup-100.enc", proj, proj / "rest")
    assert rep["files"] == ["dados.json"] and ext["sent"] is False


def test_create_backup_still_refuses_overwrite(proj):
    out = proj / "bk"
    b.create_backup([proj / "dados.json"], proj, out, now=100)
    with pytest.raises(ValueError):
        b.create_backup([proj / "dados.json"], proj, out, now=100)


def test_create_backup_cleans_uncommitted_enc_under_lease_and_retries(proj):
    out = proj / "bk"
    out.mkdir()
    (out / "backup-100.enc").write_bytes(b"parcial")
    b.create_backup([proj / "dados.json"], proj, out, now=100)
    assert (out / "backup-100.manifest.json").exists()


def test_create_backup_refuses_when_another_writer_holds_lease(proj):
    out = proj / "bk"
    out.mkdir()
    (out / "backup-100.enc").write_bytes(b"outro escritor")
    with d.writer_lease(out):
        with pytest.raises(d.WriterBusy):
            b.create_backup([proj / "dados.json"], proj, out, now=100)
    assert (out / "backup-100.enc").read_bytes() == b"outro escritor"


def test_create_backup_keeps_unrelated_part_and_committed_pairs(proj):
    out = proj / "bk"
    b.create_backup([proj / "dados.json"], proj, out, now=1)
    (out / ".unrelated.part").write_text("x")
    b.create_backup([proj / "dados.json"], proj, out, now=2)
    assert (out / ".unrelated.part").exists()
    assert (out / "backup-1.enc").exists() and (out / "backup-2.enc").exists()


# ---- ACL Windows (somente construção do comando; nada executado) -----------
def test_acl_docstring_makes_no_exclusivity_promise():
    assert "NÃO remove ACEs explícitas" in d.acl_command.__doc__
    assert "só o usuário atual" not in (d.acl_command.__doc__ or "")


def test_no_power_loss_claim_in_module_docs():
    doc = d.__doc__.lower()
    assert "não é provado" in doc or "não foi" in doc
    assert "queda de energia" not in doc.split("o que não é provado")[0]


def test_acl_command_shape_and_username_validation():
    cmd = d.acl_command("C:\\bk", "o_dono")
    assert cmd == ["icacls", "C:\\bk", "/inheritance:r", "/grant:r",
                   "o_dono:(OI)(CI)F"]
    for bad in ("", "a b", "x;calc", "a/b", "x" * 65, None, "a\"b"):
        with pytest.raises(ValueError):
            d.acl_command("C:\\bk", bad)


def test_apply_acl_noop_off_windows_and_failclosed_on_error():
    ran = []
    assert d.apply_windows_acl("p", "o_dono", runner=lambda *a, **k: ran.append(1),
                               is_windows=False) is False and ran == []

    class R:
        returncode = 5
    with pytest.raises(RuntimeError):
        d.apply_windows_acl("p", "o_dono", runner=lambda *a, **k: R(),
                            is_windows=True)

    seen = {}

    class OK:
        returncode = 0

    def runner(cmd, **kw):
        seen.update(cmd=cmd, kw=kw)
        return OK()
    assert d.apply_windows_acl("p", "o_dono", runner=runner, is_windows=True)
    assert seen["kw"]["shell"] is False and seen["kw"]["timeout"] == 30


# ---- F8a: melhorias do dev A -------------------------------------------------
def test_recovery_syncs_directory_after_removals(tmp_path, monkeypatch):
    (tmp_path / ".backup-7.enc.0123456789ab.part").write_text("x")
    synced = []
    monkeypatch.setattr(d, "_sync_dir", lambda p: synced.append(p))
    rep = d.recover_orphans(tmp_path)
    assert rep["removed_part"] and synced == [tmp_path]


def test_recovery_sync_failure_is_reported_not_hidden(tmp_path, monkeypatch):
    (tmp_path / ".backup-7.enc.0123456789ab.part").write_text("x")
    monkeypatch.setattr(d, "_sync_dir", lambda p: (_ for _ in ()).throw(OSError()))
    rep = d.recover_orphans(tmp_path)
    assert rep["sync_dir_failed"] is True and rep["removed_part"]


def test_create_backup_returns_recovery_report_when_noteworthy(proj):
    out = proj / "bk"
    out.mkdir()
    (out / "backup-100.enc").write_bytes(b"parcial")
    ext = b.create_backup([proj / "dados.json"], proj, out, now=100)
    assert ext["recovery"]["removed_orphan_enc"] == ["backup-100.enc"]
    clean = b.create_backup([proj / "dados.json"], proj, out, now=101)
    assert "recovery" not in clean
    man = json.loads((out / "backup-100.manifest.json").read_text())
    assert "recovery" not in man


def test_create_backup_reports_corrupt_pair_without_deleting(proj):
    out = proj / "bk"
    out.mkdir()
    (out / "backup-1.enc").write_bytes(b"abc")
    (out / "backup-1.manifest.json").write_text(json.dumps(
        {"file": "backup-1.enc", "bytes_enc": 3, "sha256_enc": "0" * 64}))
    ext = b.create_backup([proj / "dados.json"], proj, out, now=2)
    assert ext["recovery"]["corrupt"] == ["backup-1.enc"]
    assert (out / "backup-1.enc").exists()


def _tmp_payload(tmp_path, data=b"payload"):
    p = tmp_path / ".mem-1-0123456789ab.part"
    p.write_bytes(data)
    return p


def test_publish_file_with_marker_happy_and_exists(tmp_path):
    t = _tmp_payload(tmp_path)
    assert d.publish_file_with_marker(t, tmp_path / "f.sqlite",
                                      tmp_path / "f.sqlite.manifest.json", b"{}")
    assert not t.exists() and (tmp_path / "f.sqlite.manifest.json").exists()
    t2 = _tmp_payload(tmp_path, b"outro")
    assert d.publish_file_with_marker(t2, tmp_path / "f.sqlite",
                                      tmp_path / "m2.json", b"{}") is False
    assert not t2.exists() and not (tmp_path / "m2.json").exists()
    assert (tmp_path / "f.sqlite").read_bytes() == b"payload"


def test_marker_repro_sync_failure_after_marker_link_keeps_both(tmp_path, monkeypatch):
    calls = []

    def sd(p):
        calls.append(1)
        if len(calls) >= 2:
            raise OSError()
    monkeypatch.setattr(d, "_sync_dir", sd)
    with pytest.raises(d.PairStateUnknown):
        d.publish_file_with_marker(_tmp_payload(tmp_path), tmp_path / "f.sqlite",
                                   tmp_path / "f.manifest.json", b"{}")
    assert (tmp_path / "f.sqlite").exists() and (tmp_path / "f.manifest.json").exists()


def test_marker_failure_before_link_removes_payload_only_if_marker_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "durable_write_exclusive",
                        lambda *a: (_ for _ in ()).throw(OSError("cheio")))
    with pytest.raises(OSError):
        d.publish_file_with_marker(_tmp_payload(tmp_path), tmp_path / "f.sqlite",
                                   tmp_path / "f.manifest.json", b"{}")
    assert not (tmp_path / "f.sqlite").exists()


def test_publish_file_exclusive_no_overwrite_and_sync_unknown(tmp_path, monkeypatch):
    t = _tmp_payload(tmp_path)
    assert d.publish_file_exclusive(t, tmp_path / "a.jsonl") is True
    t = _tmp_payload(tmp_path, b"zzz")
    assert d.publish_file_exclusive(t, tmp_path / "a.jsonl") is False
    assert (tmp_path / "a.jsonl").read_bytes() == b"payload"
    monkeypatch.setattr(d, "_sync_dir", lambda p: (_ for _ in ()).throw(OSError()))
    with pytest.raises(d.DurabilityUnknown):
        d.publish_file_exclusive(_tmp_payload(tmp_path), tmp_path / "b.jsonl")
    assert (tmp_path / "b.jsonl").exists()
