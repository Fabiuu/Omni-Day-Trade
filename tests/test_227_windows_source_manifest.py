"""Source preflight only, no application module imports/build/install."""
from pathlib import Path
import pytest
from portable import windows_manifest as m

ROOT=Path(__file__).resolve().parents[1]


def test_actual_light_source_closure():
    plan=m.plan_windows_sources(ROOT)
    assert plan['product']=='Omni Day Trade'
    assert plan['source_lightweight']
    assert plan['third_party_imports']==['cryptography','websockets']
    assert 'engine/jobs/local_ecosystem_cycle.py' in plan['files']
    assert 'engine/ops/backup.py' in plan['files']
    assert 'scripts/run_backup.py' in plan['files']
    assert 'engine/storage/schema.sql' in plan['files']
    assert not any(p.startswith(('.git/','.env','.venv/','data/')) for p in plan['files'])
    assert not plan['release_ready'] and not plan['executable_created']
    assert not plan['dependency_lock_verified'] and not plan['windows_verified']


def tiny(tmp_path,monkeypatch,text):
    (tmp_path/'entry.py').write_text(text)
    monkeypatch.setattr(m,'ENTRYPOINTS',('entry.py',))
    monkeypatch.setattr(m,'DATA_FILES',())
    return tmp_path


@pytest.mark.parametrize('text',[ 'import torch\n', 'from pandas import DataFrame\n'])
def test_heavy_dependency_blocks_light_claim(tmp_path,monkeypatch,text):
    plan=m.plan_windows_sources(tiny(tmp_path,monkeypatch,text))
    assert not plan['source_lightweight'] and plan['forbidden_heavy_imports']


def test_dynamic_execution_blocks_static_completeness(tmp_path,monkeypatch):
    plan=m.plan_windows_sources(tiny(tmp_path,monkeypatch,"__import__('some_module')\n"))
    assert not plan['source_lightweight']
    assert plan['dynamic_import_or_execution_files']==['entry.py']


def test_hash_changes_with_source(tmp_path,monkeypatch):
    root=tiny(tmp_path,monkeypatch,'x=1\n')
    a=m.plan_windows_sources(root)['files']['entry.py']['sha256']
    (root/'entry.py').write_text('x=2\n')
    b=m.plan_windows_sources(root)['files']['entry.py']['sha256']
    assert a!=b


def test_symlink_source_rejected(tmp_path,monkeypatch):
    root=tiny(tmp_path,monkeypatch,'x=1\n')
    (root/'target.py').write_text('x=2\n');(root/'entry.py').unlink()
    (root/'entry.py').symlink_to(root/'target.py')
    with pytest.raises(ValueError,match='symlink'):m.plan_windows_sources(root)


def test_unknown_dependency_blocks_light_claim(tmp_path,monkeypatch):
    plan=m.plan_windows_sources(tiny(tmp_path,monkeypatch,'import new_package\n'))
    assert not plan['source_lightweight']
    assert plan['unreviewed_third_party_imports']==['new_package']


@pytest.mark.parametrize('call', [
    "importlib.util.spec_from_file_location('payload','dynamic.py')",
    'spec.loader.exec_module(module)',
    "imp.load_source('payload','dynamic.py')",
    "runpy.run_path('dynamic.py')",
])
def test_file_loaders_block_static_light_claim(tmp_path,monkeypatch,call):
    plan=m.plan_windows_sources(tiny(tmp_path,monkeypatch,call+'\n'))
    assert not plan['source_lightweight']
    assert plan['dynamic_import_or_execution_files']==['entry.py']
