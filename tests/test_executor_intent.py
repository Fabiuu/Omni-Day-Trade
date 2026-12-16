import asyncio
import sqlite3
import json
import sys
import types

try:
    import websockets  # noqa: F401
except ImportError:  # só o import; nenhum socket é aberto nestes testes
    sys.modules["websockets"] = types.ModuleType("websockets")

import pytest

from engine.execution.executor import (Executor, UnresolvedIntent,
                                       UnverifiedSession, open_intent_conn,
                                       pending_intents, resolve_intent_adopt,
                                       resolve_intent_no_buy, scope_for)
from engine.models import Candidate, Decision, Direction, Regime, SignalSet, Vote
from engine.execution.executor import install_intent_schema
from engine.storage.db import connect as _connect


def connect(path):
    c = _connect(path)
    install_intent_schema(c)
    return c

EV = "portfolio conferido manualmente 16:30"


class FakeBroker:
    """Sem rede. buy_mode: ok | raise | raise_after (aceita e perde resposta)."""
    fixture_only = True

    def __init__(self, buy_mode="ok"):
        self.buy_mode, self.calls, self.accepted = buy_mode, [], 0

    async def call(self, req):
        self.calls.append(req)
        if "proposal" in req:
            return {"proposal": {"id": "P1", "ask_price": 10.0}}
        if "buy" in req:
            if self.buy_mode == "raise":
                raise RuntimeError("rede caiu")
            self.accepted += 1
            if self.buy_mode == "raise_after":
                raise RuntimeError("resposta perdida")
            return {"buy": {"contract_id": 776 + self.accepted, "buy_price": 10.0, "start_time": 1_800_000_000}}
        if "portfolio" in req:
            return {"portfolio": {"contracts": []}}
        raise AssertionError(req)

    def buys(self):
        return [c for c in self.calls if "buy" in c]


class SettleBroker(FakeBroker):
    msg = None

    async def subscribe_channel(self, req):
        q = asyncio.Queue()
        poc = {"is_sold": 1, "profit": 5.0, "status": "won", "sell_time": 1,
               "contract_id": req["contract_id"]}
        poc.update(self.msg or {})
        q.put_nowait({"proposal_open_contract": poc})
        return 1, q

    def drop_channel(self, rid):
        pass

    async def forget_once(self, sid):
        pass


def new_decision(conn, epoch, votes=()):
    sid = conn.execute("INSERT INTO signals (symbol, epoch, regime, indicators)"
                       " VALUES ('R_100', ?, 'trend', '{}')", (epoch,)).lastrowid
    conn.execute("INSERT INTO decisions (signal_id, direction, payout, duration_s, approved,"
                 " stake, reasons) VALUES (?, 'CALL', 0.9, 300, 1, 10, '[]')", (sid,))
    conn.commit()
    return Decision(Candidate(SignalSet("R_100", epoch, {}, Regime("trend")),
                              Direction("CALL"), 0.9, 300), list(votes), True, 10.0)


def make(tmp_path, mode="ok", broker=None, busy_ms=200):
    path = str(tmp_path / "t.db")
    conn = connect(path)
    dec = new_decision(conn, 1)
    ic = open_intent_conn(path, busy_ms)
    ex = Executor(broker or FakeBroker(mode), conn, intent_conn=ic)
    return ex, dec, conn


def run(coro):
    return asyncio.run(coro)


def states(conn):
    return [r[0] for r in conn.execute("SELECT state FROM order_intents")]


def count(conn, sql):
    return conn.execute(sql).fetchone()[0]


def test_happy_path_intent_then_bought_one_transaction(tmp_path):
    ex, dec, conn = make(tmp_path)
    order = run(ex.execute(dec))
    assert order.contract_id == 777 and states(conn) == ["bought"]
    row = conn.execute("SELECT contract_id, order_id FROM order_intents").fetchone()
    assert row[0] == 777 and row[1] == conn.execute("SELECT id FROM orders").fetchone()[0]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='order'") == 1
    assert [p["state"] for p in pending_intents(conn)] == ["bought"]  # ativa até liquidar


def test_intent_is_durable_before_buy_is_sent(tmp_path):
    ex, dec, conn = make(tmp_path)
    seen = {}
    orig = ex.client.call

    async def spy(req):
        if "buy" in req:
            other = sqlite3.connect(str(tmp_path / "t.db"))
            seen["rows"] = other.execute("SELECT state FROM order_intents").fetchall()
        return await orig(req)

    ex.client.call = spy
    run(ex.execute(dec))
    assert seen["rows"] == [("intent",)]


