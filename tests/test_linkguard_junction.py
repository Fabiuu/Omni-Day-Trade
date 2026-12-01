"""linkguard.is_link: symlink e junction; usado por secret_store e forex_demo_relay."""
import os

import pytest

from engine.ops import linkguard
from engine.ops.linkguard import is_link
from engine.ops.secret_store import SecretStore


def test_arquivo_e_pasta_normais_nao_sao_link(tmp_path):
    (tmp_path / 'a.txt').write_text('x')
    assert not is_link(tmp_path) and not is_link(tmp_path / 'a.txt')


def test_inexistente_nao_e_link(tmp_path):
    assert not is_link(tmp_path / 'nao_existe')
    assert not is_link(tmp_path / 'a.txt' / 'filho')


def test_symlink_e_link(tmp_path):
    (tmp_path / 'alvo').mkdir()
    try:
        os.symlink(tmp_path / 'alvo', tmp_path / 'lnk')
    except (OSError, NotImplementedError):
        pytest.skip('sem symlink')
    assert is_link(tmp_path / 'lnk')


def test_junction_simulada_e_link(tmp_path, monkeypatch):
    alvo = tmp_path / 'jct'
    alvo.mkdir()
    monkeypatch.setattr(linkguard.os.path, 'isjunction',
                        lambda p: str(p) == str(alvo), raising=False)
    assert is_link(alvo) and not is_link(tmp_path)


def test_python_antigo_usa_atributo_de_reanalise(tmp_path, monkeypatch):
    alvo = tmp_path / 'jct'
    alvo.mkdir()
    monkeypatch.delattr(linkguard.os.path, 'isjunction', raising=False)
    real = os.lstat

    class _St:
        st_file_attributes = 0x400
    monkeypatch.setattr(linkguard.os, 'lstat',
                        lambda p: _St() if str(p) == str(alvo) else real(p))
    assert is_link(alvo)
    assert not is_link(tmp_path)


def test_erro_inesperado_e_fail_closed(tmp_path, monkeypatch):
    def _boom(self):
        raise PermissionError('x')
    monkeypatch.setattr(linkguard.Path, 'is_symlink', _boom)
    assert is_link(tmp_path) is True


def _store(tmp_path):
    return SecretStore(tmp_path / 's', protect=lambda b: b[::-1],
                       unprotect=lambda b: b[::-1])


def test_secret_store_normal_funciona(tmp_path):
    s = _store(tmp_path)
    s.store('chave1', 'valor')
    assert s.load('chave1') == 'valor'


def test_secret_store_recusa_pasta_junction(tmp_path, monkeypatch):
    s = _store(tmp_path)
    s.store('chave1', 'valor')
    monkeypatch.setattr(linkguard.os.path, 'isjunction',
                        lambda p: str(p) == str(s.dir), raising=False)
    with pytest.raises(ValueError, match='store_symlink_recusado'):
        s.load('chave1')
