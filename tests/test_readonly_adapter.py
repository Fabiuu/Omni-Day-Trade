"""Adapter RO offline: tipo sem buy, whitelist, revalidacao pos-await, estrutura. NAO autentica a fonte (transporte fake)."""
import asyncio

import pytest

from engine.execution.readonly_adapter import ReadOnlyAdapter, ReadRejected, ReadResult
from engine.execution.buy_port import SessionOwner
from test_buy_port_offline import AUTH, MAN, binding, run


class RT:
    def __init__(self):
        self.requests, self.resp, self.hook = [], {"portfolio": {"contracts": [{"contract_id": 5}]}}, None

    async def read(self, request):
        self.requests.append(request)
        if self.hook:
            await self.hook()
        return self.resp


def mk(**kw):
    s = SessionOwner()
    s.open(AUTH, binding=binding(), expected_currency="USD", db_manifest=MAN)
    t = RT()
    return ReadOnlyAdapter(session=s, transport=t, **kw), s, t


def test_tipo_sem_buy_e_requests_so_da_whitelist():
    a, s, t = mk()
    for name in ("buy", "proposal", "sell", "authorize", "call", "send", "write_buy", "forget"):
        assert not hasattr(a, name)
    r = run(a.read_portfolio())
    assert isinstance(r, ReadResult) and r.payload == (5,) and r.authority == "none" and r.absence_is_proof is False
    t.resp = {"proposal_open_contract": {"contract_id": 5, "status": "won", "profit": 0.9, "is_sold": True}}
    r = run(a.read_contract(5))
    assert r.payload == ((5, "won", 0.9, True),) and r.found is True
    for req in t.requests:
        assert not ({"buy", "proposal", "sell", "authorize", "forget"} & set(req))
    with pytest.raises(ReadRejected):
        run(a._read({"buy": "x", "portfolio": 1}))
    with pytest.raises(ReadRejected):
        run(a._read({"portfolio": 1, "proposal_open_contract": 1}))


def test_resultado_vinculado_a_conta_geracao_e_sem_ids_crus():
    a, s, t = mk()
    r = run(a.read_portfolio())
    sn = s.snapshot()
    assert (r.generation, r.account_hash, r.scope, r.currency) == (sn.generation, sn.account_hash, sn.scope, "USD")
    assert "acc-1" not in str(r) and "VRTC1234" not in str(r)
    with pytest.raises(Exception):
        r.authority = "buy"                                   # imutavel


def test_sessao_invalidada_durante_o_await_nao_entrega_evidencia():
    a, s, t = mk()
    async def hook():
        s.invalidate()
    t.hook = hook
    with pytest.raises(ReadRejected) as e:
        run(a.read_portfolio())
    assert e.value.reason == "session_changed"
    with pytest.raises(ReadRejected) as e:
        run(a.read_portfolio())                               # sem sessao: nem chega ao transporte
    assert e.value.reason == "no_session" and len(t.requests) == 1


@pytest.mark.parametrize("resp", [{}, {"portfolio": {}}, {"portfolio": {"contracts": [{"contract_id": "5"}]}},
                                  {"portfolio": {"contracts": [{"contract_id": 5}, {"contract_id": 5}]}},
                                  {"portfolio": {"contracts": [{"contract_id": True}]}}, None])
def test_estrutura_invalida_do_portfolio_rejeitada(resp):
    a, s, t = mk()
    t.resp = resp
    with pytest.raises(ReadRejected):
        run(a.read_portfolio())


