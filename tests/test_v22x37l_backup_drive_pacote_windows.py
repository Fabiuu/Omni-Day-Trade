# v22x37l: o backup Drive esta no pacote Windows e a dependencia Google e
# OPCIONAL (lazy, tratada se ausente); numpy/pandas etc nunca viram opcionais.
from pathlib import Path
import pytest
from portable import windows_manifest as m

ROOT = Path(__file__).resolve().parents[1]


def test_drive_backup_no_pacote_windows():
    plan = m.plan_windows_sources(ROOT)
    for f in ('engine/ops/backup_drive.py', 'engine/application/drive_oauth.py',
              'engine/application/windows_credential.py'):
        assert f in plan['files']
    assert plan['third_party_imports'] == ['cryptography', 'websockets']
    assert set(plan['optional_lazy_third_party_imports']) == {
        'google', 'google_auth_oauthlib', 'googleapiclient'}
    assert plan['source_lightweight']


def _tiny(tmp_path, monkeypatch, text):
    (tmp_path / 'entry.py').write_text(text)
    monkeypatch.setattr(m, 'ENTRYPOINTS', ('entry.py',))
    monkeypatch.setattr(m, 'DATA_FILES', ())
    return tmp_path


def test_import_topo_de_modulo_nao_e_opcional(tmp_path, monkeypatch):
    plan = m.plan_windows_sources(_tiny(tmp_path, monkeypatch, 'import google\n'))
    assert plan['third_party_imports'] == ['google']
    assert not plan['source_lightweight']


def test_import_lazy_sem_try_nao_e_opcional(tmp_path, monkeypatch):
    plan = m.plan_windows_sources(_tiny(
        tmp_path, monkeypatch, 'def f():\n    import google\n'))
    assert not plan['source_lightweight']


def test_import_lazy_com_try_importerror_e_opcional(tmp_path, monkeypatch):
    plan = m.plan_windows_sources(_tiny(
        tmp_path, monkeypatch,
        'def f():\n    try:\n        import google\n    except ImportError:\n        pass\n'))
    assert plan['optional_lazy_third_party_imports'] == ['google']
    assert plan['source_lightweight']


def test_heavy_nunca_e_opcional(tmp_path, monkeypatch):
    plan = m.plan_windows_sources(_tiny(
        tmp_path, monkeypatch,
        'def f():\n    try:\n        import pandas\n    except ImportError:\n        pass\n'))
    assert not plan['source_lightweight'] and plan['forbidden_heavy_imports']


def test_backup_drive_upload_sem_lib_vira_indisponivel(monkeypatch, tmp_path):
    import builtins
    from engine.ops import backup_drive as d
    real = builtins.__import__
    def fake(name, *a, **k):
        if name.startswith('googleapiclient'):
            raise ImportError('x')
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, '__import__', fake)
    with pytest.raises(d._DriveIndisponivel):
        d._upload(object(), tmp_path / 'a.enc', 'pasta')
