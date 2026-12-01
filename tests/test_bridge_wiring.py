"""Fiação PC da ponte (integração F2/F6): latch durável com db_path fixo,
recusa de ":memory:", executor protegido pelo GuardedExecutor."""
import asyncio

import pytest

from engine.bridge import contract, wiring
from engine.bridge.integration import EntriesBlocked

KEY = b"k" * 32
OWNER, DEVICE = "o dono", "pc"
NOW = 1_700_000_000


def build(tmp_path, **kw):
    kw.setdefault("clock", lambda: NOW)
    return wiring.build_pc_side(KEY, owner=OWNER, device=DEVICE,
                                db_path=tmp_path / "gate.db", **kw)


def stop_cmd(nonce="n1"):
    return contract.make_command("STOP_ALL", {}, KEY, owner=OWNER,
                                 device=DEVICE, expected_version=0,
                                 nonce=nonce, now=NOW)


class FakeExecutor:
    def __init__(self):
        self.calls = []

    async def execute(self, decision):
        self.calls.append(("execute", decision))
        return {"order": 1}

    async def wait_result(self, order):
        return {"result": "ok"}

    async def recover_open_orders(self):
        return []


def test_db_fixo_ao_lado_do_banco_principal():
    p = wiring.fixed_gate_db_path("data/robo.db")
    assert p.name == wiring.GATE_DB_NAME
    assert p.parent.name == "data"


def test_recusa_memory_e_vazio(tmp_path):
    with pytest.raises(ValueError):
        wiring.build_pc_side(KEY, owner=OWNER, device=DEVICE,
                             db_path=":memory:", executor=FakeExecutor())
    with pytest.raises(ValueError):
        wiring.build_pc_side(KEY, owner=OWNER, device=DEVICE,
                             db_path="", executor=FakeExecutor())


def test_latch_sobrevive_a_reinicio_com_db_fixo(tmp_path):
    primeiro = build(tmp_path, executor=FakeExecutor())
    r = primeiro["gate"].handle(stop_cmd())
    assert r["state"] == "executed", r
    assert primeiro["latch"].stopped is True
    # "reinício": objetos novos sobre o mesmo db_path fixo
    segundo = build(tmp_path, executor=FakeExecutor())
    assert segundo["latch"].stopped is True


def test_sem_transporte_link_obsoleto_bloqueia_entrada(tmp_path):
    ex = FakeExecutor()
    b = build(tmp_path, executor=ex)
    assert b["poll"] is None
    with pytest.raises(EntriesBlocked):
        asyncio.run(b["executor"].execute({"direction": "call"}))
    assert ex.calls == []
    # contratos abertos nunca são cancelados: passam direto
    assert asyncio.run(b["executor"].wait_result({"order": 1})) == {"result": "ok"}
    assert asyncio.run(b["executor"].recover_open_orders()) == []


def test_link_fresco_libera_e_stop_all_rebloqueia(tmp_path):
    ex = FakeExecutor()
    b = build(tmp_path, executor=ex, transport=object())
    assert b["poll"] is not None
    b["poll"].last_beat_at = float(NOW)  # batida fresca
    assert asyncio.run(b["executor"].execute({"direction": "call"})) == {"order": 1}
    assert ex.calls == [("execute", {"direction": "call"})]
    r = b["gate"].handle(stop_cmd(nonce="n2"))
    assert r["state"] == "executed", r
    with pytest.raises(EntriesBlocked):
        asyncio.run(b["executor"].execute({"direction": "put"}))
    assert len(ex.calls) == 1
