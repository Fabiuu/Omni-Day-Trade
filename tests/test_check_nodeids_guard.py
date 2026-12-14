"""Teste do guard de nodeids (scripts/check_nodeids_guard.py) com junits sinteticos."""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_nodeids_guard", RAIZ / "scripts" / "check_nodeids_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

BASE = ["tests/test_a.py::test_um", "tests/test_a.py::TestX::test_dois",
        "tests/test_b.py::test_tres"]


def _junit(tmp_path, casos, skips=(), conteudo=None):
    p = tmp_path / "j.xml"
    if conteudo is not None:
        p.write_text(conteudo, encoding="utf-8")
        return p
    linhas = []
    for cls, nome in casos:
        extra = ""
        if (cls, nome) in dict.fromkeys(skips):
            extra = '<skipped message="motivo" />'
        linhas.append(f'<testcase classname="{cls}" name="{nome}">{extra}</testcase>')
    p.write_text("<testsuites><testsuite>" + "".join(linhas)
                 + "</testsuite></testsuites>", encoding="utf-8")
    return p


CASOS = [("tests.test_a", "test_um"), ("tests.test_a.TestX", "test_dois"),
         ("tests.test_b", "test_tres")]


def _setup(tmp_path, skips_base=""):
    (tmp_path / "base.txt").write_text("\n".join(BASE) + "\n", encoding="utf-8")
    (tmp_path / "skips.txt").write_text(skips_base, encoding="utf-8")
    return ["--baseline", str(tmp_path / "base.txt"),
            "--skips", str(tmp_path / "skips.txt")]


def _rodar(tmp_path, junit, capsys):
    rc = guard.main(["--junit", str(junit), *_setup(tmp_path)])
    return rc, capsys.readouterr()


def test_nodeid_conversao():
    assert guard.nodeid("tests.test_a", "t") == "tests/test_a.py::t"
    assert guard.nodeid("tests.test_a.TestX", "t") == "tests/test_a.py::TestX::t"


def test_identico_ao_baseline_rc0(tmp_path, capsys):
    rc, cap = _rodar(tmp_path, _junit(tmp_path, CASOS), capsys)
    assert rc == 0 and "LOST=0" in cap.out


def test_faltando_um_nodeid_rc1_e_lista(tmp_path, capsys):
    rc, cap = _rodar(tmp_path, _junit(tmp_path, CASOS[:2]), capsys)
    assert rc == 1
    assert "PERDIDO: tests/test_b.py::test_tres" in cap.out


def test_skip_novo_rc1(tmp_path, capsys):
    j = _junit(tmp_path, CASOS, skips=[("tests.test_b", "test_tres")])
    rc, cap = _rodar(tmp_path, j, capsys)
    assert rc == 1 and "SKIP NOVO: tests/test_b.py::test_tres" in cap.out


def test_skip_do_baseline_com_motivo_rc0(tmp_path, capsys):
    args = _setup(tmp_path, "tests/test_b.py::test_tres\tso no gate Windows\n")
    j = _junit(tmp_path, CASOS, skips=[("tests.test_b", "test_tres")])
    assert guard.main(["--junit", str(j), *args]) == 0


def test_nodeid_extra_sem_perda_rc0_com_aviso(tmp_path, capsys):
    j = _junit(tmp_path, CASOS + [("tests.test_c", "test_novo")])
    rc, cap = _rodar(tmp_path, j, capsys)
    assert rc == 0 and "AVISO" in cap.out and "NEW=1" in cap.out


def test_xml_malformado_rc2(tmp_path, capsys):
    j = _junit(tmp_path, [], conteudo="<testsuites><testcase")
    rc, cap = _rodar(tmp_path, j, capsys)
    assert rc == 2 and "rc 2" in cap.err


def test_junit_vazio_e_ausente_rc2(tmp_path, capsys):
    j = _junit(tmp_path, [], conteudo="<testsuites/>")
    assert _rodar(tmp_path, j, capsys)[0] == 2
    assert _rodar(tmp_path, tmp_path / "nao_existe.xml", capsys)[0] == 2


def test_gerar_baseline(tmp_path, capsys):
    saida = tmp_path / "novo.txt"
    rc = guard.main(["--junit", str(_junit(tmp_path, CASOS)),
                     "--baseline", str(saida), "--gerar"])
    assert rc == 0
    assert saida.read_text(encoding="utf-8").splitlines() == sorted(BASE)
