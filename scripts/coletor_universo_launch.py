"""Launcher do coletor PUBLICO do universo forex (pacote 6, prioridade 1).

Mesmo estilo do coletor_launch.py: valida os pins sha256 (coletor do
universo, coletor publico e escada que ele reusa, lista dos 25 pares e
schemas) em engine/ops/coleta_universo_pins.json ANTES de importar; recusa
divergencia. --root obrigatorio (sem default). Windows isolado (-I -B) e venv
exato <root>/.venv/Scripts. NAO instala nada: quem instala e o Driver, so
depois do DRY.

Ligar o launcher e a decisao de ligar a coleta: ele liga ODT_COLETA_UNIVERSO
SO dentro do proprio processo. Sem o launcher a flag continua OFF.
Uso: python -I -B <pacote>\\scripts\\coletor_universo_launch.py --root <raiz> [--hours 12]
--gera-pins escreve o arquivo de pins (so no commit de release, no dev).
"""
import argparse
import hashlib
import json
import os
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
PINS = PKG / 'engine' / 'ops' / 'coleta_universo_pins.json'
ARQUIVOS = (
    'engine/ops/coleta_universo.py',
    'engine/ops/coleta_publica_deriv.py',
    'engine/ops/coleta_publica_escada.py',
    'engine/data/forex_universe_20261112.py',
)
SCHEMAS = PKG / 'engine' / 'ops' / 'coleta_publica_schemas'


def _sha(p):
    # CRLF de checkout Windows (core.autocrlf) nao muda o conteudo logico:
    # normaliza antes do hash pra pin valer igual nos dois SOs
    return hashlib.sha256(
        Path(p).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def calcula_pins():
    pins = {n: _sha(PKG / n) for n in ARQUIVOS}
    for s in sorted(SCHEMAS.glob('*.json')):
        pins['schemas/' + s.name] = _sha(s)
    return pins


def valida_pins(pins_path=None):
    esperado = json.loads(Path(pins_path or PINS).read_text(encoding='utf-8'))
    atual = calcula_pins()
    if atual != esperado:
        raise RuntimeError('COLETA_UNIVERSO_PIN_MISMATCH')
    return atual


def no_reparse(path):
    for p in (path, *path.parents):
        if p.is_symlink() or (p.exists() and getattr(p.lstat(), 'st_file_attributes', 0) & 0x400):
            raise RuntimeError('REPARSE_REFUSED')


@contextmanager
def streams(log):
    names = ('stdout', 'stderr', '__stdout__', '__stderr__')
    old = {n: getattr(sys, n) for n in names}
    try:
        for n in names:
            setattr(sys, n, log)
        yield
    finally:
        log.flush()
        os.fsync(log.fileno())
        for n, v in old.items():
            setattr(sys, n, v)


def executa(root, hours, log):
    valida_pins()
    sys.path.insert(0, str(PKG))
    oldargv = sys.argv[:]
    try:
        with streams(log):
            os.environ['ODT_COLETA_UNIVERSO'] = '1'   # so neste processo
            from engine.ops import coleta_universo as col
            rc = col.main(['--hours', str(hours), '--root', str(root)])
        raise SystemExit(rc)
    except SystemExit:
        raise
    except BaseException:
        with streams(log):
            traceback.print_exc()
        raise
    finally:
        sys.argv = oldargv


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', type=Path)
    ap.add_argument('--hours', type=int, default=12)
    ap.add_argument('--gera-pins', action='store_true')
    a = ap.parse_args(argv)
    if a.gera_pins:
        PINS.write_text(json.dumps(calcula_pins(), sort_keys=True, indent=1) + '\n', encoding='utf-8')
        return 0
    if a.root is None:
        raise RuntimeError('COLETA_ROOT_REQUIRED')
    if os.name != 'nt' or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise RuntimeError('WINDOWS_ISOLATED_REQUIRED')
    root = a.root.absolute()
    exe = Path(sys.executable)
    if exe.parent != root / '.venv' / 'Scripts' or exe.name not in ('python.exe', 'pythonw.exe'):
        raise RuntimeError('EXPECTED_COLLECTOR_VENV')
    no_reparse(root)
    os.chdir(root)
    logs = root / 'collector-universo-logs'
    logs.mkdir(exist_ok=True)
    with (logs / ('universo-' + str(time.time_ns()) + '.log')).open('x', encoding='utf-8', buffering=1) as log:
        executa(root, a.hours, log)


if __name__ == '__main__':
    main()
