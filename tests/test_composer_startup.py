import hashlib
import sqlite3
import pytest
from engine.application.composer import StartupBlocked, prepare_database, purchase_gate
from engine.execution.executor import open_intent_conn
from engine.ops.demo_guard import RealModeBlocked
from engine.storage.db import connect

SESSION = {"origin": "deriv_demo_broker", "environment": "demo", "loginid": "VRTC1"}


def _digest(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _schema(p):
    c = sqlite3.connect(p)
    try:
        return c.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    finally:
        c.close()


def test_instalacao_fresca_e_idempotente_sem_habilitar_compras(tmp_path):
    r = prepare_database(tmp_path / "a.sqlite", environment="demo")
    assert r["install_kind"] == "fresh" and r["purchases_enabled"] is False and r["pending_intents"] == 0
    assert r["network_calls"] == 0 and r["orders_sent"] == 0 and r["snapshot_at_startup"] is True
    assert prepare_database(tmp_path / "a.sqlite", environment="demo")["install_kind"] == "f16"


def test_real_memoria_uri_e_symlink_recusados(tmp_path):
    with pytest.raises(RealModeBlocked):
        prepare_database(tmp_path / "x.sqlite", environment="real")
    for bad in (":memory:", "file:x.sqlite?mode=rw", str(tmp_path / "a?b.sqlite")):
        with pytest.raises(StartupBlocked):
            prepare_database(bad, environment="demo")
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "ln").symlink_to(real)
    with pytest.raises(StartupBlocked):
        prepare_database(tmp_path / "ln" / "d.sqlite", environment="demo")


@pytest.mark.parametrize("sabotage", [
    "DROP INDEX one_active_intent_per_scope",                                                    # indice AUSENTE
    "DROP INDEX one_active_intent_per_scope; CREATE INDEX one_active_intent_per_scope ON order_intents (scope)",  # nao-unico
    "CREATE INDEX extra_idx ON order_intents (state)",                                           # objeto extra
])
def test_f16_existente_incompleto_ou_diferente_bloqueia_sem_alterar_o_arquivo(tmp_path, sabotage):
    p = tmp_path / "b.sqlite"
    prepare_database(p, environment="demo")
    c = sqlite3.connect(p)
    c.executescript(sabotage)
    c.commit()
    c.close()
    before_schema, before_hash = _schema(p), _digest(p)
    with pytest.raises(StartupBlocked) as e:
        prepare_database(p, environment="demo")
    assert str(e.value) == "intent_schema_incompatible"
    assert _schema(p) == before_schema and _digest(p) == before_hash  # nada criado, reparado ou migrado


def test_banco_existente_sem_f16_exige_migracao_explicita(tmp_path):
    p = tmp_path / "old.sqlite"
    connect(str(p)).close()  # banco anterior ao F16 (schema geral, sem order_intents)
    before = _digest(p)
    with pytest.raises(StartupBlocked) as e:
        prepare_database(p, environment="demo")
    assert str(e.value) == "f16_migration_requires_explicit_flag" and _digest(p) == before
    r = prepare_database(p, environment="demo", migrate_to_f16=True)
    assert r["install_kind"] == "no_f16"


def test_erros_de_banco_normalizados_sem_valores(tmp_path):
    p = tmp_path / "junk.sqlite"
    p.write_bytes(b"SECRET-MARKER-not-a-sqlite-file" * 50)
    with pytest.raises(StartupBlocked) as e:
        prepare_database(p, environment="demo")
    assert "SECRET-MARKER" not in str(e.value) and str(tmp_path) not in str(e.value)


def test_intent_antigo_bloqueia_e_nao_e_apagado(tmp_path):
    p = tmp_path / "c.sqlite"
    prepare_database(p, environment="demo")
    ic = open_intent_conn(str(p))
    ic.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
               " VALUES ('k1','demo:abc',1,'p',0.5,1,'unknown')")
    ic.close()
    r = prepare_database(p, environment="demo")
    assert r["pending_intents"] == 1 and r["pending_states"] == {"unknown": 1}
    ok, why = purchase_gate(r, session_ctx=SESSION, released=True)
    assert ok is False and "pending_intents_unreconciled" in why
    c = sqlite3.connect(p)
    assert c.execute("SELECT count(*) FROM order_intents").fetchone()[0] == 1
    c.close()


def test_gate_sempre_bloqueado_enquanto_ha_pendencias_de_producao(tmp_path):
    r = prepare_database(tmp_path / "d.sqlite", environment="demo")
    for ctx in (SESSION, None, {"origin": "synthetic_fixture"}, {"origin": "deriv_demo_broker", "environment": "demo", "is_virtual": 1}):
        for rel in (True, False, 1):
            ok, why = purchase_gate(r, session_ctx=ctx, released=rel)
            assert ok is False and "production_gate_not_implemented" in why
    assert "session_not_proven_by_verified_guard" in purchase_gate(r, session_ctx=SESSION, released=True)[1]
    # tipo estrito: False/True nao equivalem a 0/1
    bad = dict(r, pending_intents=False)
    assert "startup_report_invalid" in purchase_gate(bad, session_ctx=SESSION, released=True)[1]
    assert purchase_gate({}, session_ctx=SESSION, released=True)[0] is False


