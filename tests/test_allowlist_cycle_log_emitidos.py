"""Falha se algum campo passado a log_cycle(...) nao estiver no allowlist do
cycle-log (antes o campo sumia em silencio). Campos com **kwargs dinamicos
nao sao verificaveis aqui. LEGADO_FORA = lacunas ja existentes na data deste
teste: so pode ENCOLHER; um campo novo fora do allowlist reprova."""
import ast
from pathlib import Path

ARQ = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'
LEGADO_FORA = frozenset(
    {'contract_id', 'memorias'})


def _arvore():
    return ast.parse(ARQ.read_text(encoding='utf-8'))


def _allowlist(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if isinstance(c, ast.Tuple) and len(c.elts) > 50:
                    return {e.value for e in c.elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError('allowlist do log_cycle nao encontrado')


def _emitidos(tree):
    out = {}
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == 'log_cycle'):
            for kw in n.keywords:
                if kw.arg is not None:
                    out.setdefault(kw.arg, n.lineno)
    return out


def test_campos_emitidos_estao_no_allowlist():
    t = _arvore()
    permitido = _allowlist(t)
    faltam = {k: l for k, l in _emitidos(t).items()
              if k not in permitido and k not in LEGADO_FORA}
    assert not faltam, ('campo(s) emitido(s) a log_cycle fora do allowlist '
                        '(sumiriam em silencio): %r' % faltam)


def test_legado_nao_cresce_e_so_lista_o_que_ainda_falta():
    t = _arvore()
    permitido = _allowlist(t)
    emitidos = _emitidos(t)
    obsoletos = [k for k in LEGADO_FORA
                 if k in permitido or k not in emitidos]
    assert not obsoletos, ('remova de LEGADO_FORA: %r' % sorted(obsoletos))
