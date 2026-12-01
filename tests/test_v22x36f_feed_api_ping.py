# v22x36f (decisão registrada): heartbeat de NIVEL DE API {"ping":1}
# req_id=5 (o pong prova que o servidor ATENDE a API, nao so o socket),
# log de frames de erro da API (antes engolidos no laco de recv),
# backoff consciente da borda M15 e troca proativa pre-borda (UMA por
# borda, marca persistente entre tentativas). ADITIVO: com os params
# None o comportamento legado fica byte-identico.
import asyncio
import json
import types

import pytest

import scripts.aceite_1_live_demo as runner


class _Relogio:
    """Monotonico de teste: avanca um passo por chamada de recv."""

    def __init__(self, t=1000.0, passo=10.0):
        self.t = t
        self.passo = passo

    def __call__(self):
        return self.t


class _WsScript:
    """WebSocket falso: entrega a fila de frames em ordem; fila vazia
    bloqueia (o teste cancela). send() registra os pedidos parseados."""

    def __init__(self, frames, relogio=None):
        self.frames = list(frames)
        self.relogio = relogio
        self.enviados = []
        self.state = types.SimpleNamespace(name='OPEN')
        self.close_rcvd = None
        self.close_sent = None

    async def send(self, msg):
        self.enviados.append(json.loads(msg))

    async def recv(self):
        if not self.frames:
            await asyncio.Event().wait()
        if self.relogio is not None:
            self.relogio.t += self.relogio.passo
        return json.dumps(self.frames.pop(0))


class _Cm:
    def __init__(self, ws):
        self._ws = ws

    async def __aenter__(self):
        return self._ws

    async def __aexit__(self, *a):
        return False


class _FeedMinimo:
    last_mono = None

    def __init__(self):
        self.times = 0

    def requests(self):
        return ({'ticks_history': 'frxTEST'}, {'ticks': 'frxTEST'})

    def ingest_time(self, raw, received_epoch=None):
        self.times += 1


class _FeedComTick(_FeedMinimo):
    """Feed cujo last_mono acompanha cada frame recebido (tick fresco)."""

    def __init__(self, relogio):
        super().__init__()
        self._relogio = relogio

    def ingest_time(self, raw, received_epoch=None):
        super().ingest_time(raw, received_epoch=received_epoch)
        self.last_mono = self._relogio.t


def _time_frame(epoch=1700000000):
    return {'msg_type': 'time', 'req_id': 4, 'time': epoch}


def _utc_fixo():
    return 1700000000.0


def _pump_task(ws, relogio, diag, feed=None, **kw):
    return asyncio.ensure_future(runner._feed_pump(
        {'frxTEST': feed or _FeedMinimo()}, {'stop': False},
        connect=lambda *a, **k: _Cm(ws),
        monotonic=relogio, utc=_utc_fixo, diag=diag, **kw))


async def _roda_ate_consumir(task, ws, espera=0.5):
    await asyncio.sleep(espera)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_ping_api_enviado_na_cadencia_e_pong_limpa_pendente():
    relogio = _Relogio()
    # handshake (1 time) + frames de laco; CADA ping (a cada 3 recvs,
    # passo 10s) recebe o seu pong req_id=5 algumas iteracoes depois -
    # pendente sempre limpo, pump nunca cai.
    frames = [_time_frame()]
    frames += [_time_frame() for _ in range(3)]
    frames.append({'ping': 'pong', 'req_id': 5})
    frames += [_time_frame() for _ in range(2)]
    frames.append({'ping': 'pong', 'req_id': 5})
    frames += [_time_frame() for _ in range(2)]
    frames.append({'ping': 'pong', 'req_id': 5})
    ws = _WsScript(frames, relogio)
    diag = {}

    async def _roda():
        task = _pump_task(ws, relogio, diag,
                          api_ping_s=30, api_pong_timeout_s=30)
        await _roda_ate_consumir(task, ws)

    asyncio.run(_roda())
    pings = [m for m in ws.enviados if m.get('ping') == 1]
    assert len(pings) == 3, 'heartbeat de API fora da cadencia'
    assert all(p['req_id'] == 5 for p in pings)
    assert diag['api_ping_enviados'] == 3
    assert diag['api_pong_ok'] == 3
    assert diag.get('api_ultimo_pong_epoch') == 1700000000.0


def test_pong_de_outro_req_id_nao_limpa_pendente():
    relogio = _Relogio()
    frames = [_time_frame()] + [_time_frame() for _ in range(3)]
    frames.append({'ping': 'pong', 'req_id': 99})  # req_id errado
    frames += [_time_frame() for _ in range(10)]
    ws = _WsScript(frames, relogio)
    diag = {}

    async def _roda():
        await _pump_task(ws, relogio, diag,
                         api_ping_s=30, api_pong_timeout_s=30)

    # O pendente nunca limpa: o pump cai por pong ausente.
    with pytest.raises(runner._FeedApiPongAusente):
        asyncio.run(_roda())
    assert diag.get('api_pong_ok', 0) == 0


