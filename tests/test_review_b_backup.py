import importlib.util, os
from pathlib import Path
import pytest


def runner():
    spec=importlib.util.spec_from_file_location('backup_runner','scripts/run_backup.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def test_backup_runner_accepts_symlink_destination_currently(tmp_path,monkeypatch):
    m=runner();root=tmp_path/'p';root.mkdir();src=root/'data.json';src.write_text('{}')
    outside=tmp_path/'unrelated';outside.mkdir();dest=tmp_path/'fake_drive';dest.symlink_to(outside,target_is_directory=True)
    monkeypatch.setenv('OMNI_BACKUP_PASS','only-a-test-password')
    with pytest.raises(ValueError):m.main(root,dest,[src])


def test_backup_runner_relative_source_is_relative_to_root(tmp_path,monkeypatch):
    m=runner();root=tmp_path/'p';root.mkdir();(root/'data.json').write_text('{}')
    dest=tmp_path/'drive';dest.mkdir()
    monkeypatch.setenv('OMNI_BACKUP_PASS','only-a-test-password');monkeypatch.chdir(tmp_path)
    m.main(root,dest,['data.json'])
    assert list(dest.glob('*.enc'))