def test_write_failure_after_buy_blocks_and_recovery_with_same_contract(tmp_path):
    ex, dec, conn = make(tmp_path)
    conn.execute("CREATE TRIGGER t_fail BEFORE INSERT ON orders"
                 " BEGIN SELECT RAISE(ABORT, 'x'); END")
    conn.commit()
    with pytest.raises(Exception):
        run(ex.execute(dec))
    assert ex.client.accepted == 1 and count(conn, "SELECT count(*) FROM orders") == 0
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='order'") == 0
    assert states(conn) == ["bought_unrecorded"]
    key = pending_intents(conn)[0]["idempotency_key"]
    assert pending_intents(conn)[0]["contract_id"] == 777
    conn.execute("DROP TRIGGER t_fail")
    conn.commit()
    ic = ex._ic()
    # outro contract_id é recusado; o MESMO (salvo na própria intenção) é aceito
    with pytest.raises(ValueError):
        resolve_intent_adopt(ic, key, contract_id=778, buy_price=10.0,
                             epoch_open=1_800_000_000, duration_s=300, evidence=EV)
    resolve_intent_adopt(ic, key, contract_id=777, buy_price=10.0,
                         epoch_open=1_800_000_000, duration_s=300, evidence=EV)
    assert states(conn) == ["bought"] and count(conn, "SELECT count(*) FROM orders") == 1


def test_real_process_kill_after_buy_leaves_blocking_intent(tmp_path):
    """os._exit logo após o buy aceito; novo processo vê a intenção pendente e
    não compra. Prova de kill de processo, não de queda de energia."""
    import pathlib
    import subprocess
    import textwrap
    root = str(pathlib.Path(__file__).resolve().parents[1])
    code = textwrap.dedent("""
        import asyncio, os, sys, types, pathlib
        sys.modules.setdefault("websockets", types.ModuleType("websockets"))
        sys.path.insert(0, %r)
        from tests.test_executor_intent import make
        ex, dec, conn = make(pathlib.Path(%r))
        orig = ex.client.call
        async def call(req):
            r = await orig(req)
            if "buy" in req:
                os._exit(0)
            return r
        ex.client.call = call
        asyncio.run(ex.execute(dec))
    """) % (root, str(tmp_path))
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
    conn = sqlite3.connect(str(tmp_path / "t.db"))
    assert [r[0] for r in conn.execute("SELECT state FROM order_intents")] == ["intent"]
    assert count(conn, "SELECT count(*) FROM orders") == 0
    ex = Executor(FakeBroker(), conn, intent_conn=open_intent_conn(str(tmp_path / "t.db"), 200))
    dec = Decision(Candidate(SignalSet("R_100", 1, {}, Regime("trend")), Direction("CALL"),
                             0.9, 300), [], True, 10.0)
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec))
    assert ex.client.buys() == []


def test_buy_exception_marks_unknown_never_retries(tmp_path):
    ex, dec, conn = make(tmp_path, "raise_after")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    assert states(conn) == ["unknown"] and len(ex.client.buys()) == 1
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec))
    assert len(ex.client.buys()) == 1


def test_same_decision_never_buys_twice(tmp_path):
    ex, dec, conn = make(tmp_path)
    run(ex.execute(dec))
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec))
    assert len(ex.client.buys()) == 1


def test_no_buy_resolve_unblocks_and_requires_evidence(tmp_path):
    ex, dec, conn = make(tmp_path, "raise")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    ic = ex._ic()
    for bad in ("", "  ", None, "x" * 201):
        with pytest.raises(ValueError):
            resolve_intent_no_buy(ic, key, evidence=bad)
    resolve_intent_no_buy(ic, key, evidence=EV)
    with pytest.raises(ValueError):
        resolve_intent_no_buy(ic, key, evidence=EV)
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='intent_resolved_no_buy'"
                 " AND payload LIKE '%\"verified\": false%'") == 1
    ex.client.buy_mode = "ok"
    assert run(ex.execute(new_decision(conn, 2))).contract_id == 777


def test_no_buy_resolve_refuses_bought(tmp_path):
    ex, dec, conn = make(tmp_path)
    run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    with pytest.raises(ValueError):
        resolve_intent_no_buy(ex._ic(), key, evidence=EV)


def test_gather_two_decisions_empilha_dois_buys(tmp_path):
    ex, dec1, conn = make(tmp_path)
    dec2 = new_decision(conn, 2)
    orig = ex.client.call

    async def slow(req):
        await asyncio.sleep(0.01)
        return await orig(req)

    ex.client.call = slow

    async def both():
        return await asyncio.gather(ex.execute(dec1), ex.execute(dec2),
                                    return_exceptions=True)

    res = run(both())
    assert sum(isinstance(r, UnresolvedIntent) for r in res) == 0
    assert len(ex.client.buys()) == 2 and count(conn, "SELECT count(*) FROM orders") == 2


