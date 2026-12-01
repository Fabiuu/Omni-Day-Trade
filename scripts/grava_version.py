"""Grava o arquivo VERSION (hash de 40 hex) na raiz do pacote, no build.
Uso: python scripts/grava_version.py [--commit HASH40] [--dest DIR]
Sem --commit usa `git rev-parse HEAD` do repo. So escreve VERSION em DEST.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--commit')
    p.add_argument('--dest', default=str(Path(__file__).resolve().parents[1]))
    a = p.parse_args(argv)
    h = a.commit
    if not h:
        h = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=a.dest,
                           capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', h or ''):
        print('commit invalido (precisa de 40 hex)', file=sys.stderr)
        return 2
    (Path(a.dest) / 'VERSION').write_text(h + '\n', encoding='ascii')
    print('VERSION=' + h)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
