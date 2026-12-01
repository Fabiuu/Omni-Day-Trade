"""Fetchers HTTP com fakes offline: nenhuma rede aqui."""
import pytest
from engine.ops.http_fetchers import FetchError, make_fetcher, default_fetchers

NOW = [1000.0]


def clock():
    return NOW[0]


def fake_transport_ok(payload=b'{"a": 1}'):
    calls = {"n": 0}
    def t(url, timeout_s, max_bytes, headers=None):
        calls["n"] += 1
        assert timeout_s > 0 and max_bytes > 0
        return payload
    t.calls = calls
    return t


def test_fetch_json_e_cooldown():
    t = fake_transport_ok()
    f = make_fetcher("https://x.example/api", transport=t, clock=clock,
                     cooldown_s=60.0)
    assert f() == {"a": 1}
    with pytest.raises(FetchError, match="cooldown"):
        f()  # segunda chamada dentro do cooldown falha, sem loop
    assert t.calls["n"] == 1  # não bateu rede de novo
    NOW[0] += 61
    assert f() == {"a": 1} and t.calls["n"] == 2


def test_http_nao_200_e_json_invalido():
    def t500(url, timeout_s, max_bytes, headers=None):
        raise FetchError("http_500")
    f = make_fetcher("https://x.example/a", transport=t500, clock=clock)
    with pytest.raises(FetchError, match="http_500"):
        f()
    f2 = make_fetcher("https://x.example/b",
                      transport=fake_transport_ok(b"nao-json"), clock=clock)
    with pytest.raises(FetchError, match="invalid_json"):
        f2()


def test_limite_de_bytes():
    def grande(url, timeout_s, max_bytes, headers=None):
        return b"x" * (max_bytes + 1)
    with pytest.raises(FetchError, match="too_large|invalid"):
        make_fetcher("https://x.example/c", transport=grande, clock=clock)()
    f = make_fetcher("https://x.example/d", kind="text",
                     transport=fake_transport_ok(b"csv,ok"), clock=clock)
    assert f() == "csv,ok"


def test_validacao_de_construcao():
    with pytest.raises(ValueError):
        make_fetcher("http://inseguro.example/a")  # só https
    with pytest.raises(ValueError):
        make_fetcher("https://x.example/a", cooldown_s=0)
    with pytest.raises(ValueError):
        make_fetcher("https://x.example/a", timeout_s=float("nan"))


def test_default_fetchers_so_vix():
    fs = default_fetchers(transport=fake_transport_ok(), clock=clock)
    assert set(fs) == {"vix"}


def test_budget_mensal_fail_closed(tmp_path):
    from engine.ops.http_fetchers import CreditBudget
    b = CreditBudget(tmp_path / "budget.json", 3, clock=lambda: 1_794_088_800)
    assert b.spend(1) == 1 and b.spend(2) == 3
    with pytest.raises(FetchError, match="budget_exceeded"):
        b.spend(1)  # estourou o free tier: bloqueia, não chama rede
    (tmp_path / "budget.json").write_text("lixo", encoding="utf-8")
    with pytest.raises(FetchError, match="corrupt"):
        b.spend(1)  # arquivo corrompido bloqueia, não zera em silêncio


def test_header_provider_lido_a_cada_chamada(tmp_path):
    keyfile = tmp_path / "key"
    keyfile.write_text("chave-teste", encoding="utf-8")
    seen = {}
    def t(url, timeout_s, max_bytes, headers):
        seen["headers"] = headers
        return b'{"ok": true}'
    def provider():
        return {"X-Test-Key": keyfile.read_text().strip()}
    f = make_fetcher("https://x.example/api", transport=t, clock=clock,
                     header_provider=provider)
    assert f() == {"ok": True}
    assert seen["headers"]["X-Test-Key"] == "chave-teste"