def test_two_executors_two_connections_empilha_dois_buys(tmp_path):
    ex1, dec1, conn1 = make(tmp_path)
    ex2 = Executor(FakeBroker(), sqlite3.connect(str(tmp_path / "t.db")),
                   intent_conn=open_intent_conn(str(tmp_path / "t.db"), 200))
    dec2 = new_decision(conn1, 2)

    async def both():
        return await asyncio.gather(ex1.execute(dec1), ex2.execute(dec2),
                                    return_exceptions=True)

    res = run(both())
    assert sum(isinstance(r, UnresolvedIntent) for r in res) == 0
    assert len(ex1.client.buys()) + len(ex2.client.buys()) == 2


def test_bought_open_order_empilha_mesma_direcao(tmp_path):
    ex, dec, conn = make(tmp_path)
    run(ex.execute(dec))
    run(ex.execute(new_decision(conn, 2)))
    assert len(ex.client.buys()) == 2


def test_wait_result_one_transaction_settles_and_releases(tmp_path):
    votes = [Vote("a1", True, 0.9, "r"), Vote("a2", False, 0.9, "r")]
    ex, _, conn = make(tmp_path, broker=SettleBroker())
    dec = new_decision(conn, 2, votes)
    order = run(ex.execute(dec))
    run(ex.wait_result(order))
    assert states(conn) == ["settled"]
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "won"
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 1
    sc = dict(((r[0], r[1]), (r[2], r[3])) for r in conn.execute(
        "SELECT agent_name, regime, wins, losses FROM agent_scores"))
    assert sc[("a1", "trend")] == (1, 0) and sc[("a2", "trend")] == (0, 1)
    assert run(ex.execute(new_decision(conn, 3))).contract_id == 778


def test_wait_result_crash_keeps_scope_blocked_and_result_not_lost(tmp_path):
    votes = [Vote("a1", True, 0.9, "r")]
    ex, _, conn = make(tmp_path, broker=SettleBroker())
    order = run(ex.execute(new_decision(conn, 2, votes)))
    conn.execute("CREATE TRIGGER j_fail BEFORE INSERT ON journal WHEN NEW.kind='result'"
                 " BEGIN SELECT RAISE(ABORT, 'x'); END")
    conn.commit()
    with pytest.raises(Exception):
        run(ex.wait_result(order))
    assert states(conn) == ["bought"]  # escopo NÃO foi liberado
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "open"
    assert count(conn, "SELECT count(*) FROM agent_scores") == 0
    conn.execute("DROP TRIGGER j_fail")
    conn.commit()
    run(ex.wait_result(order))  # retry completo
    assert states(conn) == ["settled"] and count(conn, "SELECT count(*) FROM agent_scores") == 1


def test_custom_scoreboard_runs_after_commit(tmp_path):
    calls = []

    class SB:
        def record_outcome(self, name, regime, right):
            calls.append((name, right))

    ex, _, conn = make(tmp_path, broker=SettleBroker())
    ex.scoreboard = SB()
    order = run(ex.execute(new_decision(conn, 2, [Vote("a1", True, 0.9, "r")])))
    run(ex.wait_result(order))
    assert states(conn) == ["settled"] and calls == [("a1", True)]


def test_adopt_validation_atomicity_and_blocking(tmp_path):
    ex, dec, conn = make(tmp_path, "raise_after")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    ic = ex._ic()
    key = pending_intents(conn)[0]["idempotency_key"]
    good = dict(contract_id=777, buy_price=10.0, epoch_open=1_800_000_000,
                duration_s=300, evidence=EV)
    for bad in (dict(good, contract_id=None), dict(good, contract_id=0),
                dict(good, buy_price=float("nan")), dict(good, buy_price=-1),
                dict(good, epoch_open=0), dict(good, duration_s=10**9),
                dict(good, status="bogus"), dict(good, contract_id=True),
                dict(good, evidence="")):
        with pytest.raises(ValueError):
            resolve_intent_adopt(ic, key, **bad)
    assert count(conn, "SELECT count(*) FROM orders") == 0
    conn.execute("CREATE TRIGGER j_fail BEFORE INSERT ON journal"
                 " BEGIN SELECT RAISE(ABORT, 'x'); END")
    conn.commit()
    with pytest.raises(Exception):
        resolve_intent_adopt(ic, key, **good)
    assert count(conn, "SELECT count(*) FROM orders") == 0 and states(conn) == ["unknown"]
    conn.execute("DROP TRIGGER j_fail")
    conn.commit()
    resolve_intent_adopt(ic, key, **good)
    assert count(conn, "SELECT count(*) FROM orders") == 1 and states(conn) == ["bought"]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='intent_adopted'") == 1
    with pytest.raises(ValueError):
        resolve_intent_adopt(ic, key, **good)
    ex.client.buy_mode = "ok"
    run(ex.execute(new_decision(conn, 2)))  # empilha mesma direcao


