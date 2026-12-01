"""Executor unico da suite de testes do Omni Day Trade.

Regras duras deste runner (nao contornar):
- f9v (decisão registrada, refinando 11:07:04): a SUITE roda com
  pytest -n auto (xdist) por padrao, com PYTHONHASHSEED=0 fixo no
  ambiente do filho (a colecao precisa ser identica entre workers: a
  ordem de parametrizacao de test_forex_proposal depende do seed).
  So a suite tem paralelismo de processos; o guard continua
  bloqueando -n/--numprocesses vindos de fora (o runner controla o
  -n). Sem xdist instalado, cai para serial com aviso no log.
  RUN_TESTS_SERIAL=1 forca serial (depuracao). Continua UMA suite
  por vez (flock do run_tests.sh): o xdist e paralelismo de
  processos DENTRO da mesma suite, nao de suites nem de agentes.
- Grava o exit code em arquivo (ops/test-runs/exit_code.txt) de forma atomica.
- Log completo em ops/test-runs/pytest-last.log.
- Chamado somente via scripts/run_tests.sh (flock + setsid + timeout).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_DIR = REPO_ROOT / "ops" / "test-runs"
EXIT_CODE_FILE = RUN_DIR / "exit_code.txt"
LOG_FILE = RUN_DIR / "pytest-last.log"

BLOCKED_PREFIXES = ("-n", "--numprocesses")


def _serial_forcado(env=None) -> bool:
    env = os.environ if env is None else env
    return env.get("RUN_TESTS_SERIAL") == "1"


def _xdist_disponivel() -> bool:
    import importlib.util
    return importlib.util.find_spec("xdist") is not None


def _check_serial(argv: list[str]) -> None:
    # O -n e do runner; argumento de fora continua proibido.
    for arg in argv:
        if any(arg == p or arg.startswith(p + "=") for p in BLOCKED_PREFIXES):
            raise SystemExit(f"run_tests: paralelismo proibido (argumento bloqueado: {arg})"
                             " - o runner ja controla o -n da suite")


def _usa_xdist(env=None) -> bool:
    return not _serial_forcado(env) and _xdist_disponivel()


def _argv_final(argv: list[str], *, xdist_on: bool) -> list[str]:
    if xdist_on:
        return ["-n", "auto", *argv]
    return list(argv)


def _env_filho(env=None) -> dict:
    env = dict(os.environ if env is None else env)
    # seed fixo: a colecao precisa ser identica entre os workers do
    # xdist (a ordem de parametrizacao depende do hash seed). No
    # serial a ordem nao importa; fixar nao muda o resultado.
    env["PYTHONHASHSEED"] = "0"
    return env


def _write_exit_code(code: int) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(RUN_DIR), prefix=".exit_code.", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{code}\n")
        os.replace(tmp, EXIT_CODE_FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv: list[str]) -> int:
    _check_serial(argv)
    xdist_on = _usa_xdist()
    argv = _argv_final(argv, xdist_on=xdist_on)
    # decisão registrada: barra nome versionado com ':' ou backslash
    # (subprocesso: run_tests.py roda com sys.path em scripts/)
    import subprocess as _sp
    import os as _os
    rc = _sp.run([sys.executable,
                  _os.path.join(_os.path.dirname(__file__),
                                'check_filenames.py')]).returncode
    if rc:
        return rc
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", *argv]
    code = 1
    with LOG_FILE.open("w", encoding="utf-8", errors="replace") as log:
        log.write("cmd: " + " ".join(cmd) + "\n")
        log.write("modo: " + ("xdist -n auto" if xdist_on else "serial")
                  + "\n")
        log.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            env=_env_filho(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            log.write(line)
        code = proc.wait()
    _write_exit_code(code)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
