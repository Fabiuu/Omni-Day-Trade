"""Leitura do status.json com retry de PermissionError (Windows: o destino
esta em os.replace por outro processo). Simulado em qualquer SO."""
import json
from pathlib import Path
import pytest
from engine.jobs import news_runtime as nr
from engine.jobs import rss_recovery as rr
from engine.ops import durable_json as dj


def _falha_n_vezes(monkeypatch, n):
    real = Path.read_text
    estado = {"falhas": 0}

    def fake(self, *a, **k):
        if self.name == "status.json" and estado["falhas"] < n:
            estado["falhas"] += 1
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", fake)
    return estado


def test_helper_retry_ate_ler(tmp_path, monkeypatch):
    p = tmp_path / "status.json"
    p.write_text("{}")
    est = _falha_n_vezes(monkeypatch, 2)
    esperas = []
    assert dj.read_text_com_retry(p, nt=True, sleep=esperas.append) == "{}"
    assert est["falhas"] == 2 and esperas == [0.02, 0.04]


def test_helper_esgota_e_propaga_e_conta(tmp_path, monkeypatch):
    p = tmp_path / "status.json"
    p.write_text("{}")
    _falha_n_vezes(monkeypatch, 99)
    antes = dj.retry_stats()["esgotados"]
    with pytest.raises(PermissionError):
        dj.read_text_com_retry(p, nt=True, sleep=lambda s: None)
    assert dj.retry_stats()["esgotados"] == antes + 1


def test_helper_posix_nao_repete(tmp_path, monkeypatch):
    p = tmp_path / "status.json"
    p.write_text("{}")
    est = _falha_n_vezes(monkeypatch, 5)
    with pytest.raises(PermissionError):
        dj.read_text_com_retry(p, nt=False)
    assert est["falhas"] == 1


def test_helper_ausente_nao_repete(tmp_path):
    with pytest.raises(FileNotFoundError):
        dj.read_text_com_retry(tmp_path / "nao.json", nt=True, sleep=lambda s: None)


def test_destrave_nao_se_perde_com_leitura_transitoria(tmp_path, monkeypatch):
    r = nr.NewsRuntime(tmp_path / "n.db", tmp_path / "status.json")
    sid = next(iter(r.state))
    r.state[sid]["status"] = "latched_TimeoutError"
    r.report()
    orig = dj.read_text_com_retry
    monkeypatch.setattr(rr, "read_text_com_retry",
                        lambda p: orig(p, nt=True, sleep=lambda s: None))
    est = _falha_n_vezes(monkeypatch, 2)
    acts = rr.unlatch_transient(tmp_path / "n.db", tmp_path / "status.json",
                                now=100, max_unlatch=100)
    assert est["falhas"] == 2
    assert acts.get(sid) == "retry_pending"
    dados = json.loads((tmp_path / "status.json").read_text())
    assert dados["sources"][sid]["unlatch_count"] == 1
    r.close()
