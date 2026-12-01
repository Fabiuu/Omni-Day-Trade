#!/usr/bin/env python3
"""Guard de nomes versionados (decisão registrada): nenhum arquivo
versionado pode ter ':' ou backslash no nome (junk de path Windows tipo
'C:\\omnidayt\\logs\\erros.log' quebrou o pacote v22m2e no host).
Roda no inicio de scripts/run_tests.py (CI local) e pode ser ligado
como pre-commit via: git config core.hooksPath .githooks
"""
import subprocess
import sys


def nomes_invalidos():
    out = subprocess.run(['git', 'ls-files'], capture_output=True,
                         text=True, check=True).stdout.splitlines()
    return [n for n in out if ':' in n or '\\' in n or n.startswith('/')]


def main():
    bad = nomes_invalidos()
    if bad:
        print('check_filenames: nomes invalidos versionados:', file=sys.stderr)
        for n in bad[:10]:
            print('  ' + n, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
