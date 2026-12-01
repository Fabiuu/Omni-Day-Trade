"""Log de cada ciclo de destrave (ok / nada / erro), sem segredo, com rotacao."""
import json
import pytest
from engine.jobs import news_runtime as nr
from engine.jobs import rss_recovery as rr


def _linhas(tmp_path):
    p = tmp_path / rr.LOG_CICLO_NOME
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _mk(tmp_path, latched=True):
    r = nr.NewsRuntime(tmp_path / "n.db", tmp_path / "status.json")
    sid = next(iter(r.state))
    if latched:
        r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    return r, sid


def test_ciclo_ok_e_nada(tmp_path):
    r, sid = _mk(tmp_path)
    a = rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=100)
    b = rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=101)
    ls = _linhas(tmp_path)
    assert a.get(sid) == "retry_pending" and b == {}
    assert [x["resultado"] for x in ls] == ["ok", "nada"]
    assert ls[0]["acoes"] == {sid: "retry_pending"} and ls[0]["ts"] == 100
    r.close()


def test_ciclo_erro_registra_so_o_tipo_e_repropaga(tmp_path):
    r, sid = _mk(tmp_path)
    with pytest.raises(ValueError):
        rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=-1)
    # validacao de argumento acontece antes do lock: nao e ciclo
    assert _linhas(tmp_path) == []

    def boom(*a, **k):
        raise PermissionError("C:\\segredo\\caminho")
    orig = rr._unlatch_locked
    rr._unlatch_locked = boom
    try:
        with pytest.raises(PermissionError):
            rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=5)
    finally:
        rr._unlatch_locked = orig
    ls = _linhas(tmp_path)
    assert ls[-1]["resultado"] == "erro" and ls[-1]["erro"] == "PermissionError"
    assert "segredo" not in (tmp_path / rr.LOG_CICLO_NOME).read_text()
    r.close()


def test_rotacao_e_falha_de_log_nao_afeta_destrave(tmp_path, monkeypatch):
    r, sid = _mk(tmp_path)
    log = tmp_path / rr.LOG_CICLO_NOME
    log.write_text("x" * (rr.LOG_CICLO_MAX_BYTES + 10))
    rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json", now=100)
    assert (tmp_path / (rr.LOG_CICLO_NOME + ".1")).exists()
    assert len(_linhas(tmp_path)) == 1
    r.close()
    b = tmp_path / "b"
    b.mkdir()
    r2, sid2 = _mk(b)
    monkeypatch.setattr(rr, "LOG_CICLO_NOME", "sub/x/y.jsonl")  # diretorio inexistente
    assert rr.unlatch_transient(b / "n.db", b / "status.json",
                                now=200).get(sid2) == "retry_pending"
    r2.close()