def test_pong_ausente_derruba_a_tentativa():
    relogio = _Relogio()
    # Sem pong: ping no +30; o pendente estoura o prazo e o pump sobe
    # _FeedApiPongAusente para o supervisor reconectar.
    frames = [_time_frame()] + [_time_frame() for _ in range(20)]
    ws = _WsScript(frames, relogio)
    diag = {}

    async def _roda():
        await _pump_task(ws, relogio, diag,
                         api_ping_s=30, api_pong_timeout_s=30)

    with pytest.raises(runner._FeedApiPongAusente):
        asyncio.run(_roda())
    # o motivo sanitizado chega ao diag da excecao (os contadores do
    # heartbeat sao apagados pelo diag.clear() do contrato f9t - a
    # trilha do supervisor preserva o motivo da queda)
    assert diag['exception'] == '_FeedApiPongAusente'
    assert diag['phase'] == 'recv'


def test_sem_api_ping_legado_nao_envia_ping():
    relogio = _Relogio()
    frames = [_time_frame()] + [_time_frame() for _ in range(10)]
    ws = _WsScript(frames, relogio)
    diag = {}

    async def _roda():
        task = _pump_task(ws, relogio, diag)  # api_ping_s=None (legado)
        await _roda_ate_consumir(task, ws)

    asyncio.run(_roda())
    assert not [m for m in ws.enviados if m.get('ping') == 1]
    assert 'api_ping_enviados' not in diag
    assert 'api_pong_ok' not in diag


def test_frame_de_erro_api_registrado_no_diag():
    relogio = _Relogio()
    frames = [_time_frame(),
              {'error': {'code': 'RateLimit', 'message': 'x'},
               'msg_type': 'ticks_history'},
              _time_frame(), _time_frame()]
    ws = _WsScript(frames, relogio)
    diag = {}

    async def _roda():
        task = _pump_task(ws, relogio, diag)
        await _roda_ate_consumir(task, ws)

    asyncio.run(_roda())
    assert diag['api_error_total'] == 1
    assert diag['api_error_ultimo'] == {'code': 'RateLimit',
                                        'msg_type': 'ticks_history'}


def test_pre_borda_doente_reconecta_uma_por_borda():
    # Ajuste decisão registrada: a T-60s a checagem de saude decide; sem
    # tick NENHUM (last_mono None) a conexao e DOENTE -> reconecta.
    relogio = _Relogio()
    borda = 1700000000.0 + 50  # 50s a frente: dentro da janela de 60s
    frames = [_time_frame()] + [_time_frame() for _ in range(5)]
    estado = {}

    async def _roda():
        ws = _WsScript(list(frames), relogio)
        await _pump_task(ws, relogio, {}, borda_fn=lambda: borda,
                         reconecta_antes_borda_s=60.0,
                         borda_estado=estado)

    with pytest.raises(runner._FeedReconexaoProativa):
        asyncio.run(_roda())
    assert estado['ultima'] == borda

    # Segunda tentativa na MESMA borda com a marca persistida: nao
    # derruba de novo (pump segue no laco ate o cancelamento).
    relogio2 = _Relogio()
    ws2 = _WsScript([_time_frame()] + [_time_frame() for _ in range(5)],
                    relogio2)

    async def _roda2():
        task = _pump_task(ws2, relogio2, {}, borda_fn=lambda: borda,
                          reconecta_antes_borda_s=60.0,
                          borda_estado=estado)
        await _roda_ate_consumir(task, ws2)

    asyncio.run(_roda2())  # sem _FeedReconexaoProativa


def test_pre_borda_sadia_NAO_reconecta():
    # Ajuste decisão registrada: conexao SAUDAVEL (tick fresco, sem
    # heartbeat de API ligado -> checagem de pong nao se aplica) NAO e
    # derrubada - so a marca da borda e gravada (1 checagem por borda).
    relogio = _Relogio()
    borda = 1700000000.0 + 50
    frames = [_time_frame()] + [_time_frame() for _ in range(5)]
    estado = {}
    diag = {}
    ws = _WsScript(frames, relogio)

    async def _roda():
        task = _pump_task(ws, relogio, diag,
                          feed=_FeedComTick(relogio),
                          borda_fn=lambda: borda,
                          reconecta_antes_borda_s=60.0,
                          borda_estado=estado)
        await _roda_ate_consumir(task, ws)

    asyncio.run(_roda())  # sem _FeedReconexaoProativa
    assert estado['ultima'] == borda
    assert diag['borda_saude_ok'] is True
    assert diag['borda_saude_tick_idade_s'] <= 10.0


