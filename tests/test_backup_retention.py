import sys

import pytest

from engine.ops.backup import create_backup
from engine.ops.backup_retention import prune_old_backups

PASS = "senha-de-teste-longa"
NOW = 1794090000

def _symlink_or_skip(link, target, *, is_dir=False):
    """Cria symlink ou pula: usuário Windows padrão não tem o privilégio
    (WinError 1314) e o teste não pode rodar sem o objeto."""
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except OSError:
        import pytest
        pytest.skip("sem privilégio de symlink neste usuário (WinError 1314)")

DAY = 86400


def _mk_backup(root, epoch, monkeypatch):
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    src = root / f"data-{epoch}.json"
    src.write_text("{}")
    out = root / "backups"
    out.mkdir(exist_ok=True)
    return create_backup([src], root, out, now=epoch)


def _encs(folder):
    return sorted(p.name for p in folder.glob("backup-*.enc"))


def test_old_pairs_pruned_newest_verified_kept(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 35 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    res = prune_old_backups(tmp_path / "backups", now=NOW)
    assert res["verified_newest"] is True
    assert res["kept"] == 1
    assert _encs(tmp_path / "backups") == [f"backup-{NOW - 1 * DAY}.enc"]
    # manifestos dos apagados saem junto; o do mais novo fica
    assert sorted(p.name for p in (tmp_path / "backups").glob("*.manifest.json")
                  ) == [f"backup-{NOW - 1 * DAY}.manifest.json"]
    assert len(res["deleted"]) == 4


def test_last_verified_copy_never_deleted_even_past_cutoff(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 90 * DAY, monkeypatch)
    res = prune_old_backups(tmp_path / "backups", now=NOW)
    assert res["verified_newest"] is True
    assert res["deleted"] == [] and res["kept"] == 1
    assert _encs(tmp_path / "backups") == [f"backup-{NOW - 90 * DAY}.enc"]


def test_failed_decrypt_deletes_nothing(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    monkeypatch.setenv("OMNI_BACKUP_PASS", "outra-senha-errada")
    with pytest.raises(ValueError):
        prune_old_backups(tmp_path / "backups", now=NOW)
    assert len(_encs(tmp_path / "backups")) == 2  # nada apagado


def test_symlink_folder_refused(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    real = tmp_path / "backups"
    link = tmp_path / "linkdir"
    _symlink_or_skip(link, real, is_dir=True)
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    with pytest.raises(ValueError):
        prune_old_backups(link, now=NOW)
    assert len(_encs(real)) == 1


def test_symlink_enc_ignored_and_outside_file_untouched(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    outside = tmp_path / "outside.enc"
    outside.write_bytes(b"precioso")
    link = tmp_path / "backups" / f"backup-{NOW - 60 * DAY}.enc"
    _symlink_or_skip(link, outside)
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    res = prune_old_backups(tmp_path / "backups", now=NOW)
    assert res["deleted"] == []           # symlink nem entra na lista
    assert outside.read_bytes() == b"precioso" and link.is_symlink()


def test_unrelated_files_untouched(tmp_path, monkeypatch):
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    stray = tmp_path / "backups" / "notas.txt"
    stray.write_text("fica")
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    prune_old_backups(tmp_path / "backups", now=NOW)
    assert stray.read_text() == "fica"


def test_empty_folder_and_bad_clock(tmp_path, monkeypatch):
    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    assert prune_old_backups(folder, now=NOW)["kept"] == 0
    with pytest.raises(ValueError):
        prune_old_backups(folder, now="agora")


def test_internal_created_at_wins_over_renamed_pair(tmp_path, monkeypatch):
    # par velho renomeado por inteiro para parecer o mais novo: o created_at
    # interno manda — ele é podado e o backup realmente novo fica
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    folder = tmp_path / "backups"
    old_e = folder / f"backup-{NOW - 40 * DAY}.enc"
    old_m = folder / f"backup-{NOW - 40 * DAY}.manifest.json"
    man = __import__("json").loads(old_m.read_text())
    man["file"] = f"backup-{NOW}.manifest.json".replace(".manifest.json", ".enc")
    old_e.rename(folder / f"backup-{NOW}.enc")
    man["file"] = f"backup-{NOW}.enc"
    old_m.write_text(__import__("json").dumps(man))
    old_m.rename(folder / f"backup-{NOW}.manifest.json")
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    res = prune_old_backups(folder, now=NOW)
    assert res["kept"] == 1
    assert _encs(folder) == [f"backup-{NOW - 1 * DAY}.enc"]


def test_windows_safe_path_reads_and_refuses_symlink(tmp_path, monkeypatch):
    import os
    import engine.ops.backup_retention as mod
    real = tmp_path / "real.enc"
    real.write_bytes(b"conteudo")
    link = tmp_path / "link.enc"
    _symlink_or_skip(link, real)
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert mod._read_regular_capped(real, 64) == b"conteudo"
    with pytest.raises(ValueError):
        mod._read_regular_capped(link, 64)


def test_windows_safe_path_prunes_normally(tmp_path, monkeypatch):
    import os
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    res = prune_old_backups(tmp_path / "backups", now=NOW)
    assert res["kept"] == 1
    assert _encs(tmp_path / "backups") == [f"backup-{NOW - 1 * DAY}.enc"]


def test_no_safe_path_anywhere_fails_closed(tmp_path, monkeypatch):
    import os
    import engine.ops.backup_retention as mod
    f = tmp_path / "f"
    f.write_bytes(b"x")
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    monkeypatch.setattr(sys, "platform", "outro")
    with pytest.raises(ValueError):
        mod._read_regular_capped(f, 8)


def test_windows_inode_zero_refused_fail_closed(tmp_path, monkeypatch):
    import os
    import engine.ops.backup_retention as mod
    real = tmp_path / "real.enc"
    real.write_bytes(b"conteudo")
    real_lstat = os.lstat

    def fake_lstat(path):
        st = real_lstat(path)
        if str(path) == str(real):
            fields = list(st)
            fields[1] = 0  # st_ino indisponível
            return os.stat_result(tuple(fields))
        return st

    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "lstat", fake_lstat)
    with pytest.raises(ValueError):
        mod._read_regular_capped(real, 64)


def test_junction_reparse_point_em_ancestral_recusado(tmp_path, monkeypatch):
    import os
    import stat as statmod
    import types
    from engine.ops.backup import _no_symlink_in_path
    pasta = tmp_path / "pasta"
    pasta.mkdir()
    alvo = pasta / "backup-1.enc"
    alvo.write_bytes(b"x")
    real_lstat = os.lstat

    def fake_lstat(path):
        if str(path) == str(pasta):
            # junction Windows: modo de diretório + reparse point, sem S_ISLNK
            return types.SimpleNamespace(
                st_mode=statmod.S_IFDIR, st_file_attributes=0x400)
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    with pytest.raises(ValueError):
        _no_symlink_in_path(alvo)


def test_prune_com_junction_em_ancestral_nao_apaga_nada(tmp_path, monkeypatch):
    import os
    import stat as statmod
    import types
    _mk_backup(tmp_path, NOW - 40 * DAY, monkeypatch)
    _mk_backup(tmp_path, NOW - 1 * DAY, monkeypatch)
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    folder = tmp_path / "backups"
    real_lstat = os.lstat

    def fake_lstat(path):
        if str(path) == str(tmp_path):
            return types.SimpleNamespace(
                st_mode=statmod.S_IFDIR, st_file_attributes=0x400)
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    with pytest.raises(ValueError):
        prune_old_backups(folder, now=NOW)
    assert len(_encs(folder)) == 2  # nada apagado


@pytest.mark.skipif(sys.platform != "win32", reason="junction é Windows")
def test_junction_real_no_windows_recusada(tmp_path):
    """Junction criada de verdade (mklink /J, sem privilégio): o lstat
    reporta reparse point e o caminho é recusado fail-closed."""
    import subprocess
    from engine.ops.backup import _no_symlink_in_path
    alvo = tmp_path / "alvo"
    alvo.mkdir()
    (alvo / "backup-1.enc").write_bytes(b"x")
    junction = tmp_path / "junction"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(alvo)],
                       capture_output=True)
    if r.returncode != 0:
        pytest.skip("mklink /J indisponível")
    with pytest.raises(ValueError):
        _no_symlink_in_path(junction / "backup-1.enc")


def test_st_file_attributes_none_nao_crasha(tmp_path, monkeypatch):
    """Bug do Windows real: st_file_attributes pode vir None -> TypeError.
    Deve ser tratado como 'sem reparse point'."""
    import os
    import types
    import stat as statmod
    from engine.ops.backup import _no_symlink_in_path
    pasta = tmp_path / "pasta"
    pasta.mkdir()
    f = pasta / "f.txt"
    f.write_text("x")
    real_lstat = os.lstat

    def fake_lstat(path):
        if str(path) == str(pasta):
            return types.SimpleNamespace(
                st_mode=statmod.S_IFDIR, st_file_attributes=None)
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    assert _no_symlink_in_path(f) == f.resolve()
