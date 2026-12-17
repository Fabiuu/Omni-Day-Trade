"""Backend offline do primeiro uso: SecretStore DPAPI (fail-closed fora do
Windows) + SetupState com status honesto. Sem segredos reais: os testes
usam uma proteção falsa injetada (XOR com byte fixo) só para exercitar o
fluxo — produção recusa qualquer backend que não seja DPAPI."""
import sys

import pytest

from engine.ops.secret_store import (SecretStore, SecretStoreUnavailable)
from engine.ops.setup_state import STEPS, SetupState

NOW = 1794090000


def _fake_protect(data: bytes) -> bytes:
    # teste, não criptografia: prefixo marca o blob como "nosso"
    return b"T1" + bytes(b ^ 0x5A for b in data)


def _fake_unprotect(blob: bytes) -> bytes:
    if not blob.startswith(b"T1"):
        raise ValueError("decifragem_dpapi_falhou")
    return bytes(b ^ 0x5A for b in blob[2:])


def _store(tmp_path):
    return SecretStore(tmp_path / "secrets", protect=_fake_protect,
                       unprotect=_fake_unprotect)


# ---- SecretStore ----

def test_sem_dpapi_fail_closed_nada_em_claro(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SecretStoreUnavailable):
        SecretStore(tmp_path / "secrets")
    # nada foi criado: nenhum segredo pode ir para arquivo em claro
    assert not (tmp_path / "secrets").exists()


def test_store_load_delete_roundtrip(tmp_path):
    s = _store(tmp_path)
    s.store("api_x", "valor-de-teste-nao-real")
    assert s.load("api_x") == "valor-de-teste-nao-real"
    # em disco NUNCA em claro
    raw = (tmp_path / "secrets" / "api_x.dpapi").read_bytes()
    assert b"valor-de-teste-nao-real" not in raw
    assert s.names() == ["api_x"]  # só nomes, nunca valores
    assert s.delete("api_x") is True
    assert s.load("api_x") is None


def test_blob_adulterado_nao_retorna_lixo(tmp_path):
    s = _store(tmp_path)
    s.store("k", "segredo-teste")
    (tmp_path / "secrets" / "k.dpapi").write_bytes(b"lixo")
    with pytest.raises((ValueError, UnicodeDecodeError)):
        s.load("k")


def test_nome_invalido_e_limites(tmp_path):
    s = _store(tmp_path)
    for bad in ("", "COM MAIUSCULA", "../fuga", "a" * 49, "com espaço"):
        with pytest.raises(ValueError):
            s.store(bad, "x")
    with pytest.raises(ValueError):
        s.store("vazio", "")
    with pytest.raises(ValueError):
        s.store("grande", "x" * 4097)


def test_recovery_key_nunca_exibida_nem_em_claro(tmp_path):
    s = _store(tmp_path)
    label = s.store_recovery_key("backup_recovery")
    assert label == "recovery:backup_recovery"  # etiqueta pública, não a chave
    raw = (tmp_path / "secrets" / "backup_recovery.dpapi").read_bytes()
    valor = s.load("backup_recovery")  # existe, decifra pelo mesmo usuário
    assert valor and valor.encode() not in raw  # em disco só cifrado
    with pytest.raises(ValueError):
        s.store_recovery_key("backup_recovery")  # nunca sobrescreve


# ---- SetupState ----

def test_ok_exige_prova_codigo(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    with pytest.raises(ValueError):
        st.mark("google", "ok", now=NOW)  # sem prova
    with pytest.raises(ValueError):
        st.mark("google", "ok", proof="Conectado!!", now=NOW)  # texto livre
    st.mark("google", "ok", proof="oauth_callback_verified", now=NOW)
    assert st.status()["google"]["status"] == "ok"
    assert st.status()["google"]["proof"] == "oauth_callback_verified"


def test_indisponivel_e_falha_exigem_reason(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    for status in ("indisponivel", "falha"):
        with pytest.raises(ValueError):
            st.mark("api_keys", status, now=NOW)
    st.mark("api_keys", "indisponivel", reason="servico_fora_do_ar", now=NOW)
    assert st.status()["api_keys"]["reason"] == "servico_fora_do_ar"


def test_ready_so_com_tudo_provado(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    assert st.ready() is False
    for step in STEPS:
        st.mark(step, "ok", proof="teste_passou", now=NOW)
    assert st.ready() is True
    assert st.pending() == []


def test_arquivo_adulterado_zera_estado_sem_crash(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    st.mark("api_keys", "ok", proof="creditos_conferidos", now=NOW)
    p = tmp_path / "setup.json"
    p.write_text(p.read_text().replace("ok", "OK"))  # adultera status+digest
    assert st.status()["api_keys"]["status"] == "pendente"  # zera, não crasha
    p.write_bytes(b"{not json")
    assert st.status()["api_keys"]["status"] == "pendente"
    with pytest.raises(ValueError):
        st.mark("etapa_inventada", "ok", proof="x", now=NOW)
    with pytest.raises(ValueError):
        st.mark("api_keys", "conectado", now=NOW)  # status fora do enum


def test_estado_nao_guarda_segredo(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    st.mark("deriv_demo", "ok", proof="loginid_vrtc_verificado", now=NOW)
    raw = (tmp_path / "setup.json").read_text()
    assert "VRTC" not in raw and "token" not in raw.lower()
