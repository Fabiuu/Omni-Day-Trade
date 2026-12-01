"""Latch DURAVEL (offline). O "kill" e um AUTOKILL do subprocesso apos marker fake: prova restart SQLite local, NAO controlador externo+broker.
Latch: partida estrita, consulta dentro do BEGIN IMMEDIATE, rearme tipado, kill por subprocesso.
Prototipo preparatorio; NAO autentica a fonte do ReadResult; nao libera compra."""
import asyncio
import dataclasses
import os
import sqlite3
import subprocess
import sys
import textwrap

import pytest

from engine.application.composer import plan_recovery
from engine.execution.buy_latch import (LATCH_DDL, LatchUnreadable, RearmEvidence, RearmRefused, install_latch,
                                        read_latch, set_latch)
from engine.execution.buy_port import AmbiguousBuy, PortBlocked, SessionOwner, offline_port
from engine.execution.executor import install_intent_schema
from engine.execution.readonly_adapter import ReadOnlyAdapter
from test_buy_port_offline import AUTH, MAN, REQ, Stop, T, binding, mk, provider_for, run, states
from test_readonly_adapter import RT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def mkdb(tmp_path, name="l.db"):
    db = str(tmp_path / name)
    c = sqlite3.connect(db)
    install_intent_schema(c)
    c.commit()
    return db, c


def build(db, ident="db-abc"):
    s = SessionOwner()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    return offline_port(require_fenced=False, session=s, transport=T(), stop=Stop(), intent_db_path=db,
                        db_manifest_provider=lambda: {"db_identity": ident, "cut_epoch": 1762630759, "schema_version": "f16"}), s


def test_partida_bloqueada_sem_tabela_ddl_alterado_linha_ausente_identidade_ou_schema(tmp_path):
    db, c = mkdb(tmp_path)
    with pytest.raises(PortBlocked) as e:
        build(db)
    assert e.value.reason == "latch_unreadable"
    assert c.execute("SELECT count(*) FROM sqlite_master WHERE name='buy_port_latch'").fetchone()[0] == 0   # NUNCA criou limpo
    install_latch(c, "db-abc"); c.commit()
    build(db)[0].close()                                                   # valido: parte
    install_latch(c, "db-abc")                                             # idempotente se valido
    with pytest.raises(PortBlocked):
        build(db, ident="db-outro")                                        # DB substituido
    c.execute("UPDATE buy_port_latch SET schema='BL0'"); c.commit()
    with pytest.raises(PortBlocked):
        build(db)
    c.execute("UPDATE buy_port_latch SET schema='BL1'"); c.commit()
    c.execute("DELETE FROM buy_port_latch"); c.commit()
    with pytest.raises(PortBlocked):
        build(db)
    c.execute("DROP TABLE buy_port_latch")
    c.execute(LATCH_DDL.replace("CHECK (id = 1)", ""))                     # DDL alterado
    c.execute("INSERT INTO buy_port_latch (id, schema, db_identity, state) VALUES (1,'BL1','db-abc','clear')"); c.commit()
    with pytest.raises(PortBlocked):
        build(db)
    with pytest.raises(LatchUnreadable):
        install_latch(c, "db-abc")                                         # migracao nao "conserta" estado alterado
    with pytest.raises(LatchUnreadable):
        install_latch(c, "")


