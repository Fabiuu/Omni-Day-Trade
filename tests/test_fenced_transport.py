"""FencedTransport (delta 54, OFFLINE, BUY desabilitado): conferencia do fence + write sincrono na BASE, sem await entre eles.
Nao e transporte real, nao e autenticacao (codigo no processo pode contornar), nao liga nada ao Executor."""
import asyncio
import sqlite3

import pytest

from engine.execution.buy_latch import install_latch
from engine.execution.buy_port import (_CAP, AmbiguousBuy, FenceViolation, FencedTransport, OfflineTransport, PortBlocked,
                                       Reservation, SessionOwner, offline_port)
from engine.execution.executor import install_intent_schema
from test_buy_port_offline import AUTH, MAN, REQ, Stop, binding, provider_for, run, states


class FT(FencedTransport):
    def __init__(self):
        self.raw, self.before = 0, None

    async def proposal(self, params):
        return {"proposal": {"id": "p1", "ask_price": 1.0}}

    async def portfolio(self):
        return {"portfolio": {"contracts": []}}

    async def _before_write(self):
        if self.before:
            await self.before()

    def _raw_write(self, pid, price):
        self.raw += 1
        return {"buy": {"contract_id": 901}}


def mk(tmp_path, name="ft.db"):
    db = str(tmp_path / name)
    c = sqlite3.connect(db)
    install_intent_schema(c)
    install_latch(c, "db-abc")
    c.execute("CREATE TABLE IF NOT EXISTS buyport_manifest (db_identity TEXT, cut_epoch INTEGER, schema_version TEXT)")
    c.execute("INSERT INTO buyport_manifest VALUES ('db-abc', 1762630759, 'f16')")
    c.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, payload TEXT)")
    c.commit()
    s, st, t = SessionOwner(), Stop(), FT()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    port = offline_port(session=s, transport=t, stop=st, intent_db_path=db, db_manifest_provider=provider_for(db))
    return port, s, t, st, c


def test_definicao_da_classe_recusa_sobrescrever_write_buy_ou_raw_write_async():
    with pytest.raises(TypeError):
        class A(FencedTransport):
            async def write_buy(self, fence, pid, price):
                return {}
    with pytest.raises(TypeError):
        class B(FencedTransport):
            async def _raw_write(self, pid, price):
                return {}


def test_offline_port_exige_backend_com_fence_por_padrao_e_o_optout_e_explicito(tmp_path):
    class Plain(OfflineTransport):
        pass
    s = SessionOwner()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    db = str(tmp_path / "x.db")
    sqlite3.connect(db).close()
    with pytest.raises(TypeError):
        offline_port(session=s, transport=Plain(), stop=Stop(), intent_db_path=db, db_manifest_provider=lambda: {})


def test_fluxo_normal_um_write_fence_consumido(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    assert run(port.buy(REQ))["contract_id"] == 901 and t.raw == 1 and states(c) == ["bought"]


def test_transporte_nao_ligado_ou_ligado_a_outro_owner_nao_escreve(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    free = FT()
    f = s.issue_fence(Reservation(_CAP, s.snapshot(), "k", "p1", 1.0))
    with pytest.raises(FenceViolation) as e:
        run(free.write_buy(f, "p1", 1.0))
    assert str(e.value) == "transport_not_bound" and free.raw == 0
    with pytest.raises(FenceViolation):
        t.bind(SessionOwner(), Stop())                                   # nao rebinda para outro owner
    assert t.raw == 0


def test_fila_interna_com_invalidacao_de_sessao_antes_da_conferencia_nao_escreve(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    async def before():
        s.invalidate()                                                   # reconnect/troca durante a fila
    t.before = before
    with pytest.raises(AmbiguousBuy):
        run(port.buy(REQ))
    assert t.raw == 0 and states(c) == ["unknown"]                       # entrou no transporte: ambiguo, sem retry


@pytest.mark.parametrize("what", ["stop", "envelope", "reuso"])
def test_fence_invalido_nunca_chega_ao_raw_write(tmp_path, what):
    port, s, t, st, c = mk(tmp_path)
    f = s.issue_fence(Reservation(_CAP, s.snapshot(), "k", "p1", 1.0))
    if what == "stop":
        st.stopped = True
        args = (f, "p1", 1.0)
    elif what == "envelope":
        args = (f, "p2", 1.0)
    else:
        run(t.write_buy(f, "p1", 1.0))
        args = (f, "p1", 1.0)
    before = t.raw
    with pytest.raises(FenceViolation):
        run(t.write_buy(*args))
    assert t.raw == before


def test_raw_write_desabilitado_por_padrao_na_base(tmp_path):
    s = SessionOwner()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    class Base(FencedTransport):
        pass
    b = Base(); b.bind(s, Stop())
    f = s.issue_fence(Reservation(_CAP, s.snapshot(), "k", "p1", 1.0))
    with pytest.raises(FenceViolation) as e:
        run(b.write_buy(f, "p1", 1.0))
    assert str(e.value) == "raw_write_disabled"


def test_bind_rejeita_mesmo_owner_com_outro_stop_e_o_guarda_nao_e_trocado(tmp_path):
    port, s, t, st, c = mk(tmp_path)
    t.bind(s, st)                                                        # idempotente com o MESMO owner e o MESMO stop
    other = Stop()
    with pytest.raises(FenceViolation) as e:
        t.bind(s, other)
    assert str(e.value) == "transport_already_bound" and t._stop is st
    st.stopped = True                                                    # o guarda original segue valendo
    f = s.issue_fence(Reservation(_CAP, s.snapshot(), "k", "p1", 1.0))
    with pytest.raises(FenceViolation) as e:
        run(t.write_buy(f, "p1", 1.0))
    assert str(e.value) == "stopped" and t.raw == 0


def test_CARACTERIZACAO_raw_write_que_so_enfileira_passa_pelo_fence_e_o_envio_posterior_nao_e_coberto(tmp_path):
    """LIMITE: enqueue != write. A conferencia ocorre no enqueue; invalidar depois NAO cancela o 'envio' posterior."""
    s, st = SessionOwner(), Stop()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    queue, sent = [], []

    class Enq(FencedTransport):
        def _raw_write(self, pid, price):
            queue.append((pid, price))                                    # so enfileira; outra task enviaria depois
            return {"buy": {"contract_id": 902}}

    t = Enq(); t.bind(s, st)
    f = s.issue_fence(Reservation(_CAP, s.snapshot(), "k", "p1", 1.0))
    assert run(t.write_buy(f, "p1", 1.0))["buy"]["contract_id"] == 902
    s.invalidate()                                                        # sessao some DEPOIS do enqueue
    while queue:
        sent.append(queue.pop(0))                                         # o "despacho" tardio acontece mesmo assim
    assert sent == [("p1", 1.0)]
