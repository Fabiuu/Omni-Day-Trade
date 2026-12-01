import json,os
import pytest
from engine.ops.backup import create_backup
from engine.ops.backup_retention import prune_old_backups
NOW=1794090000;DAY=86400

def make(root,epoch,monkeypatch):
 monkeypatch.setenv('OMNI_BACKUP_PASS','test-retention-secret-long')
 src=root/'data.json';src.write_text('{}')
 folder=root/'backups';folder.mkdir(exist_ok=True)
 create_backup([src],root,folder,now=epoch)
 return folder

def test_renamed_old_backup_cannot_prove_newest(tmp_path,monkeypatch):
 folder=make(tmp_path,NOW-90*DAY,monkeypatch)
 old=folder/f'backup-{NOW-90*DAY}.enc'
 old.rename(folder/f'backup-{NOW}.enc')
 # A plaintext file with a backup-looking name is not verified application data.
 unrelated=folder/f'backup-{NOW-40*DAY}.enc';unrelated.write_text('valuable unrelated file')
 with pytest.raises(ValueError):prune_old_backups(folder,now=NOW)
 assert unrelated.exists()

def test_unverified_backup_shaped_file_is_never_deleted(tmp_path,monkeypatch):
 folder=make(tmp_path,NOW-DAY,monkeypatch)
 unrelated=folder/f'backup-{NOW-40*DAY}.enc';unrelated.write_text('not a verified backup')
 prune_old_backups(folder,now=NOW)
 assert unrelated.read_text()=='not a verified backup'

def test_missing_newest_external_manifest_prevents_prune(tmp_path,monkeypatch):
 folder=make(tmp_path,NOW-40*DAY,monkeypatch);make(tmp_path,NOW-DAY,monkeypatch)
 (folder/f'backup-{NOW-DAY}.manifest.json').unlink()
 with pytest.raises(ValueError):prune_old_backups(folder,now=NOW)
 assert (folder/f'backup-{NOW-40*DAY}.enc').exists()

def test_newest_disappears_before_delete_preserves_last(tmp_path,monkeypatch):
 import engine.ops.backup_retention as mod
 folder=make(tmp_path,NOW-40*DAY,monkeypatch);make(tmp_path,NOW-DAY,monkeypatch)
 old=folder/f'backup-{NOW-40*DAY}.enc';new=folder/f'backup-{NOW-DAY}.enc'
 original=mod._no_symlink_in_path
 def race(path):
  if path==old:new.unlink(missing_ok=True)
  return original(path)
 monkeypatch.setattr(mod,'_no_symlink_in_path',race)
 try:mod.prune_old_backups(folder,now=NOW)
 except ValueError:pass
 assert old.exists(), 'never delete last verified copy when newest disappears'