def test_latch_ligado_por_outra_conexao_durante_o_await_e_visto_dentro_da_reserva(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    def other_conn_latches():
        d = sqlite3.connect(str(tmp_path / "p.db"))
        set_latch(d, "externo", None); d.commit()
    t.on_proposal = other_conn_latches
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "latched" and t.buys == 0 and states(c) == []


def _ro_result(s, cid, status="won", sold=1, tweak=None):
    rt = RT()
    rt.resp = {"proposal_open_contract": {"contract_id": cid, "status": status, "profit": 0.9, "is_sold": sold}}
    return run(ReadOnlyAdapter(session=s, transport=rt).read_contract(cid))


def _unknown_intent_with_latch(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    def boom():
        raise asyncio.TimeoutError()
    t.on_buy = boom
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    key = f"{s.snapshot().scope}:decision:7"
    c.execute("UPDATE order_intents SET contract_id=555 WHERE idempotency_key=?", (key,))
    c.execute("UPDATE buy_port_latch SET state='latched', reason='teste', intent_key=?, set_ms=?", (key, 1_000)); c.commit()
    return port, s, t, c, key


def test_rearme_tipado_liquida_a_propria_intent_limpa_o_latch_e_libera_a_proxima(tmp_path):
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=8)))
    assert e.value.reason == "port_latched" or e.value.reason == "latched"
    port.rearm_durable(RearmEvidence(key, 555, _ro_result(s, 555)))
    assert states(c) == ["settled"] and c.execute("SELECT state, rearm_digest FROM buy_port_latch").fetchone()[0] == "clear"
    t.on_buy = None
    assert run(port.buy(dict(REQ, decision_id=8)))["contract_id"] == 555         # so agora outra compra e possivel


@pytest.mark.parametrize("caso", ["tipo", "status_aberto", "contrato_diferente", "outra_pendencia", "escopo", "no_buy",
                                  "outra_sessao", "intent_inexistente", "contract_id_nulo", "latch_intent_outra",
                                  "moeda", "leitura_antes_do_incidente", "leitura_futura"])
def test_rearme_recusado_mantem_o_latch(tmp_path, caso):
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    ev = RearmEvidence(key, 555, _ro_result(s, 555))
    if caso == "tipo":
        ev = {"intent_key": key}
    elif caso == "status_aberto":
        ev = RearmEvidence(key, 555, _ro_result(s, 555, status="open", sold=0))
    elif caso == "contrato_diferente":
        ev = RearmEvidence(key, 556, _ro_result(s, 556))
    elif caso == "outra_pendencia":
        c.execute("INSERT INTO order_intents VALUES('o','other',2,'p',1.0,1,'unknown',NULL,NULL,NULL,NULL,NULL,NULL)"); c.commit()
    elif caso == "escopo":
        c.execute("UPDATE order_intents SET scope='outro'"); c.commit()
    elif caso == "no_buy":
        ev = RearmEvidence(key, 555, _ro_result(s, 555), outcome="no_buy_proven")
    elif caso == "outra_sessao":
        old = _ro_result(s, 555)
        s.invalidate(); s.open(AUTH, binding=binding(gen=3), expected_currency="USD", db_manifest=MAN)
        ev = RearmEvidence(key, 555, old)                                     # evidencia de sessao anterior
    elif caso == "contract_id_nulo":                                        # NAO preencher pelo contrato do chamador
        c.execute("UPDATE order_intents SET contract_id=NULL"); c.commit()
    elif caso == "latch_intent_outra":
        c.execute("UPDATE buy_port_latch SET intent_key='UNRELATED'"); c.commit()
    elif caso == "moeda":
        ev = RearmEvidence(key, 555, dataclasses.replace(ev.read_result, currency="EUR"))
    elif caso == "leitura_antes_do_incidente":
        c.execute("UPDATE buy_port_latch SET set_ms=?", (2**60,)); c.commit()
    elif caso == "leitura_futura":
        ev = RearmEvidence(key, 555, dataclasses.replace(ev.read_result, read_at_ms=2**60))
    elif caso == "intent_inexistente":
        c.execute("DELETE FROM order_intents"); c.commit()
    with pytest.raises(RearmRefused):
        port.rearm_durable(ev)
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"


