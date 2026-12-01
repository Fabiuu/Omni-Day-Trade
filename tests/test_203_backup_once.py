from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from scripts import run_backup_daily as runner

def setup(monkeypatch,due):
 calls=[]
 @contextmanager
 def slot(*a,**kw):yield SimpleNamespace(due=due,done=lambda:calls.append('done'))
 monkeypatch.setattr(runner,'daily_slot',slot)
 monkeypatch.setattr(runner,'run_backup',lambda *a:calls.append('backup'))
 monkeypatch.setattr(runner,'prune_old_backups',lambda *a,**k: calls.append('prune') or {'deleted':[]})
 monkeypatch.setattr(runner.time,'sleep',lambda *a:pytest.fail('one-shot must never sleep'))
 return calls

def test_once_backups_and_prunes_without_sleep(tmp_path,monkeypatch):
 calls=setup(monkeypatch,True);runner.main(tmp_path,tmp_path/'drive',['x'],once=True)
 assert calls==['backup','done','prune','prune']

def test_once_no_duplicate_when_not_due(tmp_path,monkeypatch):
 calls=setup(monkeypatch,False);runner.main(tmp_path,tmp_path/'drive',['x'],once=True);assert calls==[]

def test_once_prune_failure_does_not_loop(tmp_path,monkeypatch):
 calls=setup(monkeypatch,True)
 def fail(*a,**k):calls.append('prune');raise ValueError('test')
 monkeypatch.setattr(runner,'prune_old_backups',fail);runner.main(tmp_path,tmp_path/'drive',['x'],once=True)
 assert calls==['backup','done','prune','prune']

def test_once_backup_failure_does_not_mark(tmp_path,monkeypatch):
 calls=setup(monkeypatch,True)
 def fail(*a):raise ValueError('test')
 monkeypatch.setattr(runner,'run_backup',fail)
 with pytest.raises(ValueError):runner.main(tmp_path,tmp_path/'drive',['x'],once=True)
 assert calls==[]

def test_once_bool_only(tmp_path):
 with pytest.raises(ValueError):runner.main(tmp_path,tmp_path/'drive',['x'],once=1)
