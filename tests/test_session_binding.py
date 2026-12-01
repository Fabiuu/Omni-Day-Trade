"""Teste de AGREGADOR/GATE PURO e validacao de schema. NAO atravessa porta real de buy; nao prova sessao autenticada."""
import ast
import pathlib

import pytest

from engine.application import composer
from engine.application.session_binding import BindingConsistency, validate_binding

MAN = {"cut_epoch": 1762630759, "db_identity": "db-abc", "schema_version": "f16"}
OK = {"local_account_key": "acc-local-1", "broker_account_id": "VRTC1234", "is_virtual": True, "environment": "demo",
      "currency": "USD", "broker": "deriv", "db_identity": "db-abc", "cut_epoch": 1762630759,
      "schema_version": "f16", "broker_session_generation": 1}


def v(b=OK, **kw):
    return validate_binding(b, expected_currency=kw.pop("cur", "USD"), db_manifest=kw.pop("man", MAN), **kw)


def test_binding_consistente_nao_da_autoridade():
    r = v()
    assert r.consistent and r.authority == "none" and isinstance(r, BindingConsistency)
    assert not hasattr(r, "verified") and "verified" not in r.diagnostic()
    assert "VRTC1234" not in str(r.diagnostic()) and "acc-local-1" not in str(r.diagnostic())


def test_dict_valido_com_released_true_continua_bloqueado():
    assert v().consistent
    rep = {"schema": composer.INTENT_SCHEMA_VERSION, "pending_intents": 0}
    ok, reasons = composer.purchase_gate(rep, session_ctx=dict(OK), released=True)
    assert ok is False and "session_not_proven_by_verified_guard" in reasons


@pytest.mark.parametrize("campo,valor,motivo", [
    ("is_virtual", 1, "not_virtual_demo"), ("is_virtual", None, "not_virtual_demo"), ("is_virtual", False, "not_virtual_demo"),
    ("environment", "real", "environment_not_demo"), 
    ("currency", "EUR", "currency_mismatch"), ("currency", None, "currency_invalid"),
    ("cut_epoch", "1762630759", "epoch_or_generation_invalid"), ("cut_epoch", True, "epoch_or_generation_invalid"),
    ("broker_session_generation", 0, "epoch_or_generation_invalid"), ("cut_epoch", 1, "cut_epoch_mismatch"),
    ("db_identity", "db-outro", "db_identity_mismatch"), ("schema_version", "f15", "schema_mismatch"),
    ("broker", "outro", "broker_mismatch"), ("local_account_key", "", "local_account_key_invalid"),
])
def test_inconsistencias(campo, valor, motivo):
    b = dict(OK, **{campo: valor})
    r = v(b)
    assert not r.consistent and motivo in r.reasons


def test_campos_ausentes_extras_segredo_e_entradas_ilegiveis():
    for k in OK:
        b = dict(OK); b.pop(k)
        assert not v(b).consistent
    assert "unknown_fields" in v(dict(OK, extra=1)).reasons
    assert "secret_like_field" in v(dict(OK, token="x")).reasons
    for lixo in (None, [], "x", 5):
        assert not v(lixo).consistent
    assert not v(OK, man=None).consistent and not v(OK, man={}).consistent
    assert not v(OK, cur=None).consistent


def test_db_substituido_e_epoch_errado_no_manifesto():
    assert "db_identity_mismatch" in v(OK, man=dict(MAN, db_identity="db-substituido")).reasons
    assert "cut_epoch_mismatch" in v(OK, man=dict(MAN, cut_epoch=MAN["cut_epoch"] + 1)).reasons


def test_modulo_sem_chamada_de_buy_ast_nao_prova_transitivo():
    src = pathlib.Path("engine/application/session_binding.py").read_text()
    tree = ast.parse(src)
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(("deriv" in m or "execution" in m or "executor" in m) for m in mods)   # so import direto; nao prova BUY transitivo
    assert "client.call" not in src


def test_geracao_do_runner_string_nao_vale_como_geracao_de_sessao_e_sem_regra_de_prefixo():
    assert "runner_generation" not in OK and "session_generation" not in OK
    assert not v(dict(OK, broker_session_generation="g-1")).consistent        # string do runner nao serve
    assert v(dict(OK, broker_account_id="CR9999")).consistent                 # sem prefixo-prova: so is_virtual+environment