@pytest.mark.parametrize("state,cid,action", [
    ("intent", None, "operator_evidence_required"),
    ("unknown", None, "operator_evidence_required"),
    ("bought_unrecorded", 555, "operator_adopt_with_matching_contract_id"),
    ("bought", 556, "recover_open_orders"),
])
def test_plano_de_recuperacao_so_leitura_sem_vazar_ids(tmp_path, state, cid, action):
    from engine.application.composer import plan_recovery
    p = tmp_path / "r.sqlite"
    prepare_database(p, environment="demo")
    ic = open_intent_conn(str(p))
    extra = ", contract_id" if cid else ""
    vals = ",?" if cid else ""
    ic.execute(f"INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state{extra})"
               f" VALUES ('SECRETKEY','demo:scopeXYZ',1,'p',0.5,1,?{vals})", (state, cid) if cid else (state,))
    ic.close()
    before = _digest(p)
    plan = plan_recovery(p)
    assert _digest(p) == before                      # somente leitura
    assert plan["pending_blocks_purchases"] is True and plan["auto_resolution"] is False and plan["network_calls"] == 0
    assert plan["items"][0]["state"] == state and plan["items"][0]["required_action"].startswith(action)
    blob = repr(plan)
    assert "SECRETKEY" not in blob and "scopeXYZ" not in blob and "555" not in blob and "556" not in blob


def test_tabela_ausente_ou_schema_invalido_bloqueia_nao_sinaliza_vazio(tmp_path):
    from engine.application.composer import plan_recovery
    p = tmp_path / "gone.sqlite"
    prepare_database(p, environment="demo")
    c = sqlite3.connect(p)
    c.execute("DROP TABLE order_intents")
    c.commit()
    c.close()
    plan = plan_recovery(p)
    assert plan["pending"] is None and plan["pending_blocks_purchases"] is True and plan["error"] == "intent_schema_incompatible"
    missing = plan_recovery(tmp_path / "nao_existe.sqlite")
    assert missing["pending_blocks_purchases"] is True and missing["pending"] is None


def test_corrida_tabela_removida_depois_da_validacao_nao_vira_vazio(tmp_path, monkeypatch):
    import engine.application.composer as comp
    p = tmp_path / "race.sqlite"
    prepare_database(p, environment="demo")
    ic = open_intent_conn(str(p))
    ic.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
               " VALUES ('k','demo:s',1,'p',0.5,1,'unknown')")
    ic.close()
    real = comp.require_intent_schema
    def validate_then_sabotage(conn):
        real(conn)
        other = sqlite3.connect(p, timeout=0.2)   # outro escritor tenta remover a tabela DEPOIS da validacao
        try:
            other.execute("DROP TABLE order_intents")
            other.commit()
        except sqlite3.Error:
            pass                                   # lock de leitura pode impedir; ambos os desfechos valem
        finally:
            other.close()
    monkeypatch.setattr(comp, "require_intent_schema", validate_then_sabotage)
    plan = comp.plan_recovery(p)
    assert plan["pending_blocks_purchases"] is True       # snapshot consistente (1 pendente) ou erro: nunca vazio
    assert not (plan["pending"] == 0)


def test_plano_vazio_quando_nada_pendente(tmp_path):
    from engine.application.composer import plan_recovery
    p = tmp_path / "e.sqlite"
    prepare_database(p, environment="demo")
    assert plan_recovery(p) == {"pending": 0, "items": [], "pending_blocks_purchases": False, "auto_resolution": False, "network_calls": 0}  # snapshot informativo, nao libera BUY


def test_wal_deterministico_drop_comitado_apos_validacao_mantem_snapshot(tmp_path, monkeypatch):
    import engine.application.composer as comp
    p = tmp_path / "wal.sqlite"
    prepare_database(p, environment="demo")
    chk = sqlite3.connect(p)
    assert chk.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"  # premissa do cenario
    chk.close()
    ic = open_intent_conn(str(p))
    ic.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
               " VALUES ('k','demo:s',1,'p',0.5,1,'unknown')")
    ic.close()
    real = comp.require_intent_schema
    done = {}
    def validate_then_commit_drop(conn):
        real(conn)
        other = sqlite3.connect(p, timeout=2)
        other.execute("DROP TABLE order_intents")
        other.commit()                       # DROP COMITADO por outro escritor depois da validacao
        other.close()
        done["dropped"] = True
    monkeypatch.setattr(comp, "require_intent_schema", validate_then_commit_drop)
    plan = comp.plan_recovery(p)
    assert done.get("dropped") is True
    assert plan["pending"] == 1 and plan["pending_blocks_purchases"] is True and "error" not in plan
    monkeypatch.setattr(comp, "require_intent_schema", real)
    # depois do DROP, uma nova leitura bloqueia (nao sinaliza vazio)
    again = comp.plan_recovery(p)
    assert again["pending"] is None and again["pending_blocks_purchases"] is True
