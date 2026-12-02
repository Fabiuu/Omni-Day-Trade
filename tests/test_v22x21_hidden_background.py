"""Background children stay hidden on Windows; no broker/network use."""
import ast
from pathlib import Path
from scripts import launcher_demo_continuo as launcher
from scripts import runner_watchdog as watchdog

ROOT = Path(__file__).resolve().parent.parent


def test_windows_helpers_set_console_and_visibility_flags(monkeypatch):
    import subprocess
    import types
    class Startup:
        dwFlags = 0
        wShowWindow = None
    # Replace each module's os reference, not global os.name/pathlib behavior.
    fake_os = types.SimpleNamespace(name='nt')
    monkeypatch.setattr(launcher, 'os', fake_os)
    monkeypatch.setattr(watchdog, 'os', fake_os)
    monkeypatch.setattr(subprocess, 'STARTUPINFO', Startup, raising=False)
    monkeypatch.setattr(subprocess, 'STARTF_USESHOWWINDOW', 1, raising=False)
    monkeypatch.setattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    for module in (launcher, watchdog):
        kwargs = module._hidden_spawn_kwargs()
        assert kwargs['creationflags'] == 0x08000000
        assert kwargs['startupinfo'].dwFlags & 1
        assert kwargs['startupinfo'].wShowWindow == 0


def test_launcher_all_background_subprocess_calls_have_hidden_options():
    tree = ast.parse((ROOT / 'scripts/launcher_demo_continuo.py').read_text())
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call): continue
        func = node.func
        is_spawn = (isinstance(func, ast.Attribute) and func.attr == 'run'
                    and isinstance(func.value, ast.Name) and func.value.id == 'subprocess')
        is_spawn |= isinstance(func, ast.Name) and func.id in ('run', 'popen')
        if is_spawn:
            found.append(node)
            assert any(k.arg is None and isinstance(k.value, ast.Call)
                       and isinstance(k.value.func, ast.Name)
                       and k.value.func.id == '_hidden_spawn_kwargs' for k in node.keywords)
    # 5 chamadas: news (run L371), git rev-parse (run L611), spawn runner (run L829),
    # _stop_child_args powershell (run L1356, #77) e popen do runner sem console (L1454).
    assert len(found) == 5


def test_news_task_requires_windowless_python():
    source = (ROOT / 'scripts/install_news_runtime_task.ps1').read_text()
    assert "$PythonExe = $windowless" in source
    assert "'pythonw.exe'" in source


def test_watchdog_passes_hidden_flags_without_changing_exit_policy(tmp_path, monkeypatch):
    from types import SimpleNamespace
    calls = []
    monkeypatch.setattr(watchdog, '_hidden_spawn_kwargs', lambda: {'creationflags': 0x08000000})
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)
    for logging in ([], ['--child-log', str(tmp_path / 'child.log')]):
        rc = watchdog.main(['--log', str(tmp_path / 'events.jsonl'), *logging,
                            '--', 'runner'], run=run)
        assert rc == 0
    assert len(calls) == 2
    assert all(kwargs['creationflags'] == 0x08000000 for _, kwargs in calls)


def test_catalog_retains_process_group_and_disables_console():
    source = (ROOT / 'engine/data/forex_public_catalog_process.py').read_text()
    assert 'subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW' in source
    assert "ntpath.dirname(sys.executable), 'pythonw.exe'" in source
