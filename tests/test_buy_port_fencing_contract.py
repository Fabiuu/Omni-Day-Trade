"""CONTRATO de fencing com backends FAKE (offline). Prova o desenho: o backend confere o fence SOB a exclusao do owner no
ULTIMO ponto de escrita (sem await entre conferencia e write). NAO e socket real, NAO e owner autenticado, NAO adota
nada. NaiveBackend mostra que checar antes de um await interno NAO fecha a corrida."""
import asyncio
import sqlite3

import pytest

from engine.execution.buy_port import (_CAP, AmbiguousBuy, Fence, Reservation, FenceViolation, OfflineTransport, PortBlocked, SessionOwner,
                                       offline_port)
from engine.execution.buy_latch import install_latch
from engine.execution.executor import install_intent_schema
from test_buy_port_offline import AUTH, MAN, REQ, Stop, binding, provider_for, run, states


def rsv(s, key="k", pid="p1", price=1.0):
    return Reservation(_CAP, s.snapshot(), key, pid, price)


class FencedBackend(OfflineTransport):
    """write_buy: await interno (fila/reconnect simulados) e DEPOIS, sob exclusion(), confere o fence e escreve de forma sincrona."""
    def __init__(self, owner, stop):
        self.owner, self.stop, self.writes, self.internal = owner, stop, 0, None

    async def proposal(self, params):
        return {"proposal": {"id": "p1", "ask_price": 1.0}}

    async def portfolio(self):
        return {"portfolio": {"contracts": []}}

    async def write_buy(self, fence, pid, price):
        if self.internal:
            await self.internal()                       # fila aguardando escrita / autoreconnect
        with self.owner.exclusion():
            self.owner.authorize_write(fence, self.stop, pid, price)    # ultimo ponto: sem await ate o write
            self.writes += 1                                  # "socket.write"
        return {"buy": {"contract_id": 777}}


class NaiveBackend(FencedBackend):
    """ERRADO de proposito: confere ANTES do await interno e escreve depois."""
    async def write_buy(self, fence, pid, price):
        with self.owner.exclusion():
            self.owner.authorize_write(fence, self.stop, pid, price)
        if self.internal:
            await self.internal()
        self.writes += 1
        return {"buy": {"contract_id": 777}}


def mk(tmp_path, backend_cls=FencedBackend, name="f.db"):
    db = str(tmp_path / name)
    c = sqlite3.connect(db)
    install_intent_schema(c)
    install_latch(c, "db-abc")
    c.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, payload TEXT)")
    c.execute("CREATE TABLE buyport_manifest (db_identity TEXT, cut_epoch INTEGER, schema_version TEXT)")
    c.execute("INSERT INTO buyport_manifest VALUES('db-abc', 1762630759, 'f16')")
    c.commit()
    s, st = SessionOwner(), Stop()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    b = backend_cls(s, st)
    port = offline_port(require_fenced=False, session=s, transport=b, stop=st, intent_db_path=db, db_manifest_provider=provider_for(db))
    return port, s, b, st, c


