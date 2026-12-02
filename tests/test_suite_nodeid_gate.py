from scripts.suite_nodeid_gate import main, novas


def _xml(path, casos):
    linhas = []
    for nome, estado in casos:
        corpo = {"ok": "", "failure": "<failure/>", "error": "<error/>"}[estado]
        linhas.append(f'<testcase classname="tests.a" name="{nome}">{corpo}</testcase>')
    path.write_text("<testsuites><testsuite>" + "".join(linhas) + "</testsuite></testsuites>", encoding="utf-8")
    return str(path)


def test_troca_de_falha_mantem_contagem_mas_e_barrada(tmp_path):
    ant = _xml(tmp_path / "a.xml", [("t1", "failure"), ("t2", "ok")])
    atu = _xml(tmp_path / "b.xml", [("t1", "ok"), ("t2", "failure")])
    assert novas(atu, ant) == ["tests.a::t2"]
    assert main([atu, ant, "--out", str(tmp_path / "n.txt")]) == 1
    assert (tmp_path / "n.txt").read_text(encoding="utf-8") == "tests.a::t2\n"


def test_falha_ja_conhecida_ou_a_menos_passa(tmp_path):
    ant = _xml(tmp_path / "a.xml", [("t1", "failure"), ("t2", "error")])
    atu = _xml(tmp_path / "b.xml", [("t1", "failure"), ("t2", "ok")])
    assert novas(atu, ant) == []
    assert main([atu, ant]) == 0


def test_nodeid_inedito_falhando_e_nova(tmp_path):
    ant = _xml(tmp_path / "a.xml", [("t1", "ok")])
    atu = _xml(tmp_path / "b.xml", [("t1", "ok"), ("t9", "error")])
    assert novas(atu, ant) == ["tests.a::t9"]