def test_adopt_terminal_status_releases(tmp_path):
    ex, dec, conn = make(tmp_path, "raise_after")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    resolve_intent_adopt(ex._ic(), key, contract_id=777, buy_price=10.0,
                         epoch_open=1_800_000_000, duration_s=300, status="lost",
                         evidence=EV, settle_profit="-1.0")
    assert states(conn) == ["settled"]
    ex.client.buy_mode = "ok"
    assert run(ex.execute(new_decision(conn, 2))).contract_id == 778  # empilha/liberado


def test_adopt_terminal_grava_resultado_lucro_e_placar(tmp_path):
    ex, dec, conn = make(tmp_path, "raise_after")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    resolve_intent_adopt(ex._ic(), key, contract_id=777, buy_price=10.0,
                         epoch_open=1_800_000_000, duration_s=300, status="won",
                         evidence=EV, settle_profit="0.88")
    row = conn.execute("SELECT state, settle_profit, settle_status, settle_epoch,"
                       " settle_digest FROM order_intents").fetchone()
    assert row[0] == "settled" and row[1] == "0.88" and row[2] == "won"
    assert row[3] == 1_800_000_000 + 300 and row[4]
    jr = conn.execute("SELECT payload FROM journal WHERE kind='result'").fetchall()
    assert len(jr) == 1
    p = json.loads(jr[0][0])
    assert p["contract_id"] == 777 and p["won"] is True and p["profit"] == "0.88"
    assert p["source"] == "operator_adopt" and p["verified"] is False
    assert p["settle_epoch"] == 1_800_000_000 + 300
    es = p.get("evaluation_scope")
    assert es is None or (es["environment"] == "demo" and es["duration_s"] == 300)


def test_adopt_terminal_exige_lucro_e_open_recusa(tmp_path):
    ex, dec, conn = make(tmp_path, "raise_after")
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    base = dict(contract_id=777, buy_price=10.0, epoch_open=1_800_000_000,
                duration_s=300, evidence=EV)
    for bad in (dict(base, status="won"),
                dict(base, status="lost", settle_profit=None),
                dict(base, status="won", settle_profit="abc"),
                dict(base, status="won", settle_profit=float("inf")),
                dict(base, status="won", settle_profit=True),
                dict(base, status="open", settle_profit="0.88"),
                dict(base, status="open", settle_epoch=123)):
        with pytest.raises(ValueError):
            resolve_intent_adopt(ex._ic(), key, **bad)
    assert count(conn, "SELECT count(*) FROM orders") == 0
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 0


def test_pending_intents_never_commits_callers_work(tmp_path):
    ex, dec, conn = make(tmp_path)
    conn.execute("INSERT INTO engine_state (key, value) VALUES ('foreign', '1')")
    assert conn.in_transaction
    pending_intents(conn)
    assert conn.in_transaction
    conn.rollback()
    assert count(conn, "SELECT count(*) FROM engine_state WHERE key='foreign'") == 0


def test_pending_intents_missing_table_is_empty_and_creates_nothing(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "x.db"))
    assert pending_intents(conn) == []
    assert count(conn, "SELECT count(*) FROM sqlite_master") == 0


def test_caller_write_lock_blocks_reservation_failclosed(tmp_path):
    ex, dec, conn = make(tmp_path)
    conn.execute("INSERT INTO engine_state (key, value) VALUES ('foreign', '1')")
    with pytest.raises(sqlite3.OperationalError):
        run(ex.execute(dec))
    assert ex.client.buys() == []
    assert conn.in_transaction  # trabalho do chamador intacto, nem commitado nem revertido
    conn.rollback()


def test_caller_gains_transaction_after_buy_failclosed(tmp_path):
    ex, dec, conn = make(tmp_path)
    orig = ex.client.call

    async def spy(req):
        r = await orig(req)
        if "buy" in req:  # chamador abre transação de escrita depois do await
            conn.execute("INSERT INTO engine_state (key, value) VALUES ('foreign', '1')")
        return r

    ex.client.call = spy
    with pytest.raises(sqlite3.OperationalError):
        run(ex.execute(dec))
    assert conn.in_transaction  # nada do chamador foi commitado por nós
    conn.rollback()
    assert states(conn) == ["intent"]  # permanece ativa
    assert count(conn, "SELECT count(*) FROM orders") == 0
    # Empilhar nao bloqueia na reserva; o spy repete a transacao do
    # chamador pos-buy e o fail-closed dispara de novo.
    with pytest.raises(sqlite3.OperationalError):
        run(ex.execute(new_decision(conn, 2)))
    assert len(ex.client.buys()) == 2
    conn.rollback()