KILL_SCRIPT = textwrap.dedent('''
    import os, signal, sys, asyncio
    ROOT, DB, MARK = sys.argv[1:4]
    sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
    from engine.execution.buy_port import SessionOwner, offline_port
    from test_buy_port_offline import AUTH, MAN, REQ, Stop, T, binding

    class Killer(T):
        async def write_buy(self, fence, pid, price):
            open(MARK, "w").write("fake_accept")            # sinal ao controlador: ACEITACAO FAKE (nao do broker)
            os.kill(os.getpid(), signal.SIGKILL)

    s = SessionOwner()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    p = offline_port(require_fenced=False, session=s, transport=Killer(), stop=Stop(), intent_db_path=DB,
                     db_manifest_provider=lambda: {"db_identity": "db-abc", "cut_epoch": 1762630759, "schema_version": "f16"})
    asyncio.run(p.buy(REQ))
''')


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_autokill_apos_marker_fake_restart_sqlite_local_bloqueia_sem_retry(tmp_path):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc"); c.commit()
    script = tmp_path / "kill.py"
    script.write_text(KILL_SCRIPT)
    mark = tmp_path / "mark"
    r = subprocess.run([sys.executable, str(script), ROOT, db, str(mark)], cwd=ROOT, capture_output=True, timeout=60)
    assert r.returncode == -9 and mark.read_text() == "fake_accept"            # morto por SIGKILL depois do sinal
    rows = c.execute("SELECT state, contract_id FROM order_intents").fetchall()
    assert rows == [("intent", None)]                                          # intent ja COMMITTED antes do envio
    port, s = build(db)                                                        # restart: nova conexao/segunda porta
    t2 = port._t
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=9)))
    assert e.value.reason == "send_in_progress" and t2.buys == 0               # 'sending' orfao bloqueia ANTES de pending; sem retry
    plan = plan_recovery(db)
    assert plan["pending"] == 1 and plan["items"][0]["state"] == "intent" and plan["pending_blocks_purchases"] is True
    assert c.execute("SELECT state FROM buy_port_inflight").fetchone()[0] == "sending"   # morto NO envio: escritor desconhecido
    with pytest.raises(RearmRefused) as e:                                     # rearm nao resolve intent com envio em curso
        port.rearm_durable(RearmEvidence(f"{s.snapshot().scope}:decision:7", 555, _ro_result(s, 555)))
    assert e.value.reason == "send_in_progress_or_writer_unknown" and c.execute("SELECT state FROM order_intents").fetchone()[0] == "intent"


def test_repro_dev_a_contrato_999_outro_com_intent_sem_contract_id_e_latch_de_outra_intent_nao_rearma(tmp_path):
    port, s, t, c, key = _unknown_intent_with_latch(tmp_path)
    c.execute("UPDATE order_intents SET contract_id=NULL"); c.execute("UPDATE buy_port_latch SET intent_key='UNRELATED'"); c.commit()
    rr = dataclasses.replace(_ro_result(s, 999), currency="EUR", read_at_ms=1)
    with pytest.raises(RearmRefused):
        port.rearm_durable(RearmEvidence(key, 999, rr))
    assert c.execute("SELECT state, contract_id FROM order_intents").fetchone() == ("unknown", None)
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"


@pytest.mark.parametrize("sql", ["UPDATE buy_port_latch SET set_ms=NULL", "UPDATE buy_port_latch SET set_ms='x'",
                                 "UPDATE buy_port_latch SET state='latched', reason=NULL",
                                 "UPDATE buy_port_latch SET intent_key=''", "UPDATE buy_port_latch SET rearm_ms=-1"])
def test_metadata_do_latch_invalida_bloqueia_a_partida(tmp_path, sql):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc"); c.commit()
    c.execute(sql); c.commit()
    with pytest.raises(PortBlocked):
        build(db)


