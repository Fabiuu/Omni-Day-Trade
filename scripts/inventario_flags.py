"""Gera docs/FLAGS_OPT_IN.md: tabela unica das flags ODT_* lidas no codigo.

So leitura (AST/regex sobre arquivos rastreados de engine/ e scripts/).
Colunas: flag, quem le, valor no perfil do launcher (_PERFIL_ENV_FIXA),
quantos testes citam, nota (efeito/rollback) de docs/FLAGS_OPT_IN_NOTAS.txt.
A tabela e evidencia mecanica; o efeito de cada flag vem das notas."""
import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
_FLAG = re.compile(r'\bODT_[A-Z0-9_]+\b')


def _rastreados(root, pastas):
    # Tracked + NAO commitados (v22x38d/decisão registrada): sem o fallback de
    # --others, um script novo so entra na tabela DEPOIS do commit e a
    # guarda test_flags_opt_in_tabela falha falso no intervalo. O conjunto
    # tracked+untracked e o mesmo antes e depois do commit -> doc estavel.
    out = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others',
                          '--exclude-standard'] + list(pastas), cwd=root,
                         capture_output=True, check=True).stdout
    return sorted(set(x for x in out.decode().split('\0')
                      if x.endswith('.py')))


def perfil(root):
    src = (Path(root) / 'scripts' / 'launcher_demo_continuo.py').read_text(
        encoding='utf-8')
    for no in ast.walk(ast.parse(src)):
        if (isinstance(no, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == '_PERFIL_ENV_FIXA'
                for t in no.targets)):
            return {k.value: v.value for k, v in zip(no.value.keys,
                                                     no.value.values)
                    if isinstance(k, ast.Constant)
                    and isinstance(v, ast.Constant)}
    return {}


def notas(root):
    out = {}
    arq = Path(root) / 'docs' / 'FLAGS_OPT_IN_NOTAS.txt'
    if not arq.is_file():
        return out
    for ln in arq.read_text(encoding='utf-8').splitlines():
        if ln.strip() and not ln.startswith('#'):
            partes = [x.strip() for x in ln.split('|')]
            if len(partes) == 3:
                out[partes[0]] = (partes[1], partes[2])
    return out


def coleta(root):
    lidas, testes = {}, {}
    for rel in _rastreados(root, ('engine', 'scripts')):
        for f in set(_FLAG.findall((Path(root) / rel).read_text(
                encoding='utf-8', errors='ignore'))):
            lidas.setdefault(f, set()).add(rel)
    for rel in _rastreados(root, ('tests',)):
        for f in set(_FLAG.findall((Path(root) / rel).read_text(
                encoding='utf-8', errors='ignore'))):
            testes.setdefault(f, set()).add(rel)
    return lidas, testes


def gera(root=RAIZ):
    lidas, testes = coleta(root)
    perf, nt = perfil(root), notas(root)
    linhas = [
        '# Flags ODT_* (gerado do codigo)', '',
        'Gerado por `python scripts/inventario_flags.py --out '
        'docs/FLAGS_OPT_IN.md`; reproduzivel, so leitura. "No perfil" = valor '
        'em `_PERFIL_ENV_FIXA` do launcher (ligada no DEMO continuo); "-" = '
        'fora do perfil (default do codigo). Nota = efeito e rollback, de '
        'docs/FLAGS_OPT_IN_NOTAS.txt (so as flags com decisao registrada).',
        '', '- flags lidas no codigo: %d; no perfil: %d; com nota: %d.' % (
            len(lidas), len([f for f in lidas if f in perf]),
            len([f for f in lidas if f in nt])), '',
        '| Flag | No perfil | Lida em | Testes | Efeito | Rollback |',
        '|---|---|---|---|---|---|']
    for f in sorted(lidas):
        ef, rb = nt.get(f, ('(sem nota)', '(sem nota)'))
        linhas.append('| %s | %s | %s | %d | %s | %s |' % (
            f, ('`%s`' % perf[f]) if f in perf else '-',
            ', '.join(sorted(lidas[f])[:2]) + (
                ' +%d' % (len(lidas[f]) - 2) if len(lidas[f]) > 2 else ''),
            len(testes.get(f, ())), ef, rb))
    return '\n'.join(linhas) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    t = gera()
    if a.out:
        (RAIZ / a.out).write_text(t, encoding='utf-8')
    else:
        sys.stdout.write(t)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
