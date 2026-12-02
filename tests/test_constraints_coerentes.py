"""constraints.txt (usado pelo installer/build_payload.ps1 com -c) tem de concordar com os
pins dos requirements e cobrir todo pacote pinado, senao o instalador final traz versao
diferente da testada."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _norm(n):
    return re.sub(r'[-_.]+', '-', n).lower()


def _pins(arquivo):
    out = {}
    for linha in (RAIZ / arquivo).read_text(encoding='utf-8').splitlines():
        linha = linha.split('#', 1)[0].strip()
        m = re.match(r'^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)', linha)
        if m:
            out[_norm(m.group(1))] = m.group(2)
    return out


def test_constraints_concorda_com_todo_pin_dos_requirements():
    cons = _pins('constraints.txt')
    assert len(cons) > 40
    for arq in ('requirements.txt', 'requirements-aceite1.txt'):
        for nome, versao in _pins(arq).items():
            assert cons.get(nome) == versao, (arq, nome, versao, cons.get(nome))


def test_build_payload_instala_os_dois_requirements_com_constraints():
    ps = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')
    linha = next(x for x in ps.splitlines() if "'-m','pip','install'" in x and 'requirements.txt' in x)
    assert "'--constraint',(Join-Path $RepoDir 'constraints.txt')" in linha
    assert 'requirements-aceite1.txt' in linha
