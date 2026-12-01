"""Kill real (os._exit) em SUBPROCESSO apenas na 1a fase (o processo que cria a intencao). A 2a fase
(restart) reinicia componentes DENTRO do processo do pytest, nao em subprocesso isolado.
Sem rede, sem Deriv: broker de fixture. Evidencia offline, nao prova operacional."""
import os
import subprocess
import sys
import asyncio
import pytest
from engine.application.composer import plan_recovery, prepare_database
from engine.execution.executor import Executor, UnresolvedIntent, open_intent_conn
import sqlite3

CHILD = r'''
import asyncio, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
from test_executor_intent import FakeBroker, SettleBroker, new_decision
from engine.application.composer import prepare_database
from engine.execution.executor import Executor, open_intent_conn
from engine.storage.db import connect
path, marker, point = sys.argv[1], sys.argv[2], sys.argv[3]
prepare_database(path, environment="demo")
conn = connect(path)
dec = new_decision(conn, 1)
class B(FakeBroker):
    fixture_only = True
    async def call(self, req):
        if "buy" in req:
            open(marker, "a").write("buy\n")   # grava na ENTRADA de call('buy'): tentativa LOCAL, nao envio de rede
            if point == "buy_sent_reply_lost":
                os._exit(9)          # exit ANTES de super().call: prova tentativa local + intent duravel, NAO aceitacao pelo broker
        return await super().call(req)
ex = Executor(B("ok"), conn, intent_conn=open_intent_conn(path, 200))
asyncio.run(ex.execute(dec))
if point == "after_bought_commit":
    os._exit(9)                      # kill depois do commit orders+intent, antes do settlement
'''


def _run_child(tmp_path, point):
    db, marker = str(tmp_path / "k.db"), str(tmp_path / "marker.txt")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([os.getcwd()] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))
    r = subprocess.run([sys.executable, "-c", CHILD, db, marker, point], env=env, timeout=60,
                       stdout=subprocess.PIPE, stderr=None)
    return r.returncode, db, marker


def _states(db):
    c = sqlite3.connect(db)
    try:
        return ([r[0] for r in c.execute("SELECT state FROM order_intents")],
                c.execute("SELECT count(*) FROM orders").fetchone()[0])
    finally:
        c.close()


def test_kill_na_entrada_do_buy_tentativa_local_bloqueia_e_nao_recompra(tmp_path):
    rc, db, marker = _run_child(tmp_path, "buy_sent_reply_lost")
    assert rc == 9 and open(marker).read().count("buy") == 1
    st, orders = _states(db)
    assert st == ["intent"] and orders == 0               # intencao duravel gravada ANTES do buy
    r = prepare_database(db, environment="demo")           # restart do composer
    assert r["pending_intents"] == 1 and r["purchases_enabled"] is False
    plan = plan_recovery(db)
    assert plan["pending_blocks_purchases"] is True and plan["items"][0]["state"] == "intent"
    # novo processo: nova decisao no mesmo escopo e recusada, zero novo buy
    sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
    from test_executor_intent import FakeBroker, new_decision
    from engine.storage.db import connect
    conn = connect(db)
    dec = new_decision(conn, 2)
    class B(FakeBroker):
        fixture_only = True
    broker = B("ok")
    ex = Executor(broker, conn, intent_conn=open_intent_conn(db, 200))
    with pytest.raises(UnresolvedIntent):
        asyncio.run(ex.execute(dec))
    assert broker.buys() == []
    conn.close()


def test_kill_depois_do_commit_do_buy_recupera_e_repetir_recover_wait_e_idempotente(tmp_path):
    rc, db, marker = _run_child(tmp_path, "after_bought_commit")
    assert rc == 9 and open(marker).read().count("buy") == 1
    st, orders = _states(db)
    assert st == ["bought"] and orders == 1
    assert prepare_database(db, environment="demo")["pending_states"] == {"bought": 1}
    plan = plan_recovery(db)
    assert plan["pending_blocks_purchases"] is True and plan["items"][0]["required_action"].startswith("recover_open_orders")
    sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
    from test_executor_intent import SettleBroker
    from engine.storage.db import connect
    class B(SettleBroker):
        fixture_only = True
        async def call(self, req):
            if "portfolio" in req:
                return {"portfolio": {"contracts": [{"contract_id": 777}]}}
            return await super().call(req)
    broker = B("ok")
    conn = connect(db)
    ex = Executor(broker, conn, intent_conn=open_intent_conn(db, 200))
    orders = asyncio.run(ex.recover_open_orders())
    assert [o.contract_id for o in orders] == [777]
    def snapshot():
        c2 = sqlite3.connect(db)
        try:
            return (c2.execute("SELECT count(*) FROM orders").fetchone()[0],
                    c2.execute("SELECT status FROM orders").fetchall(),
                    c2.execute("SELECT count(*) FROM journal WHERE kind='result'").fetchone()[0],
                    c2.execute("SELECT state, settle_status FROM order_intents").fetchall())
        finally:
            c2.close()
    asyncio.run(ex.wait_result(orders[0]))
    first = snapshot()
    assert broker.buys() == []                                   # recuperar nunca compra
    assert first[0] == 1 and first[2] == 1 and [s[0] for s in first[3]] == ["settled"]
    assert _states(db)[0] == ["settled"] and plan_recovery(db)["pending"] == 0
    # repetir recover + wait_result: nada novo (ordem liquidada nao reabre; contagens e journal iguais)
    again = asyncio.run(ex.recover_open_orders())
    assert again == []
    try:
        asyncio.run(ex.wait_result(orders[0]))      # segundo wait_result da MESMA ordem
    except Exception as exc:                        # recusa explicita tambem e aceitavel
        print('segundo wait_result recusado:', type(exc).__name__)
    assert snapshot() == first                      # em qualquer caso: sem ordem, journal ou estado novo
    conn.close()


def test_backup_restore_preserva_intents_schema_e_epoch(tmp_path):
    import gzip
    import io
    from contextlib import redirect_stdout
    from engine.jobs.backup import export_database
    from engine.application.composer import purchase_gate
    db = str(tmp_path / "src.db")
    prepare_database(db, environment="demo")
    ic = open_intent_conn(db)
    ic.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)"
               " VALUES ('k1','demo:a',1,'p',0.5,1,'unknown')")
    ic.close()
    c = sqlite3.connect(db)
    epoch_src = c.execute("SELECT value FROM engine_state WHERE key='cut_epoch_signal_id'").fetchone()
    c.close()
    with redirect_stdout(io.StringIO()):
        art = export_database(db, str(tmp_path / "bk"), keep=3)
    restored = str(tmp_path / "restored.db")
    with gzip.open(art, "rb") as s, open(restored, "wb") as o:
        o.write(s.read())
    r = prepare_database(restored, environment="demo")            # restore passa pela MESMA partida
    assert r["install_kind"] == "f16" and r["pending_states"] == {"unknown": 1}   # intent sobrevive e continua bloqueando
    c = sqlite3.connect(restored)
    assert c.execute("SELECT value FROM engine_state WHERE key='cut_epoch_signal_id'").fetchone() == epoch_src
    c.close()
    assert plan_recovery(restored)["pending_blocks_purchases"] is True
    assert purchase_gate(r, session_ctx=None)[0] is False