@pytest.mark.parametrize("p", [{"contract_id": 6, "status": "won", "profit": 1, "is_sold": True},
                               {"contract_id": 5, "status": "xx", "profit": 1, "is_sold": True},
                               {"contract_id": 5, "status": "won", "profit": float("nan"), "is_sold": True},
                               {"contract_id": 5, "status": "won", "profit": True, "is_sold": True},
                               {"contract_id": 5, "status": "won", "profit": 1},
                               {"contract_id": 5, "status": "won", "profit": 1, "is_sold": 2},
                               {"contract_id": 5, "status": "won", "profit": 1, "is_sold": -1},
                               {"contract_id": 5, "status": "won", "profit": 1, "is_sold": "1"},
                               {"contract_id": 5, "status": "open", "profit": 1, "is_sold": True},
                               {"contract_id": 5, "status": "open", "profit": 1, "is_sold": 1},
                               False, 0, [], "", {}, None])
def test_contrato_invalido_divergente_ou_forma_de_ausencia_e_rejeitado(p):
    a, s, t = mk()
    t.resp = {"proposal_open_contract": p}
    with pytest.raises(ReadRejected):
        run(a.read_contract(5))                               # ausencia/forma desconhecida NAO vira found=False
    for bad in (0, -1, True, "5", None):
        with pytest.raises(ReadRejected):
            run(a.read_contract(bad))


def test_is_sold_int_exato_0_ou_1_e_open_nao_vendido_ok():
    a, s, t = mk()
    t.resp = {"proposal_open_contract": {"contract_id": 5, "status": "open", "profit": 0, "is_sold": 0}}
    assert run(a.read_contract(5)).payload == ((5, "open", 0.0, False),)
    t.resp = {"proposal_open_contract": {"contract_id": 5, "status": "sold", "profit": 1, "is_sold": 1}}
    assert run(a.read_contract(5)).payload[0][3] is True


@pytest.mark.parametrize("resp", [
    {"error": {"code": "InvalidToken"}, "portfolio": {"contracts": []}},
    {"error": None, "portfolio": {"contracts": []}},
    {"msg_type": "buy", "portfolio": {"contracts": []}},
    {"echo_req": {"buy": 1}, "portfolio": {"contracts": []}},
    [], "x"])
def test_erro_de_envelope_msgtype_e_echo_rejeitados_antes_do_payload(resp):
    a, s, t = mk()
    t.resp = resp
    with pytest.raises(ReadRejected):
        run(a.read_portfolio())
    t.resp = {"error": {"code": "X"}, "proposal_open_contract": {"contract_id": 5, "status": "won", "profit": 1, "is_sold": 1}}
    with pytest.raises(ReadRejected):
        run(a.read_contract(5))


def test_msgtype_e_echo_corretos_passam_e_resultado_carrega_identidade_e_tempo():
    a, s, t = mk(clock_ms=lambda: 1_700_000_000_123)
    t.resp = {"msg_type": "portfolio", "echo_req": {"portfolio": 1}, "portfolio": {"contracts": [{"contract_id": 5}]}}
    r = run(a.read_portfolio())
    sn = s.snapshot()
    assert (r.db_identity, r.cut_epoch, r.schema_version, r.session_uid, r.read_at_ms) == (
        "db-abc", 1762630759, "f16", sn.session_uid, 1_700_000_000_123)
    t.resp = {"msg_type": "proposal_open_contract", "echo_req": {"proposal_open_contract": 1, "contract_id": 5},
              "proposal_open_contract": {"contract_id": 5, "status": "won", "profit": 1, "is_sold": 1}}
    assert run(a.read_contract(5)).found is True
    t.resp["echo_req"]["contract_id"] = 6
    with pytest.raises(ReadRejected):
        run(a.read_contract(5))
    a0, _s0, _t0 = mk(clock_ms=lambda: 0)
    with pytest.raises(ReadRejected) as e:
        run(a0.read_portfolio())
    assert e.value.reason == "clock_invalid"


def test_session_uid_difere_entre_owners_com_a_mesma_geracao():
    a1, s1, _ = mk()
    a2, s2, _ = mk()
    assert s1.snapshot().generation == s2.snapshot().generation
    assert s1.snapshot().session_uid != s2.snapshot().session_uid


