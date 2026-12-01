"""PROPOSTA (lote 1.2-1.4): SessionOwner.open_from_client. OFFLINE: servidor FAKE em 127.0.0.1, sem broker, sem rede, sem
token real. Prova predicados locais; NAO autentica o broker, NAO cobre mudanca de DB/cut/schema, NAO impede janela de efeito."""
import asyncio
import json
import threading

import pytest
import websockets

from engine.data.deriv_client import DerivClient
from engine.execution.buy_port import PortBlocked, SessionOwner
from test_buy_port_offline import MAN, binding

SRV = {"loginid": "VRTC1234", "currency": "USD"}


class Stop:
    stopped = False


class _WS:                                  # ws cujo close() fica pendurado (simula close em andamento)
    def __init__(self, real):
        self._real, self.release = real, asyncio.Event()

    def __getattr__(self, n):
        return getattr(self._real, n)

    async def close(self, *a, **k):
        await self.release.wait()
        return await self._real.close(*a, **k)


def with_client(fn):
    def runner():
        async def go():
            state = {"conns": []}

            async def handler(ws):
                state["conns"].append(ws)
                try:
                    async for raw in ws:
                        req = json.loads(raw)
                        msg = {"req_id": req.get("req_id")}
                        if "authorize" in req:
                            msg["authorize"] = {"is_virtual": 1, **SRV}
                        await ws.send(json.dumps(msg))
                except websockets.ConnectionClosed:
                    pass
            srv = await websockets.serve(handler, "127.0.0.1", 0)
            urls = f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
            clients = []

            async def mkc(auth=True):
                c = DerivClient(urls, 1, "tok")
                clients.append(c)
                if auth is not None:
                    await c.connect()
                    if auth:
                        await c.authorize()
                return c
            try:
                await fn(mkc, state)
            finally:
                for c in clients:
                    await c.close()
                srv.close()
                await srv.wait_closed()
        asyncio.run(go())
    runner.__name__ = fn.__name__
    return runner


def opn(s, c, stop=None, **kw):
    return s.open_from_client(c, binding=kw.pop("binding", binding(s._gen + 1)), expected_currency=kw.pop("cur", "USD"),
                              db_manifest=MAN, stop=stop if stop is not None else Stop())


def assert_no_session(s):
    assert s.snapshot() is None and s._client is None


@with_client
async def test_feliz_snapshot_com_link_e_sem_client_exposto(mkc, st):
    s, c = SessionOwner(), await mkc()
    gen = opn(s, c)
    sn = s.snapshot()
    assert gen == 1 and sn is not None and (sn.link_epoch, sn.link_gen) == (c.epoch, c._conn_gen)
    assert "client" not in type(sn).__dataclass_fields__ and "VRTC1234" not in repr(sn)
    assert s.snapshot() == sn                                              # estavel enquanto nada muda


@with_client
async def test_B1_client_nao_pronto_recusa_sem_sessao(mkc, st):
    s = SessionOwner()
    c0 = await mkc(auth=None)                                              # nunca conectou
    with pytest.raises(PortBlocked):
        opn(s, c0)
    assert_no_session(s)
    c1 = await mkc(auth=False)                                             # conectado, sem authorize
    with pytest.raises(PortBlocked):
        opn(s, c1)
    assert_no_session(s)
    for attr, val in (("_dirty", True), ("_closing", True), ("_cleanup_pending", {7})):
        c = await mkc()
        setattr(c, attr, val)                                              # dirty / closing / cleanup_pending
        with pytest.raises(PortBlocked):
            opn(s, c)
        assert_no_session(s)


@with_client
async def test_B1b_is_virtual_do_auth_do_client_estrito(mkc, st):
    for bad in ("__absent__", True, 1.0, "1", 0, None):
        s, c = SessionOwner(), await mkc()
        if bad == "__absent__":
            del c._auth["is_virtual"]
        else:
            c._auth["is_virtual"] = bad
        with pytest.raises(PortBlocked):
            opn(s, c)
        assert_no_session(s)


@with_client
async def test_B2_conta_ou_moeda_diferente_do_binding_recusa(mkc, st):
    s, c = SessionOwner(), await mkc()
    with pytest.raises(PortBlocked):
        opn(s, c, binding=binding(1, broker_account_id="VRTC9999"))
    with pytest.raises(PortBlocked):
        opn(s, c, cur="EUR")
    with pytest.raises(PortBlocked):
        opn(s, c, binding=binding(1, currency="EUR"))
    with pytest.raises(PortBlocked):
        opn(s, c, binding=binding(5))                                      # geracao do binding != interna
    assert_no_session(s)


