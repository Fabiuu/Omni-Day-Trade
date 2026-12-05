import subprocess
from pathlib import Path


def _linha_pre_pr() -> str:
    texto = Path("scripts/pre_pr.sh").read_text(encoding="utf-8")
    linhas = [
        linha
        for linha in texto.splitlines()
        if linha.startswith('if ! "$PY" -m ruff --version')
    ]
    assert len(linhas) == 1
    return linhas[0]


def _fake_py(tmp_path: Path, ruffdir: Path) -> str:
    fake = tmp_path / "py"
    fake.write_text(
        "#!/bin/sh\ncase \":$PYTHONPATH:\" in *\":$RUFFDIR:\"*) exit 0;; *) exit 1;; esac\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return str(fake)


def test_pre_pr_ruff_dirs_aceita_home_local(tmp_path):
    ruffdir = tmp_path / ".local" / "ruff"
    ruffdir.mkdir(parents=True)
    linha = _linha_pre_pr()
    resultado = subprocess.run(
        ["bash", "-c", f'{linha}; echo "$PYTHONPATH"'],
        env={
            "PATH": "/usr/bin:/bin",
            "PY": _fake_py(tmp_path, ruffdir),
            "RUFFDIR": str(ruffdir),
            "HOME": str(tmp_path),
            "PYTHONPATH": "",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert str(ruffdir) in resultado.stdout


def test_pre_pr_ruff_dirs_nao_acessa_home_vazio(tmp_path):
    ruffdir = tmp_path / ".local" / "ruff"
    home = tmp_path / "home-vazio"
    home.mkdir()
    linha = _linha_pre_pr()
    resultado = subprocess.run(
        ["bash", "-c", f'{linha}; echo "$PYTHONPATH"'],
        env={
            "PATH": "/usr/bin:/bin",
            "PY": _fake_py(tmp_path, ruffdir),
            "RUFFDIR": str(ruffdir),
            "HOME": str(home),
            "PYTHONPATH": "",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert str(ruffdir) not in resultado.stdout