def test_timeout_e_config():
    a, s, t = mk(timeout_s=0.05)
    async def hang():
        await asyncio.sleep(30)
    t.hook = hang
    with pytest.raises(ReadRejected) as e:
        run(a.read_portfolio())
    assert e.value.reason == "read_timeout"
    for bad in (0, float("inf"), True, None):
        with pytest.raises(ReadRejected):
            mk(timeout_s=bad)


def _link(box):
    return lambda: dict(box)


def test_link_state_epoch_ou_gen_mudou_durante_o_await_nao_entrega_evidencia():
    for field in ("epoch", "gen"):
        box = {"clean": True, "epoch": 3, "gen": 2}
        a, s, t = mk(link_state=_link(box))

        async def hook(box=box, field=field):
            box[field] += 1
        t.hook = hook
        with pytest.raises(ReadRejected) as e:
            run(a.read_portfolio())
        assert e.value.reason == "link_changed"


def test_link_state_nao_clean_ou_forma_invalida_ou_erro_falha_fechado():
    bad = [{"clean": False, "epoch": 1, "gen": 1}, {"clean": 1, "epoch": 1, "gen": 1}, {"epoch": 1, "gen": 1},
           {"clean": True, "epoch": True, "gen": 1}, {"clean": True, "epoch": 1, "gen": "1"}, None, []]
    for st in bad:
        a, s, t = mk(link_state=lambda st=st: st)
        with pytest.raises(ReadRejected) as e:
            run(a.read_portfolio())
        assert e.value.reason == "link_not_clean" and t.requests == []      # nem chegou a ler

    def boom():
        raise RuntimeError("x")
    a, s, t = mk(link_state=boom)
    with pytest.raises(ReadRejected) as e:
        run(a.read_portfolio())
    assert e.value.reason == "link_state_error"
    with pytest.raises(ReadRejected):
        mk(link_state="nao-callable")


def test_link_state_ficando_nao_clean_durante_o_await_rejeita_e_estavel_passa():
    box = {"clean": True, "epoch": 3, "gen": 2}
    a, s, t = mk(link_state=_link(box))
    assert run(a.read_portfolio()).payload == (5,)                          # estavel: passa (clean != pronto)

    async def hook():
        box["clean"] = False
    t.hook = hook
    with pytest.raises(ReadRejected) as e:
        run(a.read_portfolio())
    assert e.value.reason == "link_not_clean"


def test_link_state_com_derivclient_real_em_loopback_reconexao_durante_read_rejeita():
    import json

    import websockets

    from engine.data.deriv_client import DerivClient

    async def go():
        async def handler(ws):
            async for _ in ws:
                pass
        srv = await websockets.serve(handler, "127.0.0.1", 0)
        c = DerivClient(f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}", 1, None)
        await c.connect()
        a, s, t = mk(link_state=c.lifecycle_clean_state)

        async def hook():
            await c.connect()                                              # reconexao durante o read
        t.hook = hook
        try:
            with pytest.raises(ReadRejected) as e:
                await a.read_portfolio()
            assert e.value.reason == "link_changed"
        finally:
            await c.close()
            srv.close()
            await srv.wait_closed()
    asyncio.run(go())


# ---- vinculo explicito adapter RO <-> MESMO DerivClient (loopback, servidor FAKE: nao e broker) ----
import json as _json

LOGIN = ['VRTC1234']        # loginid devolvido pelo servidor FAKE (igual ao da sessao de teste)


async def _fake_srv(delay=0.0):
    import websockets
    seen = []

    async def handler(ws):
        async for raw in ws:
            req = _json.loads(raw)
            seen.append(req)
            if delay:
                await asyncio.sleep(delay)
            msg = {"req_id": req.get("req_id")}
            if "authorize" in req:
                msg["authorize"] = {"is_virtual": 1, "loginid": LOGIN[0], "currency": "USD"}
            elif "portfolio" in req:
                msg.update(msg_type="portfolio", portfolio={"contracts": [{"contract_id": 5}]})
            try:
                await ws.send(_json.dumps(msg))
            except Exception:
                pass
    srv = await websockets.serve(handler, "127.0.0.1", 0)
    return srv, f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}", seen