def test_intent_conn_contract_is_enforced(tmp_path):
    path = str(tmp_path / "t.db")
    conn = connect(path)
    with pytest.raises(RuntimeError):  # modo legado (não autocommit) recusado
        resolve_intent_no_buy(conn, "k", evidence=EV)
    ic = open_intent_conn(path)
    ic.execute("BEGIN")
    with pytest.raises(RuntimeError):  # já em transação: recusa sem rollback
        resolve_intent_no_buy(ic, "k", evidence=EV)
    assert ic.in_transaction
    ic.execute("ROLLBACK")
    with pytest.raises(RuntimeError):
        Executor(FakeBroker(), sqlite3.connect(":memory:"))._ic()


def test_unverified_session_never_buys(tmp_path):
    class NoProv:
        def __init__(self):
            self.calls = []

        async def call(self, req):
            self.calls.append(req)
            raise AssertionError("não deveria chamar o broker")

    ex, dec, conn = make(tmp_path, broker=NoProv())
    with pytest.raises(UnverifiedSession):
        run(ex.execute(dec))
    assert ex.client.calls == [] and count(conn, "SELECT count(*) FROM order_intents") == 0
    with pytest.raises(UnverifiedSession):
        scope_for({"origin": "other"})
    with pytest.raises(UnverifiedSession):
        scope_for(None)


def test_scope_isolated_per_account_and_hashed(tmp_path):
    a = scope_for({"origin": "deriv_demo_broker", "environment": "demo", "loginid": "VRTC1"})
    b = scope_for({"origin": "deriv_demo_broker", "environment": "demo", "loginid": "VRTC2"})
    assert a != b and "VRTC1" not in a and scope_for({"origin": "synthetic_fixture"}) == "fixture"
    ex, dec, conn = make(tmp_path)
    for k, sc, cid in (("x", a, 5), ("y", b, 6)):
        conn.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id,"
            " ask_price, created_ms, state, contract_id) VALUES (?, ?, 9,'P',1.0,1,'bought',?)",
                     (k, sc, cid))
    conn.commit()
    assert run(ex.execute(dec)).contract_id == 777  # fixture não bloqueado por outras contas


def test_check_constraint_and_missing_schema(tmp_path):
    ex, dec, conn = make(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id,"
            " ask_price, created_ms, state) VALUES ('k','fixture',1,'P',1,1,'weird')")
    conn.rollback()
    old = str(tmp_path / "old.db")
    c = sqlite3.connect(old)
    c.executescript("CREATE TABLE decisions(id INTEGER);")
    c.commit()
    ex2 = Executor(FakeBroker(), c, intent_conn=open_intent_conn(old))
    with pytest.raises(RuntimeError):
        run(ex2.execute(dec))  # sem schema: recusa
    assert ex2.client.buys() == []


def test_v1_database_gets_table_via_install(tmp_path):
    p = str(tmp_path / "v1.db")
    c = _connect(p)  # só o schema do repo (v1), sem a tabela de intenções
    assert count(c, "SELECT count(*) FROM sqlite_master WHERE name='order_intents'") == 0
    install_intent_schema(c)
    install_intent_schema(c)  # idempotente
    assert count(c, "SELECT count(*) FROM sqlite_master WHERE name IN"
                 " ('order_intents','active_intents_per_scope')") == 2
    from engine.execution.executor import require_intent_schema
    require_intent_schema(c)
    c.execute("INSERT INTO engine_state (key, value) VALUES ('x', '1')")
    with pytest.raises(RuntimeError):
        install_intent_schema(c)  # transação aberta: recusa
    c.rollback()


def test_snapshot_via_sqlite_backup_api_carries_intents(tmp_path):
    ex, dec, conn = make(tmp_path)
    run(ex.execute(dec))
    snap = sqlite3.connect(str(tmp_path / "snap.db"))
    conn.backup(snap)
    assert snap.execute("SELECT state FROM order_intents").fetchall() == [("bought",)]


def test_unapproved_decision_writes_no_intent(tmp_path):
    ex, dec, conn = make(tmp_path)
    dec.approved = False
    with pytest.raises(ValueError):
        run(ex.execute(dec))
    assert ex.client.calls == [] and count(conn, "SELECT count(*) FROM order_intents") == 0