def test_pre_borda_tick_velho_reconecta():
    # Tick VELHO (idade > 10s) = doente -> reconecta mesmo com frames
    # de relogio chegando (o last_mono parou no passado).
    relogio = _Relogio()
    borda = 1700000000.0 + 50
    frames = [_time_frame()] + [_time_frame() for _ in range(5)]
    estado = {}
    feed = _FeedMinimo()
    feed.last_mono = 900.0  # 100s+ atras do relogio (1000+)
    ws = _WsScript(frames, relogio)

    async def _roda():
        await _pump_task(ws, relogio, {}, feed=feed,
                         borda_fn=lambda: borda,
                         reconecta_antes_borda_s=60.0,
                         borda_estado=estado)

    with pytest.raises(runner._FeedReconexaoProativa):
        asyncio.run(_roda())
    assert estado['ultima'] == borda


def test_troca_proativa_fora_da_janela_nao_dispara():
    relogio = _Relogio()
    borda = 1700000000.0 + 300  # 300s a frente: fora da janela de 60s
    frames = [_time_frame()] + [_time_frame() for _ in range(5)]
    ws = _WsScript(frames, relogio)

    async def _roda():
        task = _pump_task(ws, relogio, {}, borda_fn=lambda: borda,
                          reconecta_antes_borda_s=60.0,
                          borda_estado={})
        await _roda_ate_consumir(task, ws)

    asyncio.run(_roda())  # segue no laco, sem excecao


def test_backoff_consciente_da_borda_limita_a_espera():
    from engine.deriv.reconexao import ReconnectPolicy
    chamadas = {'n': 0}

    async def pump_falha(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= 1:
            raise ConnectionError('queda')
        return 'ok'

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    agora = 1700000000.0
    borda = agora + 100.0  # borda a 100s; margem 45 -> teto de 55s
    policy = ReconnectPolicy(base_delay=5.0, max_delay=60.0,
                             max_attempts=0, max_total_s=None,
                             jitter='none')

    import scripts.aceite_1_live_demo as r
    real_time = r.time.time
    r.time.time = lambda: agora
    try:
        out = asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_falha, policy=policy,
            sleep=sleep_fake, borda_fn=lambda: borda,
            borda_margem_s=45.0))
    finally:
        r.time.time = real_time
    assert out == 'ok'
    # backoff natural da 1a tentativa = 5s (< teto 55s): sem cap
    assert esperas == [5.0]


def test_backoff_consciente_da_borda_corta_espera_longa():
    from engine.deriv.reconexao import ReconnectPolicy
    chamadas = {'n': 0}

    async def pump_falha_3x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= 3:
            raise ConnectionError('queda')
        return 'ok'

    esperas = []

    async def sleep_fake(s):
        esperas.append(s)

    agora = 1700000000.0
    borda = agora + 100.0  # teto: 100 - 45 = 55s
    policy = ReconnectPolicy(base_delay=5.0, max_delay=60.0,
                             max_attempts=0, max_total_s=None,
                             jitter='none')

    real_time = runner.time.time
    runner.time.time = lambda: agora
    try:
        out = asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_falha_3x, policy=policy,
            sleep=sleep_fake, borda_fn=lambda: borda,
            borda_margem_s=45.0))
    finally:
        runner.time.time = real_time
    assert out == 'ok'
    # backoff 5/10/20 (< 55): sem cap nas tres
    assert esperas == [5.0, 10.0, 20.0]

    # Agora a borda PERTO: teto = 100 - 45 - 0 = 55 -> backoff 60 (teto
    # da policy) vira 55.
    chamadas['n'] = 0
    esperas.clear()

    async def pump_falha_7x(feeds, stop_flag, diag=None, **kw):
        chamadas['n'] += 1
        if chamadas['n'] <= 7:
            raise ConnectionError('queda')
        return 'ok'

    borda2 = agora + 100.0
    runner.time.time = lambda: agora
    try:
        out = asyncio.run(runner._feed_pump_supervised(
            {}, {'stop': False}, pump=pump_falha_7x, policy=policy,
            sleep=sleep_fake, borda_fn=lambda: borda2,
            borda_margem_s=45.0))
    finally:
        runner.time.time = real_time
    assert out == 'ok'
    # tentativas 5+ batem no teto 60 da policy; o cap da borda (55s)
    # corta para 55.
    assert esperas[-1] == 55.0
    assert max(esperas) == 55.0
