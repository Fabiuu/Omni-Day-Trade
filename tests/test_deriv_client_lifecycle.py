"""DerivClient: isolamento por geracao de conexao + authorize estrito. Socket LOCAL (127.0.0.1) e fakes: sem rede real,
sem token real. Nao prova nada sobre o broker."""
import asyncio
import json

import pytest
import pytest_asyncio
import websockets

from engine.data.deriv_client import DerivClient, DerivError


@pytest_asyncio.fixture
async def server():
    state = {"conns": []}

    async def handler(ws):
        state["conns"].append(ws)
        try:
            async for raw in ws:
                req = json.loads(raw)
                if "no_ack" not in req and "proposal_open_contract" not in req:
                    await ws.send(json.dumps({"req_id": req.get("req_id"), "echo": 1}))
        except websockets.ConnectionClosed:
            pass

    srv = await websockets.serve(handler, "127.0.0.1", 0)
    yield state, f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
    srv.close()
    await srv.wait_closed()


@pytest.mark.asyncio
async def test_fim_do_reader_antigo_nao_cancela_future_nem_fila_da_conexao_nova(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    old_reader = c._reader
    await c.connect()                                                    # reconexao SEM close(): conexao nova, reader novo
    assert len(state["conns"]) == 2
    pending = asyncio.ensure_future(c.call({"no_ack": 1}))               # nasce na conexao NOVA
    _rid, q = await c.subscribe_channel({"proposal_open_contract": 1, "contract_id": 3, "subscribe": 1})
    await asyncio.sleep(0.05)
    old_reader.cancel()                                                  # finally do reader ANTIGO roda agora
    with pytest.raises(asyncio.CancelledError):
        await old_reader
    await asyncio.sleep(0.05)
    assert not pending.done() and q.empty()                              # nada da conexao nova foi tocado
    req_id = max(c._pending)
    await state["conns"][1].send(json.dumps({"req_id": req_id, "echo": 1}))
    assert (await asyncio.wait_for(pending, 2))["echo"] == 1
    await c.close()


@pytest.mark.asyncio
async def test_eof_da_conexao_nova_ainda_avisa_o_que_e_dela(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    await c.connect()
    pending = asyncio.ensure_future(c.call({"no_ack": 1}))
    _rid, q = await c.subscribe_channel({"proposal_open_contract": 1, "contract_id": 3, "subscribe": 1})
    await asyncio.sleep(0.05)
    await state["conns"][1].close()
    with pytest.raises(DerivError):
        await asyncio.wait_for(pending, 2)
    assert (await asyncio.wait_for(q.get(), 2))["error"]["code"] == "Disconnect"
    await c.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("auth", [
    {"is_virtual": True, "loginid": "VRTC1", "currency": "USD"},
    {"is_virtual": 1.0, "loginid": "VRTC1", "currency": "USD"},
    {"is_virtual": "1", "loginid": "VRTC1", "currency": "USD"},
    {"is_virtual": 0, "loginid": "CR1", "currency": "USD"},
    {"loginid": "VRTC1", "currency": "USD"},
    {"is_virtual": 1, "currency": "USD"},
    {"is_virtual": 1, "loginid": "", "currency": "USD"},
    {"is_virtual": 1, "loginid": "VRTC1"},
    {"is_virtual": 1, "loginid": "VRTC1", "currency": 7},
    None, [], "x"])
async def test_authorize_estrito_recusa_tudo_que_nao_e_inteiro_1_com_loginid_e_moeda(auth):
    c = DerivClient("ws://x", 1, "tok")
    async def fake(req):
        return {"authorize": auth}
    c.call = fake
    with pytest.raises(DerivError) as e:
        await c.authorize()
    assert e.value.code == "RealAccountForbidden"


@pytest.mark.asyncio
async def test_authorize_aceita_inteiro_1_com_loginid_e_moeda(server):
    _state, url = server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    async def fake(req):
        return {"authorize": {"is_virtual": 1, "loginid": "VRTC1", "currency": "USD"}}
    c.call = fake
    assert (await c.authorize())["authorize"]["loginid"] == "VRTC1"
    await c.close()


from websockets.protocol import State  # noqa: E402


@pytest.mark.asyncio
async def test_troca_de_conexao_fecha_e_aguarda_a_geracao_antiga_sem_tocar_a_nova(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    oldws, oldreader = c._ws, c._reader
    stale = asyncio.ensure_future(c.call({"no_ack": 1}))                 # em voo na conexao ANTIGA
    await asyncio.sleep(0.05)
    await c.connect()
    assert oldreader.done() and oldws.state is State.CLOSED              # fechada NA TROCA, sem ajuda do teste/fixture
    with pytest.raises(DerivError):
        await asyncio.wait_for(stale, 2)                                 # o que era da antiga recebe Disconnect
    assert (await asyncio.wait_for(c.call({"ping": 1}), 2))["echo"] == 1   # a nova segue funcionando
    assert list(c._conns) == [c._conn_gen]
    await c.close()


@pytest.mark.asyncio
async def test_close_drena_todas_as_geracoes_registradas_mesmo_as_orfas(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    first = (c._ws, c._reader, c._conn_gen)
    real_retire = c._retire
    async def no_retire(g):                                              # simula troca que falhou em aposentar a antiga
        return None
    c._retire = no_retire
    await c.connect()
    assert len(c._conns) == 2                                            # antiga ainda registrada (orfa)
    c._retire = real_retire
    await c.close()
    assert first[1].done() and first[0].state is State.CLOSED and c._conns == {} and c._ws is None


@pytest.mark.asyncio
async def test_connect_e_close_sem_fixture_nao_deixam_reader_nem_socket(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect(); await c.connect(); await c.connect()
    socks = [w for w, _r in c._conns.values()]
    readers = [r for _w, r in c._conns.values()]
    await c.close()
    assert all(r.done() for r in readers) and all(w.state is State.CLOSED for w in socks)
    assert all(w.state is State.CLOSED for w in state["conns"])


@pytest.mark.asyncio
async def test_subscribe_ticks_do_mesmo_simbolo_termina_o_consumidor_da_fila_substituida(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    g1 = c.subscribe_ticks("R_100").__aiter__()
    t1 = asyncio.create_task(g1.__anext__())
    await asyncio.sleep(0.05)
    g2 = c.subscribe_ticks("R_100").__aiter__()
    t2 = asyncio.create_task(g2.__anext__())
    await asyncio.sleep(0.05)
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(t1, 2)                                    # o primeiro termina; nao fica pendurado
    assert not t2.done()
    t2.cancel()
    await c.close()


@pytest.mark.asyncio
async def test_authorize_fica_atado_a_conexao_e_e_invalidado_na_troca(server):
    state, url = server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    async def ok(req):
        return {"authorize": {"is_virtual": 1, "loginid": "VRTC1", "currency": "USD"}}
    real = c.call
    c.call = ok
    await c.authorize()
    c.call = real
    assert c.auth_state() == {"gen": c._conn_gen, "epoch": c.epoch, "loginid": "VRTC1", "currency": "USD", "is_virtual": 1}
    await c.connect()
    assert c.auth_state() is None                                        # connect novo NAO autoriza sozinho
    await c.close()
    assert c.auth_state() is None


@pytest.mark.asyncio
async def test_resposta_de_authorize_de_conexao_trocada_nao_vale(server):
    state, url = server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    async def switching(req):
        await c.connect()                                                # troca DURANTE o authorize
        return {"authorize": {"is_virtual": 1, "loginid": "VRTC1", "currency": "USD"}}
    c.call = switching
    with pytest.raises(DerivError) as e:
        await c.authorize()
    assert e.value.code == "Disconnect" and c.auth_state() is None
    c.call = DerivClient.call.__get__(c)
    await c.close()


# ---- delta 57: vivacidade do auth, retire confirmado, reauthorize ----
AUTH_OK = {"is_virtual": 1, "loginid": "VRTC1", "currency": "USD"}


@pytest_asyncio.fixture
async def auth_server():
    """Responde authorize valido; guarda as conexoes para o teste fechar do lado do server."""
    state = {"conns": []}

    async def handler(ws):
        state["conns"].append(ws)
        try:
            async for raw in ws:
                req = json.loads(raw)
                msg = {"req_id": req.get("req_id"), "echo": 1}
                if "authorize" in req:
                    msg["authorize"] = AUTH_OK
                await ws.send(json.dumps(msg))
        except websockets.ConnectionClosed:
            pass

    srv = await websockets.serve(handler, "127.0.0.1", 0)
    yield state, f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"
    srv.close()
    await srv.wait_closed()


@pytest.mark.asyncio
async def test_auth_valido_e_invalidado_no_eof_da_conexao_atual(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    await c.authorize()
    assert c.auth_state()["loginid"] == "VRTC1"
    await state["conns"][0].close()                                      # server fecha: EOF da conexao atual
    await asyncio.sleep(0.1)
    assert c._reader.done() and c.auth_state() is None                   # nao devolve prova de conexao morta
    await c.close()


@pytest.mark.asyncio
async def test_eof_de_reader_antigo_nao_invalida_o_auth_novo(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    real_retire = c._retire
    async def keep(g):                                                   # mantem a antiga viva para o teste
        return None
    c._retire = keep
    await c.connect()
    await c.authorize()                                                  # auth na geracao 2
    assert c.auth_state()["gen"] == 2
    await state["conns"][0].close()                                      # EOF da geracao 1 (antiga)
    await asyncio.sleep(0.1)
    assert c.auth_state() is not None and c.auth_state()["gen"] == 2
    c._retire = real_retire
    await c.close()


class _WS:
    """Envolve um ws real para injetar falha/espera no close."""
    def __init__(self, ws, mode):
        self._ws, self.mode, self.calls = ws, mode, 0
        self.release = asyncio.Event()

    @property
    def state(self):
        return self._ws.state

    async def close(self):
        self.calls += 1
        if self.mode == "fail" and self.calls == 1:
            raise RuntimeError("close falhou")
        if self.mode == "hang" and self.calls == 1:
            await self.release.wait()
        if self.mode == "stubborn" and self.calls == 1:
            while not self.release.is_set():           # engole cancelamento
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    continue
        await self._ws.close()


@pytest.mark.asyncio
async def test_close_que_falha_mantem_a_geracao_no_registry_e_o_proximo_close_conclui(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "fail")
    c._conns[gen] = (w, reader)
    with pytest.raises(RuntimeError):
        await c.close()
    assert gen in c._conns and gen in c._cleanup_pending                 # nao foi dado como drenado
    await c.close()                                                      # retry acha o recurso e conclui
    assert c._conns == {} and c._cleanup_pending == set() and ws.state is State.CLOSED and reader.done()


@pytest.mark.asyncio
async def test_cancelamento_externo_durante_a_aposentadoria_nao_perde_a_referencia(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "hang")
    c._conns[gen] = (w, reader)
    t = asyncio.ensure_future(c.close())
    await asyncio.sleep(0.1)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert gen in c._conns and gen in c._close_tasks                     # ainda registrada, close NAO orfao
    w.release.set()
    await c.close()
    assert w.calls == 1
    assert c._conns == {} and ws.state is State.CLOSED


@pytest.mark.asyncio
async def test_connect_cuja_aposentadoria_da_antiga_falha_propaga_e_a_antiga_segue_registrada(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    g1 = c._conn_gen
    ws, reader = c._conns[g1]
    c._conns[g1] = (_WS(ws, "fail"), reader)
    with pytest.raises(RuntimeError):
        await c.connect()
    assert g1 in c._conns and c._conn_gen == 2 and c._conns[2][1] is c._reader
    await c.close()
    assert c._conns == {}


@pytest.mark.asyncio
async def test_reauthorize_invalido_zera_o_auth_anterior_da_mesma_conexao(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    await c.authorize()
    assert c.auth_state() is not None
    async def bad(req):
        return {"authorize": {"is_virtual": 0, "loginid": "CR1", "currency": "USD"}}
    c.call = bad
    with pytest.raises(DerivError):
        await c.authorize()
    assert c.auth_state() is None                                        # estado antigo nao vira prova da tentativa nova
    c.call = DerivClient.call.__get__(c)
    await c.close()


# ---- delta 58: confirmacao explicita, prazo por etapa, cliente sujo apos connect com cleanup pendente ----
class _WSState:
    """ws cujo close() retorna mas o state e controlado pelo teste."""
    def __init__(self, ws, state):
        self._ws, self._state = ws, state

    @property
    def state(self):
        if self._state == "RAISE":
            raise AttributeError("sem state")
        return self._state

    async def close(self):
        await self._ws.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fake_state", [None, "RAISE", "OPEN", object(), "closed"])
async def test_close_retornou_mas_state_ausente_ilegivel_ou_nao_closed_segue_pendente(server, fake_state):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    c._conns[gen] = (_WSState(ws, fake_state), reader)
    with pytest.raises(RuntimeError):
        await c.close()
    assert gen in c._conns and gen in c._cleanup_pending                 # sem evidencia explicita: NAO confirma
    c._conns[gen] = (ws, reader)                                         # objeto real: confirma CLOSED
    await c.close()
    assert c._conns == {} and c._cleanup_pending == set()


@pytest.mark.asyncio
async def test_reader_que_ignora_cancelamento_estoura_o_prazo_e_fica_pendente_sem_pendurar(server):
    state, url = server
    c = DerivClient(url, 1, None)
    c.cleanup_timeout_s = 0.2
    await c.connect()
    gen = c._conn_gen
    ws, real_reader = c._conns[gen]
    release = asyncio.Event()

    async def stubborn():
        while not release.is_set():
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                continue                                                 # ignora cancelamento
    stuck = asyncio.ensure_future(stubborn())
    await asyncio.sleep(0.1)                                             # ja esta dentro do try
    c._conns[gen] = (ws, stuck)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(c.close(), 3)                             # limitado pelo prazo, nao pendura
    assert gen in c._conns and gen in c._cleanup_pending
    release.set(); await asyncio.sleep(0.1)
    c._conns[gen] = (ws, real_reader)
    await c.close()
    assert c._conns == {}


@pytest.mark.asyncio
async def test_close_do_socket_que_pendura_estoura_o_prazo(server):
    state, url = server
    c = DerivClient(url, 1, None)
    c.cleanup_timeout_s = 0.2
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "hang")
    c._conns[gen] = (w, reader)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(c.close(), 3)
    assert gen in c._conns and gen in c._close_tasks
    w.release.set()
    await c.close()
    assert c._conns == {} and c._close_tasks == {} and w.calls == 1


@pytest.mark.asyncio
async def test_connect_com_aposentadoria_falha_deixa_o_cliente_inutilizavel_ate_close_concluir(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    await c.authorize()
    g1 = c._conn_gen
    ws, reader = c._conns[g1]
    c._conns[g1] = (_WS(ws, "fail"), reader)
    with pytest.raises(RuntimeError):
        await c.connect()
    assert c._dirty and c.auth_state() is None                           # estado parcial nao e usado
    with pytest.raises(RuntimeError):
        await c.call({"ping": 1})
    with pytest.raises(RuntimeError):
        await c.subscribe_channel({"proposal_open_contract": 1})
    with pytest.raises(RuntimeError):
        await c.authorize()
    await c.close()                                                      # cleanup explicito conclui
    assert not c._dirty and c._conns == {}
    await c.connect()
    assert (await c.call({"ping": 1}))["echo"] == 1                      # reutilizavel depois do cleanup
    await c.close()


@pytest.mark.asyncio
async def test_close_que_engole_cancelamento_respeita_o_prazo_duro_e_o_retry_reusa_a_mesma_task(server):
    state, url = server
    c = DerivClient(url, 1, None)
    c.cleanup_timeout_s = 0.2
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "stubborn")
    c._conns[gen] = (w, reader)
    t0 = asyncio.get_running_loop().time()
    with pytest.raises(RuntimeError):
        await c.close()
    assert asyncio.get_running_loop().time() - t0 < 1.0                  # prazo duro, mesmo engolindo cancelamento
    task = c._close_tasks[gen]
    with pytest.raises(RuntimeError):
        await c.close()
    assert c._close_tasks[gen] is task and w.calls == 1                  # sem novo close, sem orfao
    w.release.set()
    await c.close()
    assert c._conns == {} and c._close_tasks == {} and w.calls == 1


@pytest.mark.asyncio
async def test_close_chama_ws_close_uma_unica_vez_por_socket_sem_segundo_close(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]

    class Once(_WS):
        async def close(self):
            self.calls += 1
            if self.calls >= 2:
                raise RuntimeError("segundo close")
            await self._ws.close()
    w = Once(ws, "ok")
    c._conns[gen] = (w, reader)
    c._ws = w
    await c.close()                                                      # nao chama um 2o close no ws corrente
    assert w.calls == 1 and c._conns == {} and c._ws is None and c._reader is None


@pytest.mark.parametrize("bad", [0, -1, float("inf"), float("nan"), True, None, "1", 1e999])
def test_cleanup_timeout_s_validado(bad):
    c = DerivClient("ws://x", 1, None)
    with pytest.raises(ValueError):
        c.cleanup_timeout_s = bad
    assert c.cleanup_timeout_s == 10.0
    c.cleanup_timeout_s = 2
    assert c.cleanup_timeout_s == 2.0


# ---- delta 60: lifecycle lock (connect/close serializados) + epoch ----
@pytest.mark.asyncio
async def test_connect_durante_close_espera_o_close_e_nao_e_zerado_por_ele(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "hang")
    c._conns[gen] = (w, reader)
    closing = asyncio.ensure_future(c.close())
    await asyncio.sleep(0.1)
    connecting = asyncio.ensure_future(c.connect())                      # chega no MEIO do close
    await asyncio.sleep(0.2)
    assert len(state["conns"]) == 1 and not connecting.done()            # nem abriu socket: esperou o lock
    w.release.set()
    await closing
    await asyncio.wait_for(connecting, 3)
    assert len(state["conns"]) == 2 and list(c._conns) == [c._conn_gen]
    assert c._ws is c._conns[c._conn_gen][0] and c._reader is c._conns[c._conn_gen][1]   # close nao zerou a nova
    assert (await c.call({"ping": 1}))["echo"] == 1
    await c.close()


@pytest.mark.asyncio
async def test_close_durante_connect_espera_e_depois_drena_a_geracao_publicada(server, monkeypatch):
    state, url = server
    import engine.data.deriv_client as mod
    real = mod.websockets.connect

    async def slow(*a, **k):
        await asyncio.sleep(0.3)
        return await real(*a, **k)
    monkeypatch.setattr(mod.websockets, "connect", slow)
    c = DerivClient(url, 1, None)
    connecting = asyncio.ensure_future(c.connect())
    await asyncio.sleep(0.05)
    closing = asyncio.ensure_future(c.close())                           # close chega com o connect em andamento
    await asyncio.sleep(0.1)
    assert not closing.done()
    await connecting
    await closing
    assert c._conns == {} and c._ws is None and c._reader is None
    assert all(w.state is State.CLOSED for w in state["conns"])           # nada vazou


@pytest.mark.asyncio
async def test_dois_connects_concorrentes_serializam_e_sobra_uma_geracao(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await asyncio.gather(c.connect(), c.connect(), c.connect())
    assert len(state["conns"]) == 3 and list(c._conns) == [c._conn_gen] == [3]
    await asyncio.sleep(0.05)
    assert sum(w.state is State.OPEN for w in state["conns"]) == 1
    await c.close()
    assert all(w.state is State.CLOSED for w in state["conns"])


@pytest.mark.asyncio
async def test_authorize_em_voo_durante_close_ou_connect_nao_grava_auth(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    gate = asyncio.Event()

    async def slow_call(req):
        await gate.wait()
        return {"authorize": AUTH_OK}
    c.call = slow_call
    a1 = asyncio.ensure_future(c.authorize())
    await asyncio.sleep(0.05)
    await c.close()                                                      # transicao durante o authorize
    gate.set()
    with pytest.raises(DerivError) as e:
        await a1
    assert e.value.code == "Disconnect" and c.auth_state() is None
    await c.connect()
    gate.clear()
    a2 = asyncio.ensure_future(c.authorize())
    await asyncio.sleep(0.05)
    await c.connect()                                                    # outra transicao durante o authorize
    gate.set()
    with pytest.raises(DerivError):
        await a2
    assert c.auth_state() is None
    c.call = DerivClient.call.__get__(c)
    await c.close()


@pytest.mark.asyncio
async def test_snapshot_de_auth_antigo_nao_vale_apos_qualquer_transicao(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    await c.authorize()
    snap = c.auth_state()
    assert snap is not None and snap["epoch"] == c.epoch
    await c.connect()
    assert c.epoch > snap["epoch"] and c.auth_state() is None            # snapshot antigo nunca revalida
    await c.authorize()
    new = c.auth_state()
    assert new["epoch"] == c.epoch and new["epoch"] != snap["epoch"]
    await c.close()
    assert c.epoch > new["epoch"] and c.auth_state() is None


@pytest.mark.asyncio
async def test_close_concorrentes_serializam_sem_duplicar_close_do_socket(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]

    class Count(_WS):
        async def close(self):
            self.calls += 1
            await asyncio.sleep(0.1)
            await self._ws.close()
    w = Count(ws, "ok")
    c._conns[gen] = (w, reader)
    await asyncio.gather(c.close(), c.close(), c.close())
    assert w.calls == 1 and c._conns == {}


@pytest.mark.asyncio
async def test_call_e_subscribe_iniciados_durante_close_sao_recusados(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "hang")
    c._conns[gen] = (w, reader)
    closing = asyncio.ensure_future(c.close())
    await asyncio.sleep(0.1)
    with pytest.raises(RuntimeError, match="em close"):
        await c.call({"ping": 1})
    with pytest.raises(RuntimeError, match="em close"):
        await c.subscribe_channel({"ticks": "X"})
    with pytest.raises(RuntimeError, match="em close"):
        await c.authorize()
    w.release.set()
    await closing
    assert c._closing is False
    await c.close()


@pytest.mark.asyncio
async def test_resposta_pronta_de_conexao_antiga_nao_e_devolvida_por_call_apos_transicao(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    t = asyncio.ensure_future(c.call({"no_ack": 1}))                     # servidor nao responde
    await asyncio.sleep(0.1)
    req_id = c._req_id
    c._pending[req_id].set_result({"req_id": req_id, "echo": 1})        # resposta ja pronta (futuro resolvido)
    c._epoch += 1                                                        # transicao (sincrona) antes de call acordar: fixture
    with pytest.raises(DerivError) as e:
        await t
    assert e.value.code == "Disconnect"
    await c.close()


@pytest.mark.asyncio
async def test_subscribe_channel_nao_devolve_canal_se_houve_transicao_durante_o_send(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    real = c._ws

    class _Send:
        def __getattr__(self, n):
            return getattr(real, n)

        async def send(self, data):
            await real.send(data)
            c._epoch += 1                                                # transicao durante o send: fixture sincrona

    c._ws = _Send()
    with pytest.raises(DerivError) as e:
        await c.subscribe_channel({"ticks": "X", "subscribe": 1})
    assert e.value.code == "Disconnect"
    assert not c._sub_queues and not c._sub_gen                          # sem canal orfao
    c._ws = real
    await c.close()


@pytest.mark.asyncio
async def test_subscribe_ticks_falho_nao_deixa_fila_orfa_registrada(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()

    async def boom(req):
        raise DerivError("Disconnect", "x")

    c.call = boom
    with pytest.raises(DerivError):
        async for _ in c.subscribe_ticks("R_100"):
            pass
    assert "R_100" not in c._tick_queues and "R_100" not in c._tick_gen
    del c.call
    await c.close()


@pytest.mark.asyncio
async def test_subscribe_channel_cancelado_no_send_suspenso_limpa_mapas_e_repropaga(server):
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    real = c._ws
    entered = asyncio.Event()

    class _Hang:
        def __getattr__(self, n):
            return getattr(real, n)

        async def send(self, data):
            entered.set()
            await asyncio.Event().wait()                                 # send suspenso

    c._ws = _Hang()
    t = asyncio.ensure_future(c.subscribe_channel({"ticks": "X", "subscribe": 1}))
    await asyncio.wait_for(entered.wait(), 2)
    assert len(c._sub_queues) == 1 and len(c._sub_gen) == 1
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert not c._sub_queues and not c._sub_gen
    assert c._dirty is False and not c._closing                          # nao chamou lifecycle/cleanup
    c._ws = real
    await c.close()


@pytest.mark.asyncio
async def test_caracterizacao_updates_de_canal_antigo_entre_transicao_e_eof(server):
    """CARACTERIZACAO (loopback): update ja enfileirado ANTES da transicao continua na fila e e entregue antes do EOF
    (sem fence de epoch na entrega: o consumidor deve tratar tudo que vem ate o Disconnect como da conexao ANTIGA);
    apos a transicao o reader antigo e cancelado e nada novo chega; a fila termina com Disconnect."""
    state, url = server
    c = DerivClient(url, 1, None)
    await c.connect()
    req_id, queue = await c.subscribe_channel({"no_ack": 1, "subscribe": 1})
    await state["conns"][0].send(json.dumps({"req_id": req_id, "update": 1}))
    for _ in range(50):
        if queue.qsize():
            break
        await asyncio.sleep(0.02)
    assert queue.qsize() == 1                                            # update antigo ja enfileirado
    await c.connect()                                                    # transicao (retira a geracao antiga)
    got = []
    while not queue.empty():
        got.append(queue.get_nowait())
    assert got[0].get("update") == 1                                     # entregue sem fence de epoch
    assert got[-1].get("error", {}).get("code") == "Disconnect"          # e o canal termina com EOF
    try:
        await state["conns"][0].send(json.dumps({"req_id": req_id, "update": 2}))
    except Exception:
        pass
    await asyncio.sleep(0.2)
    assert queue.empty()                                                 # nada novo apos a transicao
    await c.close()


@pytest.mark.asyncio
async def test_lifecycle_clean_state_reflete_closing_pending_e_dirty_somente_leitura(server):
    state, url = server
    c = DerivClient(url, 1, None)
    s0 = c.lifecycle_clean_state()
    assert s0["clean"] is True and s0["cleanup_pending"] == ()
    assert s0["clean"] is True and c._ws is None                         # clean=True SEM conexao: nao e prontidao
    await c.connect()
    assert c.lifecycle_clean_state()["clean"] is True
    gen = c._conn_gen
    ws, reader = c._conns[gen]
    w = _WS(ws, "hang")
    c._conns[gen] = (w, reader)
    closing = asyncio.ensure_future(c.close())
    await asyncio.sleep(0.1)
    s1 = c.lifecycle_clean_state()
    assert s1["closing"] is True and s1["clean"] is False and s1["cleanup_pending"] == (gen,)
    s1["clean"] = True                                                  # mutar o snapshot nao altera o cliente
    assert c.lifecycle_clean_state()["clean"] is False
    w.release.set()
    await closing
    s2 = c.lifecycle_clean_state()
    assert s2["clean"] is True and s2["cleanup_pending"] == () and s2["epoch"] > s0["epoch"]
    c._dirty = True                                                      # fixture: estado dirty
    assert c.lifecycle_clean_state()["clean"] is False and c.lifecycle_clean_state()["dirty"] is True
    c._dirty = False
    await c.close()


@pytest.mark.asyncio
async def test_readiness_state_separado_de_clean_por_etapa(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    r0 = c.readiness_state()
    assert r0["clean"] is True and r0["ready"] is False and r0["connected"] is False   # clean != pronto
    await c.connect()
    r1 = c.readiness_state()
    assert r1["clean"] and r1["connected"] and r1["reader_alive"] and r1["ws_open"]
    assert r1["authorized"] is False and r1["ready"] is False                         # sem authorize
    await c.authorize()
    r2 = c.readiness_state()
    assert r2["ready"] is True and (r2["epoch"], r2["gen"]) == (c.epoch, c._conn_gen)
    r2["ready"] = False                                                                # mutar snapshot nao altera o cliente
    assert c.readiness_state()["ready"] is True
    await c.connect()                                                                  # transicao: auth antigo morre
    r3 = c.readiness_state()
    assert r3["ready"] is False and r3["authorized"] is False and r3["epoch"] > r2["epoch"] and r3["gen"] > r2["gen"]
    await c.authorize()
    assert c.readiness_state()["ready"] is True
    await state["conns"][-1].close()
    for _ in range(50):
        if not c.readiness_state()["reader_alive"]:
            break
        await asyncio.sleep(0.02)
    r4 = c.readiness_state()
    assert r4["ready"] is False and r4["reader_alive"] is False                        # EOF do server: nao pronto
    await c.close()
    assert c.readiness_state()["connected"] is False and c.readiness_state()["ready"] is False


@pytest.mark.asyncio
async def test_auth_state_preserva_e_revalida_is_virtual_estrito(auth_server):
    state, url = auth_server
    c = DerivClient(url, 1, "tok")
    await c.connect()
    await c.authorize()
    assert c.auth_state()["is_virtual"] == 1 and type(c.auth_state()["is_virtual"]) is int
    for bad in (True, 1.0, "1", 0, None):
        c._auth["is_virtual"] = bad
        assert c.auth_state() is None                                    # sem prova: nunca devolve auth sem is_virtual int 1
    del c._auth["is_virtual"]
    assert c.auth_state() is None and c.readiness_state()["ready"] is False
    await c.close()
