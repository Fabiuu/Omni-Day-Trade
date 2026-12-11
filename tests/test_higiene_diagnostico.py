"""Contrato de diagnostico e codigo de saida da higiene do pytest."""
from pathlib import Path
from types import SimpleNamespace

import pytest

@pytest.fixture
def raiz(pytestconfig):
    # Pytest tambem carrega tests/conftest.py sob o nome conftest.
    alvo = pytestconfig.rootpath / 'conftest.py'
    return next(p for p in pytestconfig.pluginmanager.get_plugins()
                if getattr(p, '__file__', None) and Path(p.__file__).resolve() == alvo)


@pytest.mark.parametrize('exit_antes, exit_depois', [(0, 1), (1, 1), (2, 2), (5, 5)])
def test_higiene_lista_dois_arquivos_sem_mudar_saida_existente(
    tmp_path, capsys, monkeypatch, raiz, exit_antes, exit_depois,
):
    monkeypatch.setattr(raiz, '_HIGIENE_ANTES', {})
    session = SimpleNamespace(config=SimpleNamespace(rootpath=tmp_path), exitstatus=exit_antes)
    raiz.pytest_sessionstart(session)
    (tmp_path / 'a.log').touch()
    (tmp_path / 'b.xml').touch()
    raiz.pytest_sessionfinish(session, exit_antes)
    assert session.exitstatus == exit_depois
    out = capsys.readouterr()
    assert out.out == ''
    assert out.err.strip().splitlines() == [
        f'HIGIENE: regra=arquivo_novo_no_checkout total=2 exit_antes={exit_antes}',
        "HIGIENE: arquivo='a.log'",
        "HIGIENE: arquivo='b.xml'",
    ]


def test_higiene_arvore_intacta_nao_escreve_em_stderr(tmp_path, capsys, monkeypatch, raiz):
    monkeypatch.setattr(raiz, '_HIGIENE_ANTES', {})
    session = SimpleNamespace(config=SimpleNamespace(rootpath=tmp_path), exitstatus=0)
    raiz.pytest_sessionstart(session)
    raiz.pytest_sessionfinish(session, 0)
    assert session.exitstatus == 0
    assert capsys.readouterr().err == ''
