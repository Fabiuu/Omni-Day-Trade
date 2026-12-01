"""Pre-flight do ambiente para o aceite 1 DEMO no PC do host (Windows).

Somente stdlib, somente leitura (a unica escrita e uma sonda temporaria na
pasta de trabalho, removida em seguida). Imprime linhas OK/FALHA e sai com 0
quando tudo passa, 1 caso contrario. Uso: python scripts/win_env_check.py
[pasta_de_trabalho]
"""
import importlib
import platform
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MIN_PYTHON = (3, 11)
REQUIRED_FILES = (
    'scripts/aceite_1_live_demo.py',
    'requirements-aceite1.txt',
    'engine/storage/schema.sql',
)
REQUIRED_IMPORTS = ('websockets', 'httpx', 'keyring')


def check_python():
    ok = sys.version_info >= MIN_PYTHON
    return ok, 'python %s (minimo %s)' % (
        platform.python_version(), '.'.join(str(v) for v in MIN_PYTHON))


def check_platform():
    system = platform.system()
    return system == 'Windows', 'plataforma %s (esperado Windows do host)' % system


def check_repo_files():
    missing = [f for f in REQUIRED_FILES if not (REPO_ROOT / f).is_file()]
    if missing:
        return False, 'faltando no repo: ' + ', '.join(missing)
    return True, 'arquivos do repo presentes'


def check_imports():
    missing = []
    for name in REQUIRED_IMPORTS:
        try:
            importlib.import_module(name)
        except Exception:
            missing.append(name)
    if missing:
        return False, 'sem import: ' + ', '.join(missing)
    return True, 'dependencias importaveis'


def check_work_root(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / '.env-check.tmp'
        probe.write_text('ok', encoding='ascii')
        probe.unlink()
        return True, 'pasta de trabalho gravavel: %s' % path
    except Exception:
        return False, 'pasta de trabalho NAO gravavel: %s' % path


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    work_root = Path(argv[0]) if argv else REPO_ROOT / 'work-aceite1'
    checks = [check_python(), check_platform(), check_repo_files(),
              check_imports(), check_work_root(work_root)]
    failed = 0
    for ok, label in checks:
        print(('OK    ' if ok else 'FALHA ') + label)
        failed += 0 if ok else 1
    if failed:
        print('resultado: %d checagem(ns) falharam' % failed)
        return 1
    print('resultado: ambiente pronto para o aceite 1 DEMO')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
