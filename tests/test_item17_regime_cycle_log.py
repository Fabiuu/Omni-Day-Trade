"""Item 17 patch 2 (ordem registrada 09/12): 'regime' entra na allowlist do
cycle-log e as linhas de decisao da borda o emitem - SO observabilidade
(mesmo valor ja gravado na linha de votos, v22x36f-2), zero influencia na
decisao de trade."""
import ast
from pathlib import Path

ARQ = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'


def _arvore():
    return ast.parse(ARQ.read_text(encoding='utf-8'))


def _funcao(tree, nome):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.name == nome:
            return n
    raise AssertionError('funcao %s nao encontrada' % nome)


def test_regime_na_allowlist_do_log_cycle():
    fn = _funcao(_arvore(), 'log_cycle')
    for c in ast.walk(fn):
        if isinstance(c, ast.Tuple) and len(c.elts) > 50:
            campos = {e.value for e in c.elts
                      if isinstance(e, ast.Constant)}
            assert 'regime' in campos
            return
    raise AssertionError('allowlist do log_cycle nao encontrado')


def test_linhas_de_decisao_emitem_regime_do_ciclo():
    # _tail_compra_borda calcula _regime_ciclo uma vez (try/except = None)
    # e TODA linha log_cycle(symbol=..., direction=...) da decisao o leva.
    fn = _funcao(_arvore(), '_tail_compra_borda')
    nomes = {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign)
             for t in n.targets if isinstance(t, ast.Name)}
    assert '_regime_ciclo' in nomes
    chamadas = [n for n in ast.walk(fn)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == 'log_cycle'
                and any(k.arg == 'symbol' for k in n.keywords)]
    assert chamadas
    sem = [n.lineno for n in chamadas
           if not any(k.arg == 'regime' for k in n.keywords)]
    assert not sem, ('linha(s) de decisao sem regime= (sumiriam do '
                     'cycle-log): %r' % sem)