def settle_setup(tmp_path, votes=(Vote("a1", True, 0.9, "r"),)):
    ex, _, conn = make(tmp_path, broker=SettleBroker())
    order = run(ex.execute(new_decision(conn, 2, list(votes))))
    return ex, conn, order


def scores(conn):
    return [tuple(r) for r in conn.execute("SELECT agent_name, wins, losses FROM agent_scores")]


def test_settlement_replay_is_noop_no_second_journal_or_score(tmp_path):
    ex, conn, order = settle_setup(tmp_path)
    run(ex.wait_result(order))
    run(ex.wait_result(order))
    assert scores(conn) == [("a1", 1, 0)]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 1
    assert states(conn) == ["settled"]


def test_concurrent_double_wait_result_settles_once(tmp_path):
    ex, conn, order = settle_setup(tmp_path)

    async def both():
        return await asyncio.gather(ex.wait_result(order), ex.wait_result(order))

    run(both())
    assert scores(conn) == [("a1", 1, 0)]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 1


def test_conflicting_replay_fails_and_writes_nothing(tmp_path):
    ex, conn, order = settle_setup(tmp_path)
    run(ex.wait_result(order))
    ex.client.msg = {"profit": -3.0, "status": "lost"}
    from engine.execution.executor import SettlementConflict
    with pytest.raises(SettlementConflict):
        run(ex.wait_result(order))
    ex.client.msg = {"profit": 6.0}  # mesmo status, lucro diferente
    with pytest.raises(SettlementConflict):
        run(ex.wait_result(order))
    assert scores(conn) == [("a1", 1, 0)]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 1
    assert conn.execute("SELECT status FROM orders").fetchone()[0] == "won"


def test_invalid_profit_and_contract_mismatch_write_nothing(tmp_path):
    from engine.data.deriv_client import DerivError
    ex, conn, order = settle_setup(tmp_path)
    for msg in ({"profit": 1e999}, {"profit": "1e999"}, {"profit": "1e-999"},
                {"profit": "5e12"}, {"contract_id": None}, {"contract_id": "abc"},
                {"profit": float("nan")}, {"profit": float("inf")}, {"profit": "abc"},
                {"profit": None}, {"profit": True}, {"profit": []}, {"contract_id": 999}):
        ex.client.msg = msg
        with pytest.raises(DerivError):
            run(ex.wait_result(order))
    assert states(conn) == ["bought"] and scores(conn) == []
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 0
    ex.client.msg = {"profit": "5.50", "contract_id": "777"}
    run(ex.wait_result(order))
    assert states(conn) == ["settled"]


def test_settlement_bound_to_account_intent_and_order(tmp_path):
    from engine.execution.executor import SettlementConflict
    ex, conn, order = settle_setup(tmp_path)
    conn.execute("UPDATE order_intents SET scope = 'demo:other'")
    conn.commit()
    with pytest.raises(SettlementConflict):
        run(ex.wait_result(order))
    conn.execute("UPDATE order_intents SET scope = 'fixture', order_id = 999")
    conn.commit()
    with pytest.raises(SettlementConflict):
        run(ex.wait_result(order))
    conn.execute("UPDATE order_intents SET order_id = (SELECT id FROM orders)")
    conn.execute("INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open,"
                 " duration_s, status) VALUES (1, 777, 10.0, 1, 300, 'open')")
    conn.commit()
    with pytest.raises(SettlementConflict):  # duas linhas de orders para o contrato
        run(ex.wait_result(order))
    assert scores(conn) == [] and count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 0


def test_legacy_order_without_intent_fails_until_bound(tmp_path):
    from engine.execution.executor import SettlementConflict, bind_legacy_order
    ex, _, conn = make(tmp_path, broker=SettleBroker())
    from engine.models import Order
    dec = new_decision(conn, 5, [Vote("a1", True, 0.9, "r")])
    conn.execute("INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open,"
                 " duration_s, status) VALUES (1, 888, 10.0, 1, 300, 'open')")
    conn.commit()
    order = Order(dec, 888, 10.0, 1, 300)
    with pytest.raises(SettlementConflict):  # legado não liquida sem vínculo
        run(ex.wait_result(order))
    assert scores(conn) == [] and conn.execute("SELECT status FROM orders").fetchone()[0] == "open"
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    ic = ex._ic()
    for bad in (dict(scope="", evidence=EV), dict(scope="fixture", evidence="")):
        with pytest.raises(ValueError):
            bind_legacy_order(ic, oid, **bad)
    bind_legacy_order(ic, oid, scope="fixture", evidence=EV)
    with pytest.raises(ValueError):
        bind_legacy_order(ic, oid, scope="fixture", evidence=EV)  # já vinculada
    assert states(conn) == ["bought"]
    run(ex.wait_result(order))
    run(ex.wait_result(order))
    assert scores(conn) == [("a1", 1, 0)] and states(conn) == ["settled"]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='legacy_order_bound'") == 1


