import ast
from pathlib import Path


def _arvore():
    caminho = Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'
    return ast.parse(caminho.read_text(encoding='utf-8'))


def _e_emit_session_failed(no):
    return (
        isinstance(no, ast.Return)
        and isinstance(no.value, ast.Call)
        and isinstance(no.value.func, ast.Name)
        and no.value.func.id == '_emit'
        and no.value.args
        and isinstance(no.value.args[0], ast.Constant)
        and no.value.args[0].value == 'session_failed'
    )


def _log_cycle_com_causa(no):
    if not (
        isinstance(no, ast.Expr)
        and isinstance(no.value, ast.Call)
        and isinstance(no.value.func, ast.Name)
        and no.value.func.id == 'log_cycle'
    ):
        return False
    for kw in no.value.keywords:
        if kw.arg != 'gate_reason':
            continue
        valor = kw.value
        if isinstance(valor, ast.Constant) and str(valor.value).startswith('session_failed_'):
            return True
        if (
            isinstance(valor, ast.Call)
            and isinstance(valor.func, ast.Name)
            and valor.func.id == '_causa_session_failed'
        ):
            return True
    return False


def test_todo_emit_session_failed_registra_a_causa_antes():
    total = 0
    for pai in ast.walk(_arvore()):
        for campo in ('body', 'orelse', 'finalbody'):
            corpo = getattr(pai, campo, None)
            if not isinstance(corpo, list):
                continue
            for i, no in enumerate(corpo):
                if _e_emit_session_failed(no):
                    total += 1
                    assert i > 0 and _log_cycle_com_causa(corpo[i - 1])
    assert total == 7