def test_ambiguidade_normal_nao_liga_latch_duravel_so_a_falha_do_mark(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    def boom():
        raise asyncio.TimeoutError()
    t.on_buy = boom
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert states(c) == ["unknown"]
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "clear"     # so a intent bloqueia
    with pytest.raises(PortBlocked) as e:
        run(port.buy(dict(REQ, decision_id=9)))
    assert e.value.reason == "pending_intents"
    with pytest.raises(RearmRefused) as e:                                            # sem recovery para unknown normal
        port.rearm_durable(RearmEvidence(f"{s.snapshot().scope}:decision:7", 555, _ro_result(s, 555)))
    assert e.value.reason == "latch_not_set"


# ---- delta 51: estado duravel "envio em curso" (buy_port_inflight) + janela ledger->write ----
from engine.execution.buy_latch import INFLIGHT_DDL, InflightWriter, read_inflight          # noqa: E402
from test_buy_port_fencing_contract import FencedBackend                                    # noqa: E402
from test_buy_port_fencing_contract import mk as fmk                                        # noqa: E402


def raw(c):
    """Conexao 'com acesso ao DB' que registra a PROPRIA funcao permissiva: fora do modelo de ameaca (caracterizacao)."""
    c.create_function("buy_port_writer_ok", 3, lambda *a: 1)
    return c


def _inflight(c):
    return c.execute("SELECT state FROM buy_port_inflight").fetchall()


def test_inflight_reserved_sending_ended_no_fluxo_normal_e_nao_inicia_duas_vezes(tmp_path):
    port, s, b, st, c = fmk(tmp_path)
    seen = []
    async def internal():
        seen.append(_inflight(sqlite3.connect(str(tmp_path / "f.db"))))                    # visto por OUTRA conexao
    b.internal = internal
    run(port.buy(REQ))
    assert seen == [[("sending",)]] and _inflight(c) == [("ended",)]
    key = c.execute("SELECT idempotency_key FROM order_intents").fetchone()[0]
    assert port._iw.begin(key, s.snapshot().session_uid) is False                          # ja nao esta 'reserved'


def test_outro_processo_nao_rearma_nem_compra_nem_muda_o_ledger_durante_o_envio(tmp_path):
    port, s, b, st, c = fmk(tmp_path)
    key = f"{s.snapshot().scope}:decision:7"
    out = {}
    s2, t2 = SessionOwner(), FencedBackend(None, Stop())
    s2.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    p2 = offline_port(require_fenced=False, session=s2, transport=t2, stop=Stop(), intent_db_path=str(tmp_path / "f.db"),
                      db_manifest_provider=provider_for(str(tmp_path / "f.db")))
    ev2 = RearmEvidence(key, 777, _ro_result(s2, 777))
    async def internal():                                                                   # escritor ativo, await interno
        d = sqlite3.connect(str(tmp_path / "f.db"), isolation_level=None)
        try:
            d.execute("BEGIN IMMEDIATE"); d.execute("UPDATE buy_port_latch SET state='latched', reason='rival', intent_key=?, set_ms=1000", (key,)); d.execute("COMMIT")
            try:
                p2.rearm_durable(ev2)
            except RearmRefused as e:
                out["rearm"] = e.reason
            d.execute("UPDATE buy_port_latch SET state='clear'")
            try:
                await p2.buy(dict(REQ, decision_id=9))
            except PortBlocked as e:
                out["buy2"] = e.reason
        finally:
            p2.close()
        try:
            d.execute("UPDATE order_intents SET state='settled'")                           # rival "liquida" durante o envio
        except sqlite3.IntegrityError as exc:
            out["settle"] = str(exc)
        d.close()
    b.internal = internal
    assert run(port.buy(REQ))["contract_id"] == 777
    assert out == {"rearm": "send_in_progress_or_writer_unknown", "buy2": "send_in_progress",
                   "settle": "buy_port_inflight_sending"}
    # gatilho do protocolo fecha a mutacao do ledger por conexao comum; DROP TRIGGER (acesso ao DB) fica como janela
    # residual caracterizada em test_buy_port_offline.
    assert b.writes == 1 and states(c) == ["bought"] and _inflight(c) == [("ended",)]


def test_intent_removida_antes_do_begin_send_nao_envia(tmp_path):
    port, s, b, st, c = fmk(tmp_path)
    orig = port._begin_send
    def sab(res):
        d = sqlite3.connect(str(tmp_path / "f.db")); d.execute("UPDATE order_intents SET state='settled'"); d.commit()
        return orig(res)
    port._begin_send = sab
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "reservation_not_live" and b.writes == 0 and _inflight(c) == [("reserved",)]


def test_latch_ligado_por_outro_antes_do_begin_send_impede_o_envio(tmp_path):
    port, s, b, st, c = fmk(tmp_path)
    orig = port._begin_send
    def sab(res):
        d = sqlite3.connect(str(tmp_path / "f.db")); set_latch(d, "rival", res.key); d.commit()
        return orig(res)
    port._begin_send = sab
    with pytest.raises(PortBlocked):
        run(port.buy(REQ))
    assert b.writes == 0


def test_inflight_adulterado_ou_ausente_bloqueia_partida_e_migracao_explicita(tmp_path):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc"); c.commit()
    assert read_inflight(c) == 0
    c.execute("DROP TABLE buy_port_inflight"); c.commit()
    with pytest.raises(PortBlocked):
        build(db)                                                                           # ausente: NAO cria na partida
    install_latch(c, "db-abc"); c.commit()                                                  # migracao EXPLICITA
    build(db)[0].close()
    raw(c).execute("INSERT INTO buy_port_inflight VALUES ('k','BS0','reserved','u',1)"); c.commit()
    with pytest.raises(PortBlocked):
        build(db)
    c.execute("DROP TABLE buy_port_inflight"); c.execute(INFLIGHT_DDL.replace("'reserved', ", "")); c.commit()
    with pytest.raises(PortBlocked):
        build(db)


def test_reserva_bloqueada_por_qualquer_sending_inclusive_orfao_ou_intent_terminal(tmp_path):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc")
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
              " VALUES ('old','x',1,'p',1,1,'settled')")
    raw(c).execute("INSERT INTO buy_port_inflight VALUES ('old','BS1','reserved','u',1)")
    c.execute("UPDATE buy_port_inflight SET state='sending'"); c.commit()                           # intent terminal + sending
    port, s = build(db)
    t = port._t
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "send_in_progress" and t.buys == 0


