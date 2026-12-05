"""Guarda: stake entra somente pelo construtor congelado na sessao; qualquer
escrita no privado _forex_stake_usd burla essa checagem."""
import ast
from pathlib import Path


def achar_escritas(fonte: str) -> list[str]:
    """Detecta formas proibidas de escrever _forex_stake_usd em codigo-fonte."""
    arvore = ast.parse(fonte)
    formas = []

    def alvos_proibidos(alvo):
        if isinstance(alvo, ast.Starred):
            return alvos_proibidos(alvo.value)
        if isinstance(alvo, (ast.Tuple, ast.List)):
            return any(alvos_proibidos(item) for item in alvo.elts)
        return isinstance(alvo, ast.Attribute) and alvo.attr == "_forex_stake_usd"

    for no in ast.walk(arvore):
        if isinstance(no, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            if any(alvos_proibidos(alvo) for alvo in alvos):
                formas.append(f"linha {no.lineno}: atribuicao direta")

        for alvo in no.targets if isinstance(no, ast.Assign) else (
            [no.target] if isinstance(no, (ast.AnnAssign, ast.AugAssign)) else []
        ):
            if (
                isinstance(alvo, ast.Subscript)
                and isinstance(alvo.value, ast.Attribute)
                and alvo.value.attr == "__dict__"
                and isinstance(alvo.slice, ast.Constant)
                and alvo.slice.value == "_forex_stake_usd"
            ):
                formas.append(f"linha {no.lineno}: subscript de __dict__")

        if (
            isinstance(no, ast.Call)
            and len(no.args) > 1
            and isinstance(no.args[1], ast.Constant)
            and no.args[1].value == "_forex_stake_usd"
        ):
            formas.append(f"linha {no.lineno}: chamada com atributo como segundo argumento")

        if (
            isinstance(no, ast.Call)
            and isinstance(no.func, ast.Attribute)
            and no.func.attr == "update"
            and isinstance(no.func.value, ast.Attribute)
            and no.func.value.attr == "__dict__"
            and any(kw.arg == "_forex_stake_usd" for kw in no.keywords)
        ):
            formas.append(f"linha {no.lineno}: __dict__.update com keyword")

    return formas


def test_nenhuma_escrita_em_forex_stake_privado():
    raiz = Path(__file__).resolve().parent
    ruins = []
    for arquivo in raiz.rglob("*.py"):
        for forma in achar_escritas(arquivo.read_text(encoding="utf-8")):
            ruins.append(f"{arquivo.relative_to(raiz.parent)}:{forma}")
    assert not ruins, "Escrita em _forex_stake_usd em: " + ", ".join(ruins)


def test_detecta_atribuicao_direta_e_em_tupla():
    exemplos = [
        "o._forex_stake_usd = x",
        "(a, o._forex_stake_usd) = (1, 2)",
        "[a, o._forex_stake_usd] = [1, 2]",
        "(*a, o._forex_stake_usd) = (1, 2)",
    ]
    for exemplo in exemplos:
        formas = achar_escritas(exemplo)
        assert len(formas) >= 1
        assert "atribuicao direta" in formas[0]


def test_detecta_subscript_de_dict():
    formas = achar_escritas('o.__dict__["_forex_stake_usd"] = x')
    assert len(formas) >= 1
    assert "subscript de __dict__" in formas[0]


def test_detecta_setattr_segundo_argumento():
    exemplos = [
        'setattr(o, "_forex_stake_usd", x)',
        'object.__setattr__(o, "_forex_stake_usd", x)',
        'monkeypatch.setattr(o, "_forex_stake_usd", x)',
    ]
    for exemplo in exemplos:
        formas = achar_escritas(exemplo)
        assert len(formas) >= 1
        assert "segundo argumento" in formas[0]


def test_detecta_dict_update_keyword():
    formas = achar_escritas("o.__dict__.update(_forex_stake_usd=x)")
    assert len(formas) >= 1
    assert "__dict__.update" in formas[0]


def test_formas_permitidas_nao_disparam():
    exemplos = [
        "Orchestrator(conn=None, agents=[], forex_stake_usd=Decimal('1'))",
        "x = o._forex_stake_usd",
        "o.forex_stake_usd = Decimal('5')",
        'f("_forex_stake_usd")',
    ]
    for exemplo in exemplos:
        assert achar_escritas(exemplo) == []