def test_caminho_feliz_um_write_com_fence_conferido(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    assert run(port.buy(REQ))["contract_id"] == 777 and b.writes == 1 and states(c) == ["bought"]


@pytest.mark.parametrize("acao", ["invalidate", "stop", "reconnect_nova_sessao"])
def test_await_interno_com_invalidacao_ou_stop_zero_write(tmp_path, acao):
    port, s, b, st, c = mk(tmp_path)
    async def internal():
        if acao == "stop":
            st.stopped = True
        elif acao == "invalidate":
            s.invalidate()
        else:                                           # reconnect: nova sessao com a PROXIMA geracao
            s.invalidate()
            s.open(AUTH, binding=binding(gen=3), expected_currency="USD", db_manifest=MAN)
    b.internal = internal
    with pytest.raises(AmbiguousBuy):                    # entrou no transporte: o desfecho e ambiguo para a porta
        run(port.buy(REQ))
    assert b.writes == 0                                 # mas o backend NAO escreveu
    assert states(c) == ["unknown"]                      # intent ativa: nada de retry


def test_backend_ingenuo_mostra_que_checar_antes_do_await_nao_fecha(tmp_path):
    port, s, b, st, c = mk(tmp_path, NaiveBackend)
    b.internal = lambda: _async(s.invalidate)
    run(port.buy(REQ))
    assert b.writes == 1                                  # escreveu mesmo apos invalidate: prova a corrida do wrapper isolado


async def _async(fn):
    fn()


def test_fila_aguardando_escrita_duas_compras_so_uma_autoridade(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    async def internal():
        await asyncio.sleep(0.01)
    b.internal = internal
    async def go():
        return await asyncio.gather(port.buy(REQ), port.buy(dict(REQ, decision_id=8)), return_exceptions=True)
    r = run(go())
    assert b.writes == 1 and sum(isinstance(x, dict) for x in r) == 1


def test_fence_uso_unico_e_nao_forjavel(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    f = s.issue_fence(rsv(s, "k1"))
    with s.exclusion():
        s.authorize_write(f, st, "p1", 1.0)
        with pytest.raises(FenceViolation) as e:
            s.authorize_write(f, st, "p1", 1.0)
    assert str(e.value) == "fence_already_used"
    with pytest.raises(FenceViolation):
        Fence(object(), s._token, s.snapshot(), "k", ("p1", 1.0))                     # sem capacidade interna
    with pytest.raises(FenceViolation):
        f.generation = 99                                                # imutavel
    with s.exclusion():
        with pytest.raises(FenceViolation):
            s.authorize_write({"generation": 1}, st, "p1", 1.0)                     # dict nao e fence


def test_duas_sessoes_com_o_mesmo_numero_de_geracao_nao_se_confundem(tmp_path):
    _, s1, _, st1, _ = mk(tmp_path, name="a.db")
    _, s2, _, st2, _ = mk(tmp_path, name="b.db")
    assert s1.snapshot().generation == s2.snapshot().generation == 1
    f1 = s1.issue_fence(rsv(s1, "k"))
    with s2.exclusion():
        with pytest.raises(FenceViolation) as e:
            s2.authorize_write(f1, st2, "p1", 1.0)
    assert str(e.value) == "fence_not_current"                           # owner por identidade, nao por numero


def test_fence_antigo_nao_vale_na_sessao_nova(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    old = s.issue_fence(rsv(s, "k"))
    s.invalidate()
    s.open(AUTH, binding=binding(gen=3), expected_currency="USD", db_manifest=MAN)
    with s.exclusion():
        with pytest.raises(FenceViolation):
            s.authorize_write(old, st, "p1", 1.0)
    new = s.issue_fence(rsv(s, "k"))   # reserva NOVA da sessao nova (a antiga e recusada: ver teste de reserva)
    with s.exclusion():
        s.authorize_write(new, st, "p1", 1.0)                                       # uso unico zera na sessao nova, fence novo vale


def test_stop_invalida_autoridade_de_envio(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    f = s.issue_fence(rsv(s, "k"))
    st.stopped = True
    with s.exclusion():
        with pytest.raises(FenceViolation) as e:
            s.authorize_write(f, st, "p1", 1.0)
    assert str(e.value) == "stopped"
    port._stop, st.stopped = object(), False
    f2 = s.issue_fence(rsv(s, "k2"))
    with s.exclusion():
        with pytest.raises(FenceViolation):
            s.authorize_write(f2, object(), "p1", 1.0)                              # stop ilegivel = fail-closed


def test_fence_valido_nao_escreve_outra_proposta_ou_preco(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    f = s.issue_fence(rsv(s, "k"))
    with s.exclusion():
        with pytest.raises(FenceViolation) as e:
            s.authorize_write(f, st, "p2", 1.0)
        assert str(e.value) == "envelope_mismatch"
        with pytest.raises(FenceViolation):
            s.authorize_write(f, st, "p1", 1.01)
        s.authorize_write(f, st, "p1", 1.0)                      # envelope exato passa uma vez


def test_fence_so_a_partir_de_reserva_da_propria_sessao_uma_vez(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    for bad in ("k", {"key": "k"}, None, object()):
        with pytest.raises(FenceViolation) as e:
            s.issue_fence(bad)
        assert str(e.value) == "reservation_required"
    with pytest.raises(TypeError):
        s.issue_fence("k", "p1", 1.0)                                            # assinatura antiga nao existe mais
    with pytest.raises(FenceViolation):
        Reservation(object(), s.snapshot(), "k", "p1", 1.0)                      # sem capacidade interna
    r = rsv(s)
    s.issue_fence(r)
    with pytest.raises(FenceViolation) as e:
        s.issue_fence(r)                                                         # reserva usada uma vez
    assert str(e.value) == "reservation_already_issued"
    with pytest.raises(FenceViolation):
        r.price = 9.0                                                            # imutavel


def test_reserva_de_sessao_antiga_ou_de_outro_owner_e_recusada(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    old = rsv(s)
    s.invalidate()
    s.open(AUTH, binding=binding(gen=3), expected_currency="USD", db_manifest=MAN)
    with pytest.raises(FenceViolation) as e:
        s.issue_fence(old)
    assert str(e.value) == "reservation_not_current"
    _, s2, _, _, _ = mk(tmp_path, name="o.db")
    with pytest.raises(FenceViolation) as e:
        s2.issue_fence(rsv(s))                                                   # reserva de outro owner
    assert str(e.value) == "reservation_not_current"


def test_porta_nao_emite_fence_se_a_intent_sumiu_ou_mudou_apos_a_reserva(tmp_path):
    port, s, b, st, c = mk(tmp_path)
    async def internal():
        pass
    orig = port._begin_send
    def sabotage(res):
        d = sqlite3.connect(str(tmp_path / "f.db")); d.execute("DELETE FROM order_intents"); d.commit()
        return orig(res)
    port._begin_send = sabotage
    with pytest.raises(PortBlocked) as e:
        run(port.buy(REQ))
    assert e.value.reason == "reservation_not_live" and b.writes == 0
