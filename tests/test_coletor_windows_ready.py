"""Coletor pronto para o Windows final (frente via main 22:17): sem fcntl
obrigatório, caminhos via pathlib, nada de Codespace. Prova de import com
fcntl BLOQUEADO em subprocesso limpo (simula o Windows, onde fcntl não
existe) — nenhum módulo do caminho do coletor pode quebrar no import."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

def _symlink_or_skip(link, target, *, is_dir=False):
    """Cria symlink ou pula: usuário Windows padrão não tem o privilégio
    (WinError 1314) e o teste não pode rodar sem o objeto."""
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except OSError:
        import pytest
        pytest.skip("sem privilégio de symlink neste usuário (WinError 1314)")


MODULES = [
    "engine.bridge.pc_cloud_bridge",
    "engine.ops.coletor_fontes",
    "engine.ops.http_fetchers",
    "engine.ops.supervisor",
    "engine.ops.filelock",
    "engine.ops.health_alert",
    "engine.ops.backup_schedule",
    "engine.ops.backup_retention",
    "engine.ops.demo_guard",
    "scripts.run_coletor",
    "scripts.run_backup_daily",
]


@pytest.mark.parametrize("mod", MODULES)
def test_import_sem_fcntl(mod):
    code = (
        "import sys; sys.modules['fcntl'] = None;"
        f"__import__({mod!r}); print('ok')")
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT,
        capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, f"{mod} quebrou sem fcntl: {out.stderr}"
    assert "ok" in out.stdout


def test_codigo_do_coletor_sem_dependencia_de_codespace():
    for rel in ("engine/ops/coletor_fontes.py", "engine/ops/http_fetchers.py",
                "engine/bridge/pc_cloud_bridge.py", "scripts/run_coletor.py"):
        text = (ROOT / rel).read_text(encoding="utf-8").lower()
        assert "codespace" not in text and "código de codespace" not in text


def _runner():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "run_coletor", "scripts/run_coletor.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_keyfile_windows_sem_checagem_posix(tmp_path, monkeypatch):
    m = _runner()
    key = tmp_path / "k.bin"
    key.write_bytes(b"k" * 32)  # Windows reportaria 0666; POSIX aqui exigiria 0600
    monkeypatch.setattr(sys, "platform", "win32")
    assert m._read_key(str(key)) == b"k" * 32
    with pytest.raises(ValueError):
        bad = tmp_path / "bad.bin"
        bad.write_bytes(b"curto")
        m._read_key(str(bad))
    alvo = tmp_path / "alvo.bin"
    alvo.write_bytes(b"k" * 32)
    link = tmp_path / "link.bin"
    _symlink_or_skip(link, alvo)
    with pytest.raises(ValueError):
        m._read_key(str(link))


@pytest.mark.skipif(sys.platform == "win32",
                    reason="chmod POSIX não existe no Windows")
def test_keyfile_posix_exige_0600(tmp_path, monkeypatch):
    m = _runner()
    key = tmp_path / "k.bin"
    key.write_bytes(b"k" * 32)
    os.chmod(key, 0o644)
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ValueError):
        m._read_key(str(key))
    os.chmod(key, 0o600)
    assert m._read_key(str(key)) == b"k" * 32