def test_inflight_orfao_triggers_ausentes_ou_alterados_bloqueiam_a_partida(tmp_path):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc"); c.commit()
    raw(c).execute("INSERT INTO buy_port_inflight VALUES ('ghost','BS1','reserved','u',1)"); c.commit()    # sem intent: referencia quebrada
    with pytest.raises(PortBlocked):
        build(db)
    db2, c2 = mkdb(tmp_path, "m.db")
    install_latch(c2, "db-abc"); c2.commit()
    c2.execute("DROP TRIGGER buy_port_guard_intent_upd"); c2.commit()
    with pytest.raises(PortBlocked):
        build(db2)
    with pytest.raises(LatchUnreadable):
        read_inflight(c2)
    install_latch(c2, "db-abc"); c2.commit()                                # migracao explicita recria o gatilho ausente
    build(db2)[0].close()
    c2.execute("DROP TRIGGER buy_port_guard_intent_del")
    c2.execute("CREATE TRIGGER buy_port_guard_intent_del BEFORE DELETE ON order_intents BEGIN SELECT 1; END"); c2.commit()
    with pytest.raises(PortBlocked):
        build(db2)                                                           # gatilho alterado nao e aceito


def test_gatilhos_do_protocolo_protegem_a_propria_tabela_inflight(tmp_path):
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc")
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
              " VALUES ('k','x',1,'p',1,1,'intent')")
    for sql in ("INSERT INTO buy_port_inflight VALUES ('k','BS1','reserved','u',1)",
                "UPDATE buy_port_inflight SET state='ended'"):
        with pytest.raises(sqlite3.Error):                                  # conexao SEM a funcao: fail-closed
            c.execute(sql)
    w = InflightWriter(c)
    w.insert_reserved("k", "u"); c.commit()
    for sql in ("DELETE FROM buy_port_inflight", "UPDATE buy_port_inflight SET intent_key='z'",
                "UPDATE buy_port_inflight SET session_uid='o'", "UPDATE buy_port_inflight SET state='ended'"):
        with pytest.raises(sqlite3.IntegrityError):                        # sem GRANT por statement: abortado mesmo na conexao da porta
            c.execute(sql)
    assert w.begin("k", "u") and w.end("k")
    c.commit()
    assert w.begin("k", "u") is False and w.end("k") is False              # ended e terminal
    with pytest.raises(sqlite3.IntegrityError):
        raw(c).execute("UPDATE buy_port_inflight SET state='sending'")      # nem funcao permissiva reabre 'ended'
    c.rollback()