def _run_bound(coro_fn, delay=0.0):
    from engine.data.deriv_client import DerivClient

    async def go():
        srv, url, seen = await _fake_srv(delay)
        c = DerivClient(url, 1, "tok")
        try:
            return await coro_fn(c, seen)
        finally:
            await c.close()
            srv.close()
            await srv.wait_closed()
    return asyncio.run(go())


def test_bound_pronto_le_pelo_mesmo_client_e_so_a_whitelist():
    async def f(c, seen):
        await c.connect()
        await c.authorize()
        a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
        r = await a.read_portfolio()
        assert r.payload == (5,) and r.authority == "none"
        assert [k for q in seen for k in q if k in ("portfolio", "buy", "proposal", "sell")] == ["portfolio"]
    _run_bound(f)


def test_bound_client_nao_pronto_rejeita_sem_enviar_read():
    async def f(c, seen):
        a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
        with pytest.raises(ReadRejected) as e:
            await a.read_portfolio()                                     # nem conectado
        assert e.value.reason == "link_not_ready"
        await c.connect()                                                # conectado mas SEM authorize
        with pytest.raises(ReadRejected) as e:
            await a.read_portfolio()
        assert e.value.reason == "link_not_ready" and not any("portfolio" in q for q in seen)
    _run_bound(f)


def test_bound_reconexao_durante_o_read_rejeita():
    async def f(c, seen):
        await c.connect()
        await c.authorize()
        a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
        t = asyncio.ensure_future(a.read_portfolio())
        await asyncio.sleep(0.1)
        await c.connect()                                                # transicao com o read em voo
        with pytest.raises(ReadRejected):
            await t
    _run_bound(f, delay=0.5)


def test_bound_rejeita_client_alheio_duck_typing_e_nao_aceita_callback_solto():
    class Fake:
        def readiness_state(self):
            return {"ready": True, "epoch": 1, "gen": 1}

        async def call(self, r):
            return {"portfolio": {"contracts": [{"contract_id": 5}]}}
    with pytest.raises(ReadRejected) as e:
        ReadOnlyAdapter.bound_to_client(session=mk()[1], client=Fake())
    assert e.value.reason == "client_invalid"
    with pytest.raises(TypeError):
        ReadOnlyAdapter.bound_to_client(session=mk()[1], client=Fake(), link_state=lambda: {})


def test_bound_transporte_so_repassa_whitelist_e_erro_vira_rejeicao():
    from engine.execution.readonly_adapter import ClientReadTransport

    async def f(c, seen):
        t = ClientReadTransport(c)
        for bad in ({"buy": "x", "portfolio": 1}, {"portfolio": 1, "proposal_open_contract": 1}, {"sell": 1},
                    {"portfolio": 1, "forget": "x"}):
            with pytest.raises(ReadRejected) as e:
                await t.read(bad)
            assert e.value.reason == "request_not_whitelisted"
        with pytest.raises(ReadRejected) as e:
            await t.read({"portfolio": 1})                               # client nao conectado: erro de transporte
        assert e.value.reason == "transport_error" and seen == []
    _run_bound(f)


def test_bound_conta_do_client_diferente_da_sessao_rejeita_antes_e_depois_do_await():
    async def f(c, seen):
        LOGIN[0] = "VRTC9999"                                            # servidor fake autoriza OUTRA conta
        try:
            await c.connect()
            await c.authorize()
            a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
            with pytest.raises(ReadRejected) as e:
                await a.read_portfolio()
            assert e.value.reason == "session_client_mismatch" and not any("portfolio" in q for q in seen)
        finally:
            LOGIN[0] = "VRTC1234"
    _run_bound(f)


