"""Paridade do check de link inline de scripts/host_supervise.executable_allowed
(copia minima, o script roda fora do pacote) com engine.ops.linkguard.is_link."""
import ast
import os
from pathlib import Path

import pytest

from engine.ops import linkguard

SRC = Path(__file__).resolve().parent.parent / 'scripts' / 'host_supervise.py'


def _f():
    arv = ast.parse(SRC.read_text(encoding='utf-8'))
    g = {'os': os, 'Path': Path}
    for no in arv.body:
        if getattr(no, 'name', None) == 'executable_allowed':
            exec(compile(ast.Module([no], []), '<x>', 'exec'), g)
    return g['executable_allowed']


def test_script_nao_importa_engine():
    arv = ast.parse(SRC.read_text(encoding='utf-8'))
    mods = [getattr(n, 'module', None) or ' '.join(a.name for a in n.names)
            for n in ast.walk(arv) if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not any(str(m).startswith('engine') for m in mods)


def test_arquivo_normal_permitido_e_paridade(tmp_path):
    exe = tmp_path / 'python.exe'
    exe.write_bytes(b'x')
    assert _f()(exe, exe) is True and linkguard.is_link(exe) is False


def test_junction_simulada_recusada_como_o_linkguard(tmp_path, monkeypatch):
    exe = tmp_path / 'python.exe'
    exe.write_bytes(b'x')
    monkeypatch.setattr(os.path, 'isjunction', lambda p: str(p) == str(exe), raising=False)
    assert linkguard.is_link(exe) is True
    assert _f()(exe, exe) is False


def test_symlink_real_recusado(tmp_path):
    real = tmp_path / 'real.exe'
    real.write_bytes(b'x')
    ln = tmp_path / 'python.exe'
    try:
        os.symlink(real, ln)
    except (OSError, NotImplementedError):
        pytest.skip('sem symlink')
    assert linkguard.is_link(ln) is True and _f()(ln, ln) is False


def test_erro_de_leitura_fail_closed(tmp_path, monkeypatch):
    exe = tmp_path / 'python.exe'
    exe.write_bytes(b'x')

    def boom(self):
        raise PermissionError('x')
    monkeypatch.setattr(Path, 'is_symlink', boom)
    assert linkguard.is_link(exe) is True
    assert _f()(exe, exe) is False