@with_client
async def test_B3_eof_e_reader_finalizado_revogam_sem_callback(mkc, st):
    s, c = SessionOwner(), await mkc()
    opn(s, c)
    assert s.snapshot() is not None
    await st["conns"][-1].close()                                          # servidor fecha: EOF
    for _ in range(100):
        if c._reader.done():
            break
        await asyncio.sleep(0.02)
    assert c._reader.done()
    assert s.snapshot() is None                                            # sem nenhum callback
    assert s.snapshot() is None and s._client is None                      # one-way


@with_client
async def test_B4_transicao_closing_e_reconnect_revogam_one_way(mkc, st):
    s, c = SessionOwner(), await mkc()
    opn(s, c)
    await c.connect()                                                      # transicao
    assert s.snapshot() is None
    await c.authorize()                                                    # voltou a ficar ready: sessao antiga NAO ressuscita
    assert c.readiness_state()["ready"] is True and s.snapshot() is None
    opn(s, c)                                                              # nova abertura explicita: uid novo
    uid_before = s._snap.session_uid
    ws, reader = c._conns[c._conn_gen]
    w = _WS(ws)
    c._conns[c._conn_gen] = (w, reader)
    closing = asyncio.ensure_future(c.close())
    await asyncio.sleep(0)
    for _ in range(50):
        if c._closing:
            break
        await asyncio.sleep(0.01)
    assert c._closing and s.snapshot() is None                             # DURANTE o closing
    w.release.set()
    await closing
    assert s.snapshot() is None and uid_before


@with_client
async def test_B5_stop_recusa_abre_e_reabre_e_revoga_sem_autorearm(mkc, st):
    s, c = SessionOwner(), await mkc()
    stop = Stop()
    stop.stopped = True
    with pytest.raises(PortBlocked):
        opn(s, c, stop=stop)                                               # abertura com STOP setado
    for bad in (None, 1, "x"):
        stop.stopped = bad
        with pytest.raises(PortBlocked):
            opn(s, c, stop=stop)                                           # STOP nao explicitamente False
    with pytest.raises(PortBlocked):
        opn(s, c, stop=object())                                           # sem atributo stopped
    stop.stopped = False
    opn(s, c, stop=stop)
    uid1 = s._snap.session_uid
    stop.stopped = True                                                    # STOP pelo fluxo externo
    assert s.snapshot() is None and stop.stopped is True                   # owner nunca limpa STOP
    with pytest.raises(PortBlocked):
        opn(s, c, stop=stop)                                               # reabertura com STOP setado recusada
    assert stop.stopped is True
    assert_no_session(s)
    stop.stopped = False                                                   # liberado POR FLUXO EXTERNO (simulado)
    opn(s, c, stop=stop)
    assert s._snap.session_uid != uid1


@with_client
async def test_B6_conta_ou_moeda_do_auth_vivo_mudou_revoga(mkc, st):
    for field, new in (("loginid", "VRTC9999"), ("currency", "EUR")):
        s, c = SessionOwner(), await mkc()
        opn(s, c)
        c._auth[field] = new                                               # fixture direta; epoch/gen inalterados
        assert s.snapshot() is None and s._client is None


@with_client
async def test_B7_troca_com_sessao_ativa_recusada_e_apos_invalidate_uid_novo(mkc, st):
    s, ca, cb = SessionOwner(), await mkc(), await mkc()
    opn(s, ca)
    sn = s.snapshot()
    with pytest.raises(PortBlocked) as e:
        opn(s, cb)                                                         # outro client
    assert e.value.reason == "session_active" and s.snapshot() == sn       # sessao A intacta
    with pytest.raises(PortBlocked):
        opn(s, ca)                                                         # mesmo client tambem recusado
    assert s.snapshot() == sn
    s.invalidate()
    assert s.snapshot() is None
    opn(s, cb)
    assert s.snapshot() is not None and s._snap.session_uid != sn.session_uid


@with_client
async def test_B8_excecao_de_getter_ou_validacao_nao_publica_sessao_e_cancelled_repropaga(mkc, st):
    s, c = SessionOwner(), await mkc()
    from unittest import mock
    with mock.patch.object(DerivClient, "readiness_state", lambda self: (_ for _ in ()).throw(RuntimeError("x"))):
        with pytest.raises(PortBlocked) as e:
            opn(s, c)
    assert e.value.reason == "session_not_verified"
    assert_no_session(s)
    with mock.patch.object(DerivClient, "readiness_state", lambda self: (_ for _ in ()).throw(asyncio.CancelledError())):
        with pytest.raises(asyncio.CancelledError):                        # repropaga, sem sessao parcial
            opn(s, c)
    assert_no_session(s)
    with pytest.raises(PortBlocked):
        opn(s, c, binding=binding(s._gen + 1, db_identity="outro"))        # falha de validacao depois dos getters
    assert_no_session(s)
    opn(s, c)                                                              # estado volta a permitir abertura limpa
    assert s.snapshot() is not None


