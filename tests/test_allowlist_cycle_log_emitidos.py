"""Falha se algum campo passado a log_cycle(...) nao estiver no allowlist do
cycle-log (antes o campo sumia em silencio). Inclui as chaves literais de
dict passado via ** (item 11: o resumo ev15_* ia por **dict e sumia fora
do allowlist). LEGADO_FORA = lacunas ja existentes na data deste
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


def _emitidos_dinamicos(tree):
    # Chaves literais de dict passado via ** a log_cycle (ex.: o
    # resumo ev15_* do item 11): tambem somem em silencio fora do
    # allowlist, igual a kwarg nomeado.
    out = {}
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == 'log_cycle'):
            for kw in n.keywords:
                if kw.arg is None:
                    for d in ast.walk(kw.value):
                        if isinstance(d, ast.Dict):
                            for k in d.keys:
                                if isinstance(k, ast.Constant) \
                                        and type(k.value) is str:
                                    out.setdefault(k.value, n.lineno)
    return out


def test_campos_dinamicos_estao_no_allowlist():
    t = _arvore()
    permitido = _allowlist(t)
    dinamicos = _emitidos_dinamicos(t)
    # Item 11: o resumo EV 15min precisa estar entre os dinamicos
    # emitidos e dentro do allowlist real.
    assert {'ev15_melhor', 'ev15_ev', 'ev15_motivo'} <= set(dinamicos)
    faltam = {k: l for k, l in dinamicos.items()
              if k not in permitido and k not in LEGADO_FORA}
    assert not faltam, ('campo(s) dinamico(s) a log_cycle fora do '
                        'allowlist (sumiriam em silencio): %r' % faltam)


def test_legado_nao_cresce_e_so_lista_o_que_ainda_falta():
    t = _arvore()
    permitido = _allowlist(t)
    emitidos = _emitidos(t)
    obsoletos = [k for k in LEGADO_FORA
                 if k in permitido or k not in emitidos]
    assert not obsoletos, ('remova de LEGADO_FORA: %r' % sorted(obsoletos))