def test_replay_with_different_epoch_or_flags_conflicts(tmp_path):
    from engine.execution.executor import SettlementConflict
    ex, conn, order = settle_setup(tmp_path)
    run(ex.wait_result(order))
    row = conn.execute("SELECT settle_profit, settle_status, settle_epoch, settle_digest"
                       " FROM order_intents").fetchone()
    assert row[0] == "5" and row[1] == "won" and row[2] == 1 and len(row[3]) == 64
    for msg in ({"sell_time": 2}, {"is_sold": 0, "is_expired": 1}):
        ex.client.msg = msg
        with pytest.raises(SettlementConflict):
            run(ex.wait_result(order))
    ex.client.msg = {"profit": "5.00", "current_time": 99999}  # mesma evidência: no-op
    run(ex.wait_result(order))
    assert scores(conn) == [("a1", 1, 0)]
    assert count(conn, "SELECT count(*) FROM journal WHERE kind='result'") == 1


def test_operator_closed_intent_has_no_broker_evidence_so_wait_result_conflicts(tmp_path):
    from engine.execution.executor import SettlementConflict
    ex, dec, conn = make(tmp_path, "raise_after", )
    ex.client.__class__ = type("SB", (SettleBroker,), {})
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    key = pending_intents(conn)[0]["idempotency_key"]
    resolve_intent_adopt(ex._ic(), key, contract_id=777, buy_price=10.0,
                         epoch_open=1_800_000_000, duration_s=300, status="won", evidence=EV,
                         settle_profit="0.88")
    from engine.models import Order
    with pytest.raises(SettlementConflict):
        run(ex.wait_result(Order(dec, 777, 10.0, 1_800_000_000, 300)))
    # o unico journal 'result' e o da adocao (source=operator_adopt); o
    # wait_result conflitante NAO escreveu nada por cima da evidencia do operador
    jr = conn.execute("SELECT payload FROM journal WHERE kind='result'").fetchall()
    assert len(jr) == 1 and json.loads(jr[0][0])["source"] == "operator_adopt"


def test_intent_conn_must_point_to_same_database(tmp_path):
    ex, dec, conn = make(tmp_path)
    other = str(tmp_path / "other.db")
    connect(other).close()
    ex2 = Executor(FakeBroker(), conn, intent_conn=open_intent_conn(other))
    with pytest.raises(RuntimeError):
        run(ex2.execute(dec))
    assert ex2.client.calls == []


def test_schema_definition_checked_not_just_names(tmp_path):
    from engine.execution.executor import require_intent_schema
    v1 = sqlite3.connect(str(tmp_path / "v1.db"))  # tabela F16v1 incompatível
    v1.executescript("""
        CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY, decision_id INTEGER NOT NULL,
          proposal_id TEXT NOT NULL, ask_price REAL NOT NULL, created_ms INTEGER NOT NULL,
          state TEXT NOT NULL, contract_id INTEGER, order_id INTEGER);
        CREATE INDEX active_intents_per_scope ON order_intents (decision_id);""")
    with pytest.raises(RuntimeError):
        require_intent_schema(v1)
    # colunas certas, índice errado (não parcial / único antigo)
    ex, dec, conn = make(tmp_path)
    require_intent_schema(conn)  # a definição proposta passa
    conn.execute("DROP INDEX active_intents_per_scope")
    conn.execute("CREATE INDEX active_intents_per_scope ON order_intents (scope)")
    with pytest.raises(RuntimeError):  # sem o WHERE parcial
        require_intent_schema(conn)
    conn.execute("DROP INDEX active_intents_per_scope")
    conn.execute("CREATE UNIQUE INDEX active_intents_per_scope ON order_intents (scope)"
                 " WHERE state NOT IN ('settled', 'resolved_no_buy')")
    with pytest.raises(RuntimeError):  # UNIQUE antigo (1 ativa/par) recusado
        require_intent_schema(conn)
    conn.execute("DROP INDEX active_intents_per_scope")
    conn.execute("CREATE INDEX active_intents_per_scope ON order_intents (scope)"
                 " WHERE state NOT IN ('settled')")
    with pytest.raises(RuntimeError):  # WHERE diferente
        require_intent_schema(conn)
    assert ex.client.buys() == []


