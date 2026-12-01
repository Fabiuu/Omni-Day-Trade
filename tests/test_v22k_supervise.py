# v22k (decisão registrada): supervise.py do host VERSIONADO no repo.
# Fonte sanitizada pelo Driver (sha256 442cfbef...). Deltas: Python do
# filho via env OMNI_SUPERVISOR_PYTHON (fail-closed), -Xutf8 no argv
# do filho (Driver 12:52), guard __main__ no fim (bug do original).
# safe_runtime/trainer NAO estao no repo: stubados via sys.modules.
import importlib.util
import sys
import types
from pathlib import Path

import pytest

SRC = (Path(__file__).resolve().parent.parent
       / 'scripts' / 'host_supervise.py')


def _carrega(monkeypatch, tmp_path, env_python=None):
    sr = types.ModuleType('safe_runtime')
    sr.BASE = tmp_path

    class _Latch:
        @staticmethod
        def exists():
            return False

    sr.LATCH = _Latch()

    class OwnerLock:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    sr.OwnerLock = OwnerLock
    monkeypatch.setitem(sys.modules, 'safe_runtime', sr)
    monkeypatch.setitem(sys.modules, 'trainer', types.ModuleType('trainer'))
    if env_python is None:
        monkeypatch.delenv('OMNI_SUPERVISOR_PYTHON', raising=False)
    else:
        monkeypatch.setenv('OMNI_SUPERVISOR_PYTHON', env_python)
    spec = importlib.util.spec_from_file_location('host_supervise', SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_env_ausente_falha_fechado(monkeypatch, tmp_path):
    mod = _carrega(monkeypatch, tmp_path)
    assert mod.PYTHON is None
    monkeypatch.setattr(sys, 'argv', ['supervise', '--one-child'])
    with pytest.raises(RuntimeError, match='OMNI_SUPERVISOR_PYTHON'):
        mod._main()


def test_filho_leva_xutf8_antes_do_I(monkeypatch, tmp_path):
    # sys.executable da venv e symlink (reprovado por design); o teste
    # aponta supervisor e env para um arquivo real python.exe.
    fake_py = tmp_path / 'python.exe'
    fake_py.write_bytes(b'x')
    monkeypatch.setattr(sys, 'executable', str(fake_py))
    mod = _carrega(monkeypatch, tmp_path, env_python=str(fake_py))
    capturado = {}

    class _Filho:
        pid = 4321
        returncode = 0

        def poll(self):
            return 0  # saiu na hora: codigo 0 = STOP_NO_RESTART

    def _popen(argv, **kw):
        capturado['argv'] = argv
        return _Filho()

    class _Probe:
        returncode = 0

    monkeypatch.setattr(mod.subprocess, 'Popen', _popen)
    monkeypatch.setattr(mod.subprocess, 'run', lambda *a, **k: _Probe())
    monkeypatch.setattr(sys, 'argv', ['supervise', '--one-child'])
    mod._main()
    argv = capturado['argv']
    assert '-Xutf8' in argv
    assert argv.index('-Xutf8') < argv.index('-I')
    assert argv[0] == str(fake_py)


def test_sem_one_child_recusa(monkeypatch, tmp_path):
    mod = _carrega(monkeypatch, tmp_path, env_python=sys.executable)
    monkeypatch.setattr(sys, 'argv', ['supervise'])
    with pytest.raises(RuntimeError, match='ONE_CHILD'):
        mod._main()


def test_child_exit_action_mapa():
    assert SRC.read_text(encoding='utf-8')
    ns = {}
    # funcao pura extraida do fonte sem importar o modulo
    import ast as _ast
    arv = _ast.parse(SRC.read_text(encoding='utf-8'))
    for no in arv.body:
        if getattr(no, 'name', None) == 'child_exit_action':
            exec(compile(_ast.Module([no], []), '<x>', 'exec'), ns)
    f = ns['child_exit_action']
    assert f(0, False, True) == 'STOP_NO_RESTART'
    assert f(42, False, True) == 'STOP_NO_RESTART'
    assert f(43, False, True) == 'STOP_NO_RESTART'
    assert f(1, True, True) == 'STOP_NO_RESTART'  # latch manda
    assert f(1, False, True) == 'EXTERNAL_RESTART'
    assert f(1, False, False) == 'INTERNAL_RESTART'


def test_executable_allowed_regras(tmp_path):
    ns = {}
    import ast as _ast
    arv = _ast.parse(SRC.read_text(encoding='utf-8'))
    for no in arv.body:
        if getattr(no, 'name', None) == 'executable_allowed':
            exec(compile(_ast.Module([no], []), '<x>', 'exec'),
                 dict(__import__=__import__))
    # reimporta com deps reais (os/Path)
    globs = {'os': __import__('os'), 'Path': Path}
    for no in arv.body:
        if getattr(no, 'name', None) == 'executable_allowed':
            exec(compile(_ast.Module([no], []), '<x>', 'exec'), globs)
    f = globs['executable_allowed']
    real = tmp_path / 'python.exe'
    real.write_bytes(b'x')
    assert f(real, real) is True
    # pythonw.exe irmao no MESMO dir: ok
    assert f(tmp_path / 'pythonw.exe', real) is False  # nao existe
    (tmp_path / 'pythonw.exe').write_bytes(b'x')
    assert f(tmp_path / 'pythonw.exe', real) is True
    # outro diretorio: recusa
    outro = tmp_path / 'out' / 'python.exe'
    outro.parent.mkdir()
    outro.write_bytes(b'x')
    assert f(outro, real) is False
    # symlink: recusa
    if hasattr(__import__('os'), 'symlink'):
        link = tmp_path / 'link.exe'
        try:
            link.symlink_to(real)
            assert f(link, real) is False
        except OSError:
            pass


def test_guard_main_no_fim_do_arquivo():
    linhas = [l for l in SRC.read_text(encoding='utf-8').splitlines()
              if l.strip()]
    assert linhas[-1].startswith("if __name__=='__main__'")
    corpo = SRC.read_text(encoding='utf-8')
    assert corpo.index('def main(') < corpo.index(
        "if __name__=='__main__'")


def test_hidden_options_linux_vazio(monkeypatch, tmp_path):
    mod = _carrega(monkeypatch, tmp_path, env_python=sys.executable)
    if sys.platform.startswith('linux'):
        assert mod.hidden_options() == {}
