"""Item 17 patch 2 (ordem registrada 09/12, criterio 10/12): 'regime' na
allowlist do cycle-log e nas linhas de decisao da borda - SO observabilidade
(mesmo valor da linha de votos, v22x36f-2), zero influencia na decisao.
Criterios do dono: valor entra como argumento ja resolvido na chamada
(omitido quando ausente, nunca 'regime': null), NADA dentro do pause-gate
(bloco que teste antigo extrai via AST) e nenhum teste antigo editado."""
import ast
from pathlib import Path

ARQ = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'


def _arvore():
    return ast.parse(ARQ.read_text(encoding='utf-8'))


def _tail(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.AsyncFunctionDef) and n.name == '_tail_compra_borda':
            return n
    raise AssertionError('_tail_compra_borda nao encontrada')


def _pause_gate_if(fn):
    for n in fn.body:
        if (isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                and getattr(n.value.func, 'id', '') == '_motivo_pausa_gate'):
            return fn.body[fn.body.index(n) + 1]
    raise AssertionError('pause-gate nao encontrado')


def _chamadas_decisao(fn):
    return [n for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == 'log_cycle'
            and any(k.arg == 'symbol' for k in n.keywords)]


def test_regime_na_allowlist_do_log_cycle():
    tree = _arvore()
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == 'log_cycle':
            for c in ast.walk(n):
                if isinstance(c, ast.Tuple) and len(c.elts) > 50:
                    campos = {e.value for e in c.elts
                              if isinstance(e, ast.Constant)}
                    assert 'regime' in campos
                    return
    raise AssertionError('allowlist do log_cycle nao encontrado')


def test_linhas_de_decisao_emitem_regime_resolvido_fora_do_pause_gate():
    fn = _tail(_arvore())
    gate = _pause_gate_if(fn)
    chamadas = _chamadas_decisao(fn)
    assert chamadas
    def e_linha_golden(n):
        kws = {k.arg for k in n.keywords if k.arg}
        gr = [k.value.value for k in n.keywords
              if k.arg == 'gate_reason' and isinstance(k.value, ast.Constant)]
        return 'signal' in kws or 'result' in kws or gr == ['dispatch_validated']

    fora = [n for n in chamadas
            if not (gate.lineno <= n.lineno <= gate.end_lineno)
            and not e_linha_golden(n)]
    dentro = [n for n in chamadas
              if gate.lineno <= n.lineno <= gate.end_lineno]
    # 1) TODA linha de decisao fora do pause-gate passa regime como
    #    argumento ja resolvido (**{'regime': ...} condicional), nunca
    #    nome livre nem regime=None.
    sem = []
    for n in fora:
        ok = any(k.arg is None and isinstance(k.value, ast.IfExp)
                 and isinstance(k.value.body, ast.Dict)
                 and any(isinstance(key, ast.Constant)
                         and key.value == 'regime'
                         for key in k.value.body.keys)
                 for k in n.keywords)
        if not ok:
            sem.append(n.lineno)
    assert not sem, ('linha(s) de decisao sem regime condicional: %r' % sem)
    # 2) NENHUMA linha dentro do pause-gate ganhou regime (bloco extraido
    #    via AST por teste antigo - nome livre ali e NameError).
    sujas = [n.lineno for n in dentro
             if any(k.arg == 'regime' or (k.arg is None and 'regime' in
                    ast.dump(k.value)) for k in n.keywords)]
    assert not sujas, ('pause-gate intocavel, regime vazou: %r' % sujas)


def test_regime_fora_das_linhas_do_golden():
    # As 3 linhas de decisao que a borda GOLDEN (byte-a-byte, digest pinado
    # pre-cirurgia) emite ficam SEM regime: a decisao aprovada (votes via
    # _decision_details, tem signal=), o dispatch_validated e a linha de
    # resultado da compra (result=). Qualquer regime nelas muda o digest.
    fn = _tail(_arvore())

    def tem_regime(n):
        return any(k.arg == 'regime' or (k.arg is None and 'regime' in
                   ast.dump(k.value)) for k in n.keywords)

    protegidas = []
    for n in _chamadas_decisao(fn):
        kws = {k.arg for k in n.keywords if k.arg}
        gr = [k.value.value for k in n.keywords
              if k.arg == 'gate_reason' and isinstance(k.value, ast.Constant)]
        if 'signal' in kws or 'result' in kws or gr == ['dispatch_validated']:
            protegidas.append(n)
    assert len(protegidas) == 3, ('assinatura das linhas do golden mudou: '
                                  '%r' % [n.lineno for n in protegidas])
    sujas = [n.lineno for n in protegidas if tem_regime(n)]
    assert not sujas, ('linha do golden com regime (digest quebra): '
                       '%r' % sujas)
