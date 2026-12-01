"""Catraca (pacote 4): Path.is_symlink()/os.path.islink fora de linkguard so nos
arquivos de docs/IS_SYMLINK_JUSTIFICADOS.txt, e so ate N usos. Migrar para
engine.ops.linkguard.is_link (ve junction do Windows) reduz a lista; nunca cresce."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs' / 'IS_SYMLINK_JUSTIFICADOS.txt'


def _usos():
    out = {}
    for d in ('engine', 'scripts', 'portable'):
        for p in sorted((ROOT / d).rglob('*.py')):
            rel = p.relative_to(ROOT).as_posix()
            if rel == 'engine/ops/linkguard.py':
                continue
            try:
                t = ast.parse(p.read_text(encoding='utf-8'))
            except Exception:
                continue
            n = sum(1 for x in ast.walk(t)
                    if isinstance(x, ast.Attribute) and x.attr in ('is_symlink', 'islink'))
            if n:
                out[rel] = n
    return out


def _lista():
    out = {}
    for ln in DOC.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        chave, _, motivo = ln.partition('|')
        assert motivo.strip(), ln
        arq, _, n = chave.strip().rpartition(':')
        out[arq] = int(n)
    return out


def test_sem_is_symlink_novo():
    lst = _lista()
    novos = sorted('%s (tem %d, lista %d)' % (a, n, lst.get(a, 0))
                   for a, n in _usos().items() if n > lst.get(a, 0))
    assert novos == [], 'use engine.ops.linkguard.is_link: %s' % novos


def test_lista_sem_sobra():
    u = _usos()
    sobra = sorted(a for a, n in _lista().items() if u.get(a, 0) < n)
    assert sobra == [], 'ja migrado, remova/ajuste a linha: %s' % sobra