def test_end_send_com_rowcount_zero_vira_incidente_e_latch(tmp_path):
    port, s, b, st, c = fmk(tmp_path)
    async def internal():
        d = sqlite3.connect(str(tmp_path / "f.db"), timeout=0.2)
        raw(d).execute("UPDATE buy_port_inflight SET state='ended'"); d.commit(); d.close()   # 'ending externo' com funcao propria
    b.internal = internal
    assert run(port.buy(REQ))["contract_id"] == 777                                     # o write ja tinha acontecido
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"
    inc = c.execute("SELECT count(*) FROM journal WHERE kind='buy_port_incident'").fetchone()[0]
    assert inc >= 1



def test_resolve_intent_admin_do_executor_e_barrado_enquanto_sending(tmp_path):
    from engine.execution.executor import resolve_intent_no_buy                   # adopt nao exercitado aqui (exige tabela orders)
    db, c = mkdb(tmp_path)
    install_latch(c, "db-abc")
    c.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
              " VALUES ('k','x',1,'p',1,1,'unknown')")
    w = InflightWriter(c); w.insert_reserved("k", "u"); w.begin("k", "u"); c.commit()
    ic = sqlite3.connect(db, isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError):
        resolve_intent_no_buy(ic, "k", evidence="operador conferiu o portfolio e o ledger do broker")
    assert c.execute("SELECT state FROM order_intents").fetchone()[0] == "unknown"


def test_ending_externo_sem_a_funcao_e_abortado_e_o_ledger_nao_muda_segunda_porta_nao_reserva(tmp_path):
    """Bypass do dev A (UPDATE inflight ended + UPDATE intent settled por outra conexao) agora FALHA em ambos os passos."""
    port, s, b, st, c = fmk(tmp_path)
    out = {}
    async def internal():
        d = sqlite3.connect(str(tmp_path / "f.db"), timeout=0.2)
        for k, sql in (("end", "UPDATE buy_port_inflight SET state='ended' WHERE state='sending'"),
                       ("settle", "UPDATE order_intents SET state='settled'")):
            try:
                d.execute(sql)
            except sqlite3.Error as exc:
                out[k] = type(exc).__name__
        d.close()
        s2, t2 = SessionOwner(), FencedBackend(None, Stop())
        s2.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
        p2 = offline_port(require_fenced=False, session=s2, transport=t2, stop=Stop(), intent_db_path=str(tmp_path / "f.db"),
                          db_manifest_provider=provider_for(str(tmp_path / "f.db")))
        try:
            await p2.buy(dict(REQ, decision_id=9))
        except PortBlocked as e:
            out["buy2"] = e.reason
        p2.close()
    b.internal = internal
    assert run(port.buy(REQ))["contract_id"] == 777
    assert out == {"end": "OperationalError", "settle": "IntegrityError", "buy2": "send_in_progress"}
    assert states(c) == ["bought"] and b.writes == 1


def test_CARACTERIZACAO_codigo_com_acesso_ao_db_registra_a_propria_funcao_e_encerra_o_envio_por_fora(tmp_path):
    """LOOPHOLE ABERTO (nao e autenticacao): conexao que registra buy_port_writer_ok permissiva consegue sending->ended e
    depois mudar a intent. O write acontece; so o pos-write detecta (incidente + latch)."""
    port, s, b, st, c = fmk(tmp_path)
    async def internal():
        d = raw(sqlite3.connect(str(tmp_path / "f.db"), timeout=0.2))
        d.execute("UPDATE buy_port_inflight SET state='ended' WHERE state='sending'")
        d.execute("UPDATE order_intents SET state='settled'"); d.commit(); d.close()
    b.internal = internal
    with pytest.raises(AmbiguousBuy) as e:
        run(port.buy(REQ))
    assert e.value.reason == "commit_after_accept_failed" and b.writes == 1
    assert c.execute("SELECT state FROM buy_port_latch").fetchone()[0] == "latched"