def test_executor_with_incompatible_table_refuses_before_broker(tmp_path):
    path = str(tmp_path / "bad.db")
    c = connect(path)
    new_decision(c, 1)
    c.execute("DROP INDEX active_intents_per_scope")
    c.execute("DROP TABLE order_intents")
    c.execute("CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY, state TEXT)")
    c.commit()
    ex = Executor(FakeBroker(), c, intent_conn=open_intent_conn(path))
    with pytest.raises(RuntimeError):
        run(ex.execute(new_decision(c, 2)))
    assert ex.client.calls == []


def test_close_closes_owned_connection_only(tmp_path):
    path = str(tmp_path / "o.db")
    conn = connect(path)
    dec = new_decision(conn, 1)
    with Executor(FakeBroker(), conn) as ex:  # abre a própria conexão dedicada
        run(ex.execute(dec))
        owned = ex._intent_conn
    with pytest.raises(sqlite3.ProgrammingError):
        owned.execute("SELECT 1")
    ex.close()  # idempotente
    injected = open_intent_conn(path)
    ex2 = Executor(FakeBroker(), conn, intent_conn=injected)
    ex2._ic()
    ex2.close()
    injected.execute("SELECT 1")  # injetada continua aberta (é do chamador)


def tamper_executor_refuses(tmp_path, ddl_list, name):
    path = str(tmp_path / f"{name}.db")
    c = connect(path)
    dec = new_decision(c, 1)
    for d in ddl_list:
        c.execute(d)
    c.commit()
    ex = Executor(FakeBroker(), c, intent_conn=open_intent_conn(path, 200))
    with pytest.raises(RuntimeError):
        run(ex.execute(dec))
    assert ex.client.calls == []
    return c


def test_tampered_index_and_check_are_refused(tmp_path):
    drop_idx = "DROP INDEX active_intents_per_scope"
    mk = "CREATE INDEX active_intents_per_scope ON order_intents (scope) WHERE "
    tamper_executor_refuses(tmp_path, [drop_idx, mk + "state NOT IN ('settled','resolved_no_buy') AND 0"], "and0")
    tamper_executor_refuses(tmp_path, [drop_idx, mk + "state NOT IN ('settled','resolved_no_buy') OR 0"], "or0")
    tamper_executor_refuses(tmp_path, [drop_idx, "CREATE INDEX active_intents_per_scope ON order_intents (scope)"], "nowhere")
    tamper_executor_refuses(tmp_path, ["CREATE INDEX extra_ix ON order_intents (state)"], "extraidx")
    tamper_executor_refuses(tmp_path, ["CREATE TRIGGER trg AFTER INSERT ON order_intents"
                                       " BEGIN SELECT 1; END"], "trigger")
    # CHECK com brecha OR 1: recria a tabela vazia com o CHECK adulterado
    from engine.execution.executor import INTENT_TABLE_SQL
    evil = INTENT_TABLE_SQL.replace("('intent', 'unknown',", "('intent', 'unknown',", 1).replace(
        "'resolved_no_buy'))", "'resolved_no_buy') OR 1)", 1)
    assert evil != INTENT_TABLE_SQL
    tamper_executor_refuses(tmp_path, [drop_idx, "DROP TABLE order_intents", evil,
                                       "CREATE INDEX active_intents_per_scope ON order_intents (scope)"
                                       " WHERE state NOT IN ('settled', 'resolved_no_buy')"], "or1")


def test_probe_catches_behavior_even_if_ddl_text_were_spoofed(tmp_path):
    from engine.execution.executor import probe_intent_schema
    path = str(tmp_path / "p.db")
    c = connect(path)
    c.execute("DROP INDEX active_intents_per_scope")
    c.execute("CREATE UNIQUE INDEX active_intents_per_scope ON order_intents (scope)"
              " WHERE state NOT IN ('settled', 'resolved_no_buy')")
    c.commit()
    ic = open_intent_conn(path)
    with pytest.raises(RuntimeError):
        probe_intent_schema(ic)
    assert count(c, "SELECT count(*) FROM order_intents") == 0  # tudo revertido
    good = connect(str(tmp_path / "g.db"))
    probe_intent_schema(open_intent_conn(str(tmp_path / "g.db")))
    assert count(good, "SELECT count(*) FROM order_intents") == 0


def test_schema_intents_sql_matches_executor_ddl(tmp_path):
    import pathlib
    import engine.storage.db as dbmod
    from engine.execution.executor import (INTENT_INDEX_SQL, INTENT_TABLE_SQL,
                                           _norm_sql)
    sql = _norm_sql((pathlib.Path(dbmod.__file__).with_name("schema_intents.sql")).read_text(encoding="utf-8"))
    assert _norm_sql(INTENT_TABLE_SQL) + ";" in sql
    assert _norm_sql(INTENT_INDEX_SQL) + ";" in sql