def test_bound_moeda_do_client_diferente_da_sessao_rejeita():
    async def f(c, seen):
        await c.connect()
        await c.authorize()
        a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
        c._auth["currency"] = "EUR"                                      # fixture: auth do client diverge da moeda da sessao
        with pytest.raises(ReadRejected) as e:
            await a.read_portfolio()
        assert e.value.reason == "session_client_mismatch"
    _run_bound(f)


def test_construtor_valida_vinculo_enlace_e_transporte_do_mesmo_client():
    from engine.data.deriv_client import DerivClient
    from engine.execution.readonly_adapter import ClientReadTransport
    c1, c2 = DerivClient("ws://127.0.0.1:1", 1, None), DerivClient("ws://127.0.0.1:1", 1, None)
    sess = mk()[1]
    with pytest.raises(ReadRejected) as e:
        ReadOnlyAdapter(session=sess, transport=RT(), _client=c1)                      # transporte arbitrario
    assert e.value.reason == "config_invalid"
    with pytest.raises(ReadRejected):
        ReadOnlyAdapter(session=sess, transport=ClientReadTransport(c2), _client=c1)   # enlace A, transporte B
    with pytest.raises(ReadRejected):
        ReadOnlyAdapter(session=sess, transport=ClientReadTransport(c1), _client=object())
    ReadOnlyAdapter(session=sess, transport=ClientReadTransport(c1), _client=c1)       # mesmo objeto: ok


def test_bound_conta_ou_moeda_alterada_DURANTE_o_read_com_epoch_e_gen_inalterados_rejeita():
    """Divergencia DEPOIS do await, sem sleeps: o servidor fake RETEM a resposta do portfolio ate o teste liberar
    (barreiras asyncio.Event). Sequencia: read enviado e visto pelo servidor -> fixture altera _auth do client (epoch/gen
    inalterados) -> servidor libera a resposta -> o check pos-await rejeita. Prova o predicado local, nao reconexao real."""
    import websockets

    from engine.data.deriv_client import DerivClient
    for field, new in (("loginid", "VRTC9999"), ("currency", "EUR")):
        async def go(field=field, new=new):
            seen_evt, release = asyncio.Event(), asyncio.Event()
            seen = []

            async def handler(ws):
                async for raw in ws:
                    req = _json.loads(raw)
                    seen.append(req)
                    msg = {"req_id": req.get("req_id")}
                    if "authorize" in req:
                        msg["authorize"] = {"is_virtual": 1, "loginid": "VRTC1234", "currency": "USD"}
                    elif "portfolio" in req:
                        seen_evt.set()
                        await release.wait()                             # barreira: resposta retida
                        msg.update(msg_type="portfolio", portfolio={"contracts": [{"contract_id": 5}]})
                    try:
                        await ws.send(_json.dumps(msg))
                    except Exception:
                        pass
            srv = await websockets.serve(handler, "127.0.0.1", 0)
            c = DerivClient(f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}", 1, "tok")
            try:
                await c.connect()
                await c.authorize()
                a = ReadOnlyAdapter.bound_to_client(session=mk()[1], client=c)
                before = (c.epoch, c._conn_gen)
                t = asyncio.ensure_future(a.read_portfolio())
                await asyncio.wait_for(seen_evt.wait(), 3)               # servidor VIU o read: ja foi ENVIADO
                assert any("portfolio" in q for q in seen)
                c._auth[field] = new                                     # fixture direta; epoch/gen nao mudam
                release.set()
                with pytest.raises(ReadRejected) as e:
                    await asyncio.wait_for(t, 3)
                assert e.value.reason == "session_client_mismatch" and (c.epoch, c._conn_gen) == before
            finally:
                release.set()
                await c.close()
                srv.close()
                await srv.wait_closed()
        asyncio.run(go())
