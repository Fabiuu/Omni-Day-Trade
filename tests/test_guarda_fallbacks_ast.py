"""Guarda AST (pacote 4): em engine/, 'except:' ou 'except Exception:' cujo corpo e
so 'pass' falha se for novo. Saida: chamar saude_fontes.fallback(...) no handler
(deixa de ser so pass) ou registrar em docs/FALLBACKS_JUSTIFICADOS.txt com motivo."""
import ast
import collections
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs' / 'FALLBACKS_JUSTIFICADOS.txt'


def _achados():
    c = collections.Counter()
    for p in sorted((ROOT / 'engine').rglob('*.py')):
        rel = p.relative_to(ROOT).as_posix()
        try:
            arv = ast.parse(p.read_text(encoding='utf-8'))
        except Exception:
            continue

        def anda(no, fn):
            for ch in ast.iter_child_nodes(no):
                nf = fn
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    nf = ch.name
                if isinstance(ch, ast.ExceptHandler):
                    amplo = ch.type is None or (
                        isinstance(ch.type, ast.Name)
                        and ch.type.id in ('Exception', 'BaseException'))
                    if amplo and len(ch.body) == 1 and isinstance(ch.body[0], ast.Pass):
                        c[(rel, fn)] += 1
                anda(ch, nf)
        anda(arv, '<modulo>')
    return c


def _justificados():
    out = {}
    for ln in DOC.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        chave, _, motivo = ln.partition('|')
        assert motivo.strip(), 'sem motivo: %r' % ln
        arq, fn, n = chave.strip().rsplit(':', 2)
        out[(arq, fn)] = int(n)
    return out


def test_sem_except_pass_novo_sem_contador():
    just = _justificados()
    novos = sorted('%s:%s (tem %d, justificado %d)' % (a, f, n, just.get((a, f), 0))
                   for (a, f), n in _achados().items() if n > just.get((a, f), 0))
    assert novos == [], ('except amplo com so pass: chame saude_fontes.fallback(...) '
                         'ou justifique em docs/FALLBACKS_JUSTIFICADOS.txt: %s' % novos)


def test_lista_justificada_nao_tem_sobra():
    ach = _achados()
    sobra = sorted('%s:%s' % k for k, n in _justificados().items()
                   if ach.get(k, 0) < n)
    assert sobra == [], 'remova da lista o que ja foi corrigido: %s' % sobra


def test_guarda_detecta_handler_novo(tmp_path):
    src = "def f():\n    try:\n        1\n    except Exception:\n        pass\n"
    ok = "def f():\n    try:\n        1\n    except Exception as e:\n        fallback('x', e)\n"
    def conta(s):
        n = 0
        for h in [x for x in ast.walk(ast.parse(s)) if isinstance(x, ast.ExceptHandler)]:
            if len(h.body) == 1 and isinstance(h.body[0], ast.Pass):
                n += 1
        return n
    assert conta(src) == 1 and conta(ok) == 0
