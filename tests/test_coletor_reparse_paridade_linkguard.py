"""Os 3 arquivos do coletor mantem checagem de link propria (nao migram: um e pinado).
Paridade com engine.ops.linkguard: junction simulada (atributo de reanalise 0x400 + isjunction)
e recusada nos dois; arquivo normal passa nos dois; symlink real recusado nos dois."""
import importlib.util
import os
from pathlib import Path

import pytest

from engine.ops import linkguard
from engine.ops import coleta_publica_deriv as D

REPO = Path(__file__).resolve().parent.parent
_s = importlib.util.spec_from_file_location('coletor_launch_par', REPO / 'scripts' / 'coletor_launch.py')
L = importlib.util.module_from_spec(_s)
_s.loader.exec_module(L)


def _recusa_deriv(p):
    try:
        D.no_reparse(p)
        return False
    except D.Refused:
        return True


def _recusa_launch(p):
    try:
        L.no_reparse(p)
        return False
    except RuntimeError:
        return True


def _simula_junction(monkeypatch, alvo):
    alvo = Path(alvo)
    monkeypatch.setattr(os.path, 'isjunction', lambda p: str(p) == str(alvo), raising=False)
    orig = Path.lstat

    class _St:
        def __init__(self, st):
            self._st = st
            self.st_file_attributes = 0x400

        def __getattr__(self, n):
            return getattr(self._st, n)

    def lstat(self):
        st = orig(self)
        return _St(st) if str(self) == str(alvo) else st
    monkeypatch.setattr(Path, 'lstat', lstat)


def test_caminho_normal_passa_nos_tres(tmp_path):
    f = tmp_path / 'a.txt'
    f.write_text('x')
    assert linkguard.is_link(f) is False
    assert _recusa_deriv(f) is False and _recusa_launch(f) is False


def test_junction_simulada_recusada_nos_tres(tmp_path, monkeypatch):
    j = tmp_path / 'j'
    j.mkdir()
    f = j / 'dentro.txt'
    f.write_text('x')
    _simula_junction(monkeypatch, j)
    assert linkguard.is_link(j) is True
    assert _recusa_deriv(f) is True and _recusa_launch(f) is True


def test_symlink_real_recusado_nos_tres(tmp_path):
    (tmp_path / 'alvo').mkdir()
    (tmp_path / 'alvo' / 'f.txt').write_text('x')
    try:
        os.symlink(tmp_path / 'alvo', tmp_path / 'l', target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('sem symlink')
    f = tmp_path / 'l' / 'f.txt'
    assert linkguard.is_link(tmp_path / 'l') is True
    assert _recusa_deriv(f) is True and _recusa_launch(f) is True
