"""Diagnósticos offline do primeiro uso: NUNCA promovem etapa a ok."""

from engine.ops.backup import create_backup
from engine.ops.secret_store import SecretStore
from engine.ops.setup_checks import SEM_PROVA_OFFLINE, run_offline_checks
from engine.ops.setup_state import SetupState

NOW = 1794090000
PASS = "senha-de-teste-longa"


def _fake_protect(d: bytes) -> bytes:
    return b"T1" + bytes(b ^ 0x5A for b in d)


def _fake_unprotect(b: bytes) -> bytes:
    if not b.startswith(b"T1"):
        raise ValueError("falhou")
    return bytes(x ^ 0x5A for x in b[2:])


def _store(tmp_path, with_key=True):
    s = SecretStore(tmp_path / "secrets", protect=_fake_protect,
                    unprotect=_fake_unprotect)
    if with_key:
        s.store("api_x", "chave-de-teste-nao-real")
    return s


def test_diagnostico_bom_nao_promove_etapa(tmp_path):
    # regra do dev A: sinal local não é prova do objetivo -> nunca "ok"
    st = SetupState(tmp_path / "setup.json")
    out = run_offline_checks(tmp_path, st, _store(tmp_path), now=NOW)
    assert out["deriv_demo"] == "guarda_local_ok"
    assert st.status()["deriv_demo"]["status"] == "pendente"
    assert st.ready() is False


def test_backup_diagnostico(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    st = SetupState(tmp_path / "setup.json")
    out = run_offline_checks(tmp_path, st, None, now=NOW)
    assert out["backup_recovery"] == "nenhum_backup_local"
    assert st.status()["backup_recovery"]["status"] == "indisponivel"
    (tmp_path / "data.json").write_text("{}")
    create_backup([tmp_path / "data.json"], tmp_path, tmp_path / "backups",
                  now=NOW - 60)
    out = run_offline_checks(tmp_path, st, None, now=NOW + 1)
    assert out["backup_recovery"] == "backup_par_verificado"
    assert st.status()["backup_recovery"]["status"] == "pendente"  # não vira ok


def test_backup_senha_errada_e_manifesto_ausente(tmp_path, monkeypatch):
    (tmp_path / "data.json").write_text("{}")
    monkeypatch.setenv("OMNI_BACKUP_PASS", PASS)
    create_backup([tmp_path / "data.json"], tmp_path, tmp_path / "backups",
                  now=NOW - 60)
    monkeypatch.setenv("OMNI_BACKUP_PASS", "outra-senha-errada")
    st = SetupState(tmp_path / "setup.json")
    out = run_offline_checks(tmp_path, st, None, now=NOW)
    assert out["backup_recovery"] == "backup_invalido"
    assert st.status()["backup_recovery"]["status"] == "indisponivel"
    monkeypatch.delenv("OMNI_BACKUP_PASS")
    out = run_offline_checks(tmp_path, st, None, now=NOW + 1)
    assert out["backup_recovery"] == "senha_ausente"


def test_termos_exigem_conteudo_cboe(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    (tmp_path / "docs").mkdir()
    doc = tmp_path / "docs" / "termos-fontes-resumo.md"
    doc.write_text("qualquer coisa não vazia")  # não basta não-vazio
    out = run_offline_checks(tmp_path, st, None, now=NOW)
    assert out["termos_cboe"] == "resumo_termos_ausente_ou_incompleto"
    assert st.status()["termos_cboe"]["status"] == "indisponivel"
    doc.write_text("# Termos\nCBOE VIX: uso pessoal.\n")
    out = run_offline_checks(tmp_path, st, None, now=NOW + 1)
    assert out["termos_cboe"] == "resumo_termos_presente"
    assert st.status()["termos_cboe"]["status"] == "pendente"  # não vira ok


def test_etapas_sem_prova_offline_nunca_tocadas(tmp_path):
    st = SetupState(tmp_path / "setup.json")
    run_offline_checks(tmp_path, st, _store(tmp_path), now=NOW)
    status = st.status()
    for step in SEM_PROVA_OFFLINE:
        assert status[step]["status"] == "pendente"


def test_diagnostico_nao_rebaixa_etapa_ok_com_prova(tmp_path):
    # lote A: prova do objetivo ja registrada vale mais que o sinal
    # local; sem backup e sem resumo, o diagnostico falha mas o ok fica
    st = SetupState(tmp_path / "setup.json")
    st.mark("backup_recovery", "ok",
            proof="restore_verificado_em_teste", now=NOW)
    st.mark("termos_cboe", "ok", proof="termos_aceitos_usuario", now=NOW)
    out = run_offline_checks(tmp_path, st, None, now=NOW + 1)
    assert out["backup_recovery"] == "nenhum_backup_local"
    assert out["termos_cboe"] == "resumo_termos_ausente_ou_incompleto"
    status = st.status()
    assert status["backup_recovery"]["status"] == "ok"
    assert status["backup_recovery"]["proof"] == \
        "restore_verificado_em_teste"
    assert status["termos_cboe"]["status"] == "ok"
