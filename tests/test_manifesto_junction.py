"""windows_manifest recusa raiz/pasta junction (usa linkguard.is_link). Medido no
Windows real (nao-admin, 3.13): Path.is_symlink()=False para junction, entao o
preflight antigo aceitava raiz junction. Teste real so no Windows; simulado em todo SO."""
import os
import sys

import pytest

from portable import windows_manifest as m


def _tiny(base, monkeypatch):
    (base / 'entry.py').write_text('x=1\n')
    monkeypatch.setattr(m, 'ENTRYPOINTS', ('entry.py',))
    monkeypatch.setattr(m, 'DATA_FILES', ())


def test_raiz_junction_simulada_e_recusada(tmp_path, monkeypatch):
    real = tmp_path / 'real'
    real.mkdir()
    _tiny(real, monkeypatch)
    jct = tmp_path / 'jct'
    jct.mkdir()
    (jct / 'entry.py').write_text('x=1\n')
    monkeypatch.setattr(os.path, 'isjunction',
                        lambda p: str(p) == str(jct), raising=False)
    with pytest.raises(ValueError, match='symlink'):
        m.plan_windows_sources(jct)


def test_raiz_normal_segue_aceita(tmp_path, monkeypatch):
    _tiny(tmp_path, monkeypatch)
    plan = m.plan_windows_sources(tmp_path)
    assert 'entry.py' in plan['files']


@pytest.mark.skipif(sys.platform != 'win32', reason='junction real so existe no Windows')
def test_raiz_junction_real_e_recusada_no_windows(tmp_path, monkeypatch):
    import _winapi
    real = tmp_path / 'real'
    real.mkdir()
    _tiny(real, monkeypatch)
    jct = tmp_path / 'jct'
    _winapi.CreateJunction(str(real), str(jct))
    with pytest.raises(ValueError, match='symlink'):
        m.plan_windows_sources(jct)