@with_client
async def test_subclasse_e_tipo_alheio_recusados(mkc, st):
    class Sub(DerivClient):
        def lifecycle_clean_state(self):
            raise RuntimeError("override called")                          # override aninhado NAO pode ser executado
    s = SessionOwner()
    c = await mkc()
    sub = Sub(c.ws_url, 1, "tok")
    with pytest.raises(PortBlocked) as e:
        opn(s, sub)
    assert e.value.reason == "client_invalid"
    with pytest.raises(PortBlocked) as e:
        opn(s, object())
    assert e.value.reason == "client_invalid"
    assert_no_session(s)


@with_client
async def test_leitura_viva_com_cancelled_error_revoga_one_way_em_snapshot_fence_e_authorize(mkc, st):
    from unittest import mock
    real = DerivClient.readiness_state
    boom = lambda self: (_ for _ in ()).throw(asyncio.CancelledError())  # noqa: E731
    for call in (lambda s: s.snapshot(), lambda s: s.issue_fence(object()),
                 lambda s: s.authorize_write(object(), Stop(), "p", 1.0)):
        s, c = SessionOwner(), await mkc()
        opn(s, c)
        with mock.patch.object(DerivClient, "readiness_state", boom):
            with pytest.raises(asyncio.CancelledError):
                call(s)
        assert DerivClient.readiness_state is real                         # getter restaurado
        assert s.snapshot() is None and s._client is None                  # NAO ressuscita
    s, c = SessionOwner(), await mkc()
    opn(s, c)
    with mock.patch.object(DerivClient, "readiness_state", lambda self: (_ for _ in ()).throw(RuntimeError("x"))):
        assert s.snapshot() is None                                        # Exception: revoga e devolve None
    assert s.snapshot() is None


@with_client
async def test_loop_ausente_ou_alheio_recusado_e_leitura_fora_do_loop_revoga(mkc, st):
    s, c = SessionOwner(), await mkc()
    out = {}

    def no_loop():                                                         # thread SEM loop
        try:
            opn(s, c)
        except PortBlocked as e:
            out["open"] = e.reason
    t = threading.Thread(target=no_loop)
    t.start()
    t.join()
    assert out["open"] == "no_running_loop"

    def other_loop():                                                      # thread com OUTRO loop, client de outro loop
        async def inner():
            try:
                opn(s, c)
            except PortBlocked as e:
                out["alheio"] = e.reason
        asyncio.run(inner())
    t = threading.Thread(target=other_loop)
    t.start()
    t.join()
    assert out["alheio"] == "loop_alheio"
    assert_no_session(s)
    opn(s, c)
    assert s.snapshot() is not None
    res = {}

    def read_outside():
        res["sn"] = s.snapshot()                                           # fora de qualquer loop
    t = threading.Thread(target=read_outside)
    t.start()
    t.join()
    assert res["sn"] is None and s._client is None                         # revoga (one-way)
    assert s.snapshot() is None


@with_client
async def test_session_active_revalida_antes_de_recusar_e_preserva_a_anterior(mkc, st):
    s, ca, cb = SessionOwner(), await mkc(), await mkc()
    opn(s, ca)
    sn = s.snapshot()
    with pytest.raises(PortBlocked) as e:
        opn(s, cb)
    assert e.value.reason == "session_active" and s.snapshot() == sn       # viva: preservada
    await ca.connect()                                                     # A muda (sessao agora morta, ainda nao lida)
    await ca.authorize()
    opn(s, cb, binding=binding(s._gen + 2))                                # revalida antes de recusar (revoga A: gen+1): morta => permite
    assert s.snapshot() is not None and s._snap.session_uid != sn.session_uid


@with_client
async def test_B4b_reconnect_e_reauthorize_sem_snapshot_no_meio_nao_ressuscita(mkc, st):
    """Sem nenhum snapshot() entre a transicao e o novo authorize: o client volta a ficar ready, e so a comparacao
    epoch/gen do link impede que a sessao antiga valha."""
    s, c = SessionOwner(), await mkc()
    opn(s, c)
    await c.connect()
    await c.authorize()
    assert c.readiness_state()["ready"] is True
    assert s.snapshot() is None


@with_client
async def test_is_virtual_revalidado_na_abertura_mesmo_se_auth_state_devolvesse_dict_ruim(mkc, st):
    from unittest import mock
    s, c = SessionOwner(), await mkc()
    good = DerivClient.auth_state(c)
    for bad in (True, 1.0, "1", 0, None, "__absent__"):
        a = {k: v for k, v in good.items() if k != "is_virtual"}
        if bad != "__absent__":
            a["is_virtual"] = bad
        with mock.patch.object(DerivClient, "auth_state", lambda self, a=a: a):
            with pytest.raises(PortBlocked):
                opn(s, c)
        assert_no_session(s)
