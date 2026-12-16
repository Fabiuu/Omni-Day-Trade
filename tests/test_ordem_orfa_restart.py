"""Ordem orfa no restart: compra enviada sem registro completo ou
liquidacao orfa nunca libera ordem nova nem duplica contrato.

Offline/sintetico: broker de fixture, nenhum buy real, nenhuma rede.
Cobre as guardas de startup_read/buy_port ja provadas nos seus arquivos
pelo lado que faltava: resposta do buy malformada, cancelamento durante
o buy, portfolio com contrato sem registro local e reconciliador sem
evidencia de intents."""
import asyncio
import sqlite3
import sys

import pytest

sys.path.insert(0, "tests")
from test_executor_intent import FakeBroker, connect, new_decision  # noqa: E402

from engine.application.composer import plan_recovery  # noqa: E402
from engine.data.deriv_client import DerivError  # noqa: E402
from engine.execution.executor import (Executor, SettlementConflict,  # noqa: E402
                                       UnresolvedIntent, open_intent_conn)
from engine.execution.order_reconcile import read_intents, reconcile_orders  # noqa: E402

NOW = 1_800_000_000
EXP = {"account_ref": "acc1", "environment": "demo"}


def run(coro):
    return asyncio.run(coro)


def make(tmp_path, broker):
    path = str(tmp_path / "t.db")
    conn = connect(path)
    dec = new_decision(conn, 1)
    ex = Executor(broker, conn, intent_conn=open_intent_conn(path, 200))
    return ex, dec, conn, path


def intent_row(conn):
    return tuple(conn.execute(
        "SELECT state, contract_id FROM order_intents").fetchone())


class BuyReplyBroker(FakeBroker):
    def __init__(self, reply):
        super().__init__("ok")
        self.reply = reply

    async def call(self, req):
        if "buy" in req:
            self.calls.append(req)
            self.accepted += 1
            return self.reply
        return await super().call(req)


@pytest.mark.parametrize("reply", [
    {"buy": {"contract_id": 4242, "start_time": NOW}},                     # sem buy_price
    {"buy": {"contract_id": 4242, "buy_price": 10.0}},                     # sem epoch
    {"buy": {"contract_id": 4242, "buy_price": float("nan"),
             "start_time": NOW}},
    {"buy": {"contract_id": 4242, "buy_price": 0, "start_time": NOW}},
    {"buy": {"contract_id": 4242, "buy_price": -1.0, "start_time": NOW}},
    {"buy": {"contract_id": 4242, "buy_price": 10.0, "start_time": 0,
             "purchase_time": True}},
])
def test_buy_malformado_com_cid_preserva_orfa_e_bloqueia(tmp_path, reply):
    broker = BuyReplyBroker(reply)
    ex, dec, conn, path = make(tmp_path, broker)
    with pytest.raises(DerivError):
        run(ex.execute(dec))
    # contrato possivelmente aceito fica rastreavel e ativo: nunca some,
    # nunca vira ordem inventada, nunca reenvia.
    assert intent_row(conn) == ("bought_unrecorded", 4242)
    assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
    assert len(broker.buys()) == 1
    plan = plan_recovery(path)
    assert plan["pending_blocks_purchases"] is True
    assert plan["items"][0]["has_contract_id"] is True
    dec2 = new_decision(conn, 2)
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec2))
    assert len(broker.buys()) == 1


@pytest.mark.parametrize("reply", [
    {"buy": {"contract_id": True, "buy_price": 10.0, "start_time": NOW}},
    {"buy": {"contract_id": "4242", "buy_price": 10.0, "start_time": NOW}},
    {"buy": {"buy_price": 10.0, "start_time": NOW}},
    {"buy": None},
    {},
    None,
])
def test_buy_malformado_sem_cid_valido_vira_unknown(tmp_path, reply):
    broker = BuyReplyBroker(reply)
    ex, dec, conn, _path = make(tmp_path, broker)
    with pytest.raises(DerivError):
        run(ex.execute(dec))
    assert intent_row(conn) == ("unknown", None)
    assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
    dec2 = new_decision(conn, 2)
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec2))
    assert len(broker.buys()) == 1


def test_cancelamento_durante_buy_vira_unknown_sem_recompra(tmp_path):
    class CancelBroker(FakeBroker):
        async def call(self, req):
            if "buy" in req:
                self.calls.append(req)
                raise asyncio.CancelledError()
            return await super().call(req)

    broker = CancelBroker("ok")
    ex, dec, conn, _path = make(tmp_path, broker)
    with pytest.raises(asyncio.CancelledError):
        run(ex.execute(dec))
    assert intent_row(conn) == ("unknown", None)
    # cancelado nao consulta portfolio nem reenvia
    assert not any("portfolio" in c for c in broker.calls)
    dec2 = new_decision(conn, 2)
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec2))
    assert len(broker.buys()) == 1


def test_resposta_com_cid_ja_registrado_nao_duplica_ordem(tmp_path):
    broker = FakeBroker("ok")  # responde contract_id 777
    ex, dec, conn, _path = make(tmp_path, broker)
    did = conn.execute("SELECT id FROM decisions").fetchone()[0]
    conn.execute("INSERT INTO orders (decision_id, contract_id, buy_price,"
                 " epoch_open, duration_s, status) VALUES (?, 777, 10.0, ?, 300, 'open')",
                 (did, NOW))
    conn.commit()
    with pytest.raises(SettlementConflict):
        run(ex.execute(dec))
    assert conn.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
    assert intent_row(conn) == ("unknown", None)


class PortfolioBroker(FakeBroker):
    def __init__(self, contracts):
        super().__init__("ok")
        self.contracts = contracts

    async def call(self, req):
        if "portfolio" in req:
            self.calls.append(req)
            return {"portfolio": {"contracts": self.contracts}}
        return await super().call(req)


