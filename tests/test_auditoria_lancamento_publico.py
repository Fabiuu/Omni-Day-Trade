"""Auditoria lancamento publico: usuario novo sem contas/infra alheias.

Google opcional nao bloqueia, etapa fantasma fora, prefs de primeira
abertura validadas, token REAL so coleta no cofre, updater
configuravel com canal oficial documentado, SQLite local padrao.
"""
import json
import pathlib

from engine.api import atualizacao, config_local
from engine.ops.setup_state import OPTIONAL_STEPS, REQUIRED_STEPS, STEPS, SetupState

RAIZ = pathlib.Path(__file__).resolve().parents[1]
NOW = 1_700_000_000


def test_google_opcional_e_sem_etapa_fantasma(tmp_path):
    assert "zep" not in STEPS
    assert OPTIONAL_STEPS == ("google",)
    st = SetupState(tmp_path / "setup.json")
    for step in REQUIRED_STEPS:
        st.mark(step, "ok", proof="teste_passou", now=NOW)
    assert st.ready() is True  # sem google: pronto mesmo assim
    assert st.pending() == []


def test_prefs_primeira_abertura_padrao_local():
    prefs = config_local._PREFS_PADRAO
    assert prefs["armazenamento"] == "sqlite_local"
    assert prefs["relay_online"] is False
    assert prefs["pasta_backup"] == "Local"
    assert prefs["idioma"] in ("pt", "en", "es")
    assert prefs["kaggle_url"] == ""


def test_prefs_primeira_abertura_validacao():
    v = config_local._pref_valida
    assert v("idioma", "en") and not v("idioma", "fr")
    assert v("fuso_horario", "Europe/Lisbon")
    assert not v("fuso_horario", "Marte/Olympus")
    assert v("kaggle_url", "")
    assert v("kaggle_url", "https://exemplo.invalid/notebook")
    assert not v("kaggle_url", "http://exemplo.invalid/x")
    assert not v("kaggle_url", "https://user:pass@exemplo.invalid/x")
    assert v("updater_repo", "dono/repo") and not v("updater_repo", "x")
    assert v("armazenamento", "sqlite_local")
    assert not v("armazenamento", "nuvem_alheia")


def test_token_real_so_coleta_no_cofre():
    alvo, _usuario = config_local._ALVOS_SEGREDOS["token-real"]
    assert alvo == "OmniDayTrade/DerivTokenReal"
    extras = (RAIZ / "web/app/config/config-extras.tsx").read_text(
        encoding="utf-8")
    assert 'nome="token-real"' in extras
    assert "nunca ativa REAL sozinho" in extras


def test_updater_canal_oficial_configuravel(tmp_path):
    assert atualizacao._repo_configurado(tmp_path) == \
        atualizacao.REPO_OFICIAL
    (tmp_path / "config-local.json").write_text(
        json.dumps({"updater_repo": "meu-fork/omni"}), encoding="utf-8")
    assert atualizacao._repo_configurado(tmp_path) == "meu-fork/omni"
    (tmp_path / "config-local.json").write_text(
        json.dumps({"updater_repo": "invalido"}), encoding="utf-8")
    assert atualizacao._repo_configurado(tmp_path) == \
        atualizacao.REPO_OFICIAL


def test_tela_primeira_abertura_coleta_campos():
    extras = (RAIZ / "web/app/config/config-extras.tsx").read_text(
        encoding="utf-8")
    for trecho in ("PrimeiraAberturaSection", "Idioma e fuso",
                   "Kaggle (opcional)", "Canal de atualização",
                   "Painel online (relay)", "SQLite local"):
        assert trecho in extras, trecho
    doc = (RAIZ / "docs/LANCAMENTO_PUBLICO_PRIMEIRA_ABERTURA.md").read_text(
        encoding="utf-8")
    assert "OPCIONAL" in doc and "SQLite local" in doc
