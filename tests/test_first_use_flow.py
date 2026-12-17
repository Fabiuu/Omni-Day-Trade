"""Fluxo de primeiro uso: ok só com prova do objetivo; REAL sempre barrado."""
import pytest

from engine.ops.demo_guard import RealModeBlocked
from engine.ops.first_use_flow import run_first_use
from engine.ops.setup_state import SetupState

NOW = 1794090000


class FakeGoogle:
    def __init__(self, info):
        self._info = info

    def verify_account(self):
        return self._info


class FakeDeriv:
    def __init__(self, environment="demo", loginid="VRTC123456",
                 session="padrao"):
        self.environment = environment
        self.loginid = loginid
        self._session = session

    def verify_session(self):
        if self._session == "padrao":
            return {"authenticated": True, "is_virtual": True,
                    "loginid": self.loginid}
        return self._session


def _state(tmp_path):
    return SetupState(tmp_path / "setup.json")


def test_fluxo_completo_com_fakes(tmp_path):
    st = _state(tmp_path)
    out = run_first_use(
        st,
        google=FakeGoogle({"verified": True, "email": "x@example.com"}),
        deriv=FakeDeriv(),
        terms_accept=lambda: True,
        backup_verifier=lambda: True,
        now=NOW)
    assert out == {"google": "ok", "deriv_demo": "ok",
                   "termos_cboe": "ok", "backup_recovery": "ok"}
    status = st.status()
    for step in ("google", "deriv_demo", "termos_cboe", "backup_recovery"):
        assert status[step]["status"] == "ok"
        assert "proof" in status[step]


def test_google_sem_verificado_nao_conecta(tmp_path):
    st = _state(tmp_path)
    for ruim in ({"verified": False}, {"email": "x"}, None, "ok"):
        out = run_first_use(st, google=FakeGoogle(ruim), now=NOW)
        assert out["google"] == "google_sem_verificacao"
        assert st.status()["google"]["status"] == "falha"


def test_deriv_real_bloqueado_em_qualquer_caminho(tmp_path):
    # ambiente real
    st = _state(tmp_path)
    with pytest.raises(RealModeBlocked):
        run_first_use(st, deriv=FakeDeriv(environment="real"), now=NOW)
    assert st.status()["deriv_demo"]["reason"] == "real_bloqueado"
    # EMENDA t1e (decisão registrada): prefixo NAO e trava - a prova de
    # DEMO e a resposta autenticada. Conta real PELA RESPOSTA
    # (is_virtual False) segue bloqueada (falha, nunca ok):
    st = _state(tmp_path / "s2")
    run_first_use(st, deriv=FakeDeriv(
        loginid="CR123456",
        session={"authenticated": True, "is_virtual": False,
                 "loginid": "CR123456"}), now=NOW)
    assert st.status()["deriv_demo"]["status"] == "falha"
    assert st.status()["deriv_demo"]["reason"] == "deriv_sessao_invalida"
    # Prefixo CR/DOT/VRW COM prova demo na resposta e ACEITO:
    st = _state(tmp_path / "s2b")
    run_first_use(st, deriv=FakeDeriv(loginid="CR123456"), now=NOW)
    assert st.status()["deriv_demo"]["status"] == "ok"
    # sem loginid nenhum
    st = _state(tmp_path / "s3")
    with pytest.raises(RealModeBlocked):
        run_first_use(st, deriv=FakeDeriv(loginid=None), now=NOW)
    assert st.status()["deriv_demo"]["status"] == "falha"


def test_deriv_sem_verificador_nunca_ok_regressao_dev_a(tmp_path):
    # caso reproduzido pelo dev A: SimpleNamespace com atributos demo/VRTC,
    # SEM verify_session — antes virava ok só com atributos locais
    from types import SimpleNamespace
    st = _state(tmp_path)
    out = run_first_use(
        st, deriv=SimpleNamespace(environment="demo", loginid="VRTC123456"),
        now=NOW)
    assert out["deriv_demo"] == "deriv_sessao_nao_verificada"
    assert st.status()["deriv_demo"]["status"] == "falha"


def test_deriv_sessao_invalida_nao_vira_ok(tmp_path):
    st = _state(tmp_path)
    casos = [
        {"authenticated": False, "is_virtual": True, "loginid": "VRTC123456"},
        {"authenticated": True, "is_virtual": False, "loginid": "VRTC123456"},
        {"authenticated": True, "is_virtual": True, "loginid": "VRTC999999"},
        {"authenticated": True, "is_virtual": True},  # sem identidade
        "ok", None]
    for sessao in casos:
        out = run_first_use(st, deriv=FakeDeriv(session=sessao), now=NOW)
        assert out["deriv_demo"] == "deriv_sessao_invalida", sessao
        assert st.status()["deriv_demo"]["status"] == "falha"


def test_termos_exigem_aceite_explicito(tmp_path):
    st = _state(tmp_path)
    for ruim in (lambda: False, lambda: None, lambda: "sim"):
        out = run_first_use(st, terms_accept=ruim, now=NOW)
        assert out["termos_cboe"] == "termos_nao_aceitos"
        assert st.status()["termos_cboe"]["status"] == "falha"


def test_backup_restore_precisa_passar(tmp_path):
    st = _state(tmp_path)
    out = run_first_use(st, backup_verifier=lambda: False, now=NOW)
    assert out["backup_recovery"] == "restore_falhou"

    def boom():
        raise RuntimeError("falhou")
    out = run_first_use(st, backup_verifier=boom, now=NOW + 1)
    assert out["backup_recovery"] == "restore_falhou"
    assert st.status()["backup_recovery"]["status"] == "falha"


def test_etapas_sem_cliente_nao_tocadas(tmp_path):
    st = _state(tmp_path)
    st.mark("api_keys", "indisponivel", reason="chave_ausente", now=NOW)
    out = run_first_use(st, google=FakeGoogle({"verified": True}), now=NOW)
    assert list(out) == ["google"]
    assert st.status()["api_keys"]["status"] == "indisponivel"
    assert st.ready() is False  # demais etapas continuam pendentes


def test_backup_codigo_de_falha_especifico_atravessa(tmp_path):
    # lote A: verificador pode devolver o codigo especifico da falha
    st = _state(tmp_path)
    out = run_first_use(st, backup_verifier=lambda: "senha_backup_ausente",
                        now=NOW)
    assert out["backup_recovery"] == "senha_backup_ausente"
    assert st.status()["backup_recovery"]["reason"] == \
        "senha_backup_ausente"
    # texto livre ou tipo errado nunca vira motivo (fail-closed)
    for ruim in (lambda: "falhou feio!", lambda: 1, lambda: ""):
        out = run_first_use(st, backup_verifier=ruim, now=NOW + 1)
        assert out["backup_recovery"] == "restore_falhou"