def test_recover_recusa_orfa_aberta_no_broker_sem_registro(tmp_path):
    broker = PortfolioBroker([{"contract_id": 999}])
    ex, _dec, _conn, _path = make(tmp_path, broker)
    with pytest.raises(UnresolvedIntent):
        run(ex.recover_open_orders())
    assert broker.buys() == []


def test_recover_contrato_conhecido_bought_unrecorded_nao_inventa_ordem(tmp_path):
    broker = PortfolioBroker([{"contract_id": 555}])
    ex, dec, conn, _path = make(tmp_path, broker)
    did = conn.execute("SELECT id FROM decisions").fetchone()[0]
    conn.execute("INSERT INTO order_intents (idempotency_key, scope, decision_id,"
                 " proposal_id, ask_price, created_ms, state, contract_id)"
                 " VALUES ('k1', 'fixture', ?, 'p', 10.0, 1, 'bought_unrecorded', 555)",
                 (did,))
    conn.commit()
    # conhecido pela intent: nao levanta orfa, mas tambem nao fabrica Order;
    # a intent ativa segue bloqueando compra nova no escopo.
    assert run(ex.recover_open_orders()) == []
    with pytest.raises(UnresolvedIntent):
        run(ex.execute(dec))
    assert broker.buys() == []


@pytest.mark.parametrize("contracts", [
    [{"contract_id": 999}, {"contract_id": 999}],
    [{"contract_id": True}],
    [{"contract_id": 0}],
    ["junk"],
    None,
])
def test_recover_portfolio_malformado_ou_duplicado_recusa(tmp_path, contracts):
    broker = PortfolioBroker(contracts)
    ex, _dec, _conn, _path = make(tmp_path, broker)
    with pytest.raises(SettlementConflict):
        run(ex.recover_open_orders())


def _pf(*cs):
    return {"account_ref": "acc1", "environment": "demo", "as_of": NOW - 1,
            "complete": True, "contracts": list(cs)}


def _rec(db, p, intents):
    return reconcile_orders(db, p, now=NOW, expected_session=EXP,
                            db_intents=intents)


@pytest.mark.parametrize("state", ["intent", "unknown", "bought_unrecorded"])
def test_reconciliador_intent_nao_resolvida_bloqueia_mesmo_vazio(state):
    # liquidacao orfa: contrato sumiu do portfolio durante o restart e nao
    # ha linha em orders; sem resolver a intent, nada de safe.
    r = _rec([], _pf(), [{"state": state, "contract_id": 4242}])
    assert r["unresolved_intents"] == 1
    assert not r["reconciliation_consistent"]
    assert not r["safe_to_submit_new_order"]


def test_reconciliador_exige_evidencia_de_intents():
    with pytest.raises(TypeError):
        reconcile_orders([], _pf(), now=NOW, expected_session=EXP)
    r = _rec([], _pf(), None)
    assert "bad_db_intents" in r["input_errors"]
    assert not r["safe_to_submit_new_order"]


def test_reconciliador_bought_casado_consistente_mas_nao_safe():
    order = {"id": 1, "contract_id": 111, "buy_price": 10.0,
             "epoch_open": NOW - 10, "duration_s": 300, "status": "open"}
    contract = {"contract_id": 111, "buy_price": 10.0, "purchase_time": NOW - 10}
    r = _rec([order], _pf(contract), [{"state": "bought", "contract_id": 111}])
    assert r["reconciliation_consistent"] and not r["safe_to_submit_new_order"]
    r2 = _rec([], _pf(contract), [{"state": "bought", "contract_id": 111}])
    assert r2["bought_intent_without_open_order"] == [111]
    assert not r2["reconciliation_consistent"]


def test_reconciliador_settled_sem_ordem_e_forma_legitima():
    # boot-reconcile grava settled so na intent, sem linha em orders.
    r = _rec([], _pf(), [{"state": "settled", "contract_id": 111},
                         {"state": "resolved_no_buy", "contract_id": None}])
    assert r["reconciliation_consistent"] and r["safe_to_submit_new_order"]
    contract = {"contract_id": 111, "buy_price": 10.0, "purchase_time": NOW - 10}
    r2 = _rec([], _pf(contract), [{"state": "settled", "contract_id": 111}])
    assert r2["terminal_intent_open_at_broker"] == [111]
    assert not r2["reconciliation_consistent"]
    assert not r2["safe_to_submit_new_order"]


def test_reconciliador_intent_malformada_e_duplicada_bloqueia():
    r = _rec([], _pf(), [{"state": "resolved_no_buy", "contract_id": 111}])
    assert r["malformed_intent_rows"] == 1 and not r["safe_to_submit_new_order"]
    r = _rec([], _pf(), [{"state": "settled", "contract_id": None}])
    assert r["malformed_intent_rows"] == 1 and not r["safe_to_submit_new_order"]
    r = _rec([], _pf(), [{"state": "settled", "contract_id": 111},
                         {"state": "settled", "contract_id": 111}])
    assert r["duplicate_intent_contracts"] == [111]
    assert not r["reconciliation_consistent"]
    r = _rec([], _pf(), [{"state": "weird", "contract_id": None}, "junk"])
    assert r["malformed_intent_rows"] == 2 and not r["safe_to_submit_new_order"]


def test_read_intents_somente_leitura():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE order_intents (state TEXT, contract_id INT)")
    conn.execute("INSERT INTO order_intents VALUES ('unknown', NULL)")
    conn.commit()
    n = conn.total_changes
    rows = read_intents(conn)
    assert rows == [{"state": "unknown", "contract_id": None}]
    assert conn.total_changes == n
