# f9x (decisão registrada): no silencio de ticks o supervisor CANCELA a
# tentativa e o socket pode seguir ABERTO e mudo - o diag registra
# estado/close code do feed tambem nesse caminho (sanitizado).
import asyncio
import types

import scripts.aceite_1_live_demo as runner


class _WsMudo:
    """Socket ABERTO que nunca entrega nada (recv devolve None)."""

    def __init__(self):
        self.state = types.SimpleNamespace(name='OPEN')
        self.close_rcvd = None
        self.close_sent = None
        self.enviados = []

    async def send(self, msg):
        self.enviados.append(msg)

    async def recv(self):
        await asyncio.Event().wait()  # bloqueia ate o cancelamento


class _Cm:
    """__aexit__ simula o cleanup REAL: fecha o socket (CLOSED/1011) -
    o diag NAO pode mostrar esse close do proprio encerramento (f9y,
    ressalva do Driver 11:57)."""

    def __init__(self, ws):
        self._ws = ws

    async def __aenter__(self):
        return self._ws

    async def __aexit__(self, *a):
        self._ws.state = types.SimpleNamespace(name='CLOSED')
        self._ws.close_rcvd = types.SimpleNamespace(code=1011,
                                                    reason='bye')
        return False


class _FeedMinimo:
    last_mono = None

    def requests(self):
        return ({}, {})


def test_cancelamento_registra_socket_aberto_sem_close():
    ws = _WsMudo()
    diag = {}

    async def _roda():
        task = asyncio.ensure_future(runner._feed_pump(
            {'R_100': _FeedMinimo()}, {'stop': False},
            connect=lambda *a, **k: _Cm(ws), diag=diag))
        await asyncio.sleep(0.3)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_roda())
    # capturado ANTES do cleanup: o close 1011 do __aexit__ NAO aparece
    assert diag['feed_socket_state'] == 'open'
    assert 'close_code' not in diag


def test_loopback_websocket_real_captura_antes_do_cleanup():
    # f9y: com o websockets REAL em loopback (servidor mudo), o cancel
    # por silencio registra o socket ABERTO; o __aexit__ real fecha com
    # 1001 e esse close NAO pode aparecer no diag (Driver reproduziu o
    # CLOSED/1011 pos-cleanup na versao f9x).
    from websockets.asyncio.client import connect as _connect_real
    from websockets.asyncio.server import serve

    async def _mudo(ws):
        await asyncio.Event().wait()  # servidor aberto e mudo

    async def _roda():
        srv = await serve(_mudo, '127.0.0.1', 0)
        porta = srv.sockets[0].getsockname()[1]
        diag = {}

        def _connect(*a, **k):
            return _connect_real('ws://127.0.0.1:%d' % porta, **k)

        task = asyncio.ensure_future(runner._feed_pump(
            {'R_100': _FeedMinimo()}, {'stop': False},
            connect=_connect, diag=diag))
        await asyncio.sleep(0.6)
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), 8)
        except asyncio.CancelledError:
            pass
        srv.close()  # sem wait_closed: o handler mudo e cancelado no fim
        return diag

    diag = asyncio.run(_roda())
    assert diag['feed_socket_state'] == 'open'
    assert 'close_code' not in diag


def test_diag_socket_com_close_frame_sanitizado():
    # Unitario do helper: close frame numerico entra; razao livre vira
    # comprimento; razao conhecida passa.
    frame = types.SimpleNamespace(code=1006, reason='texto livre x')
    ws = types.SimpleNamespace(state=types.SimpleNamespace(name='CLOSED'),
                               close_rcvd=frame, close_sent=None)
    info = runner._diag_socket_feed(ws)
    assert info['feed_socket_state'] == 'closed'
    assert info['close_code'] == 1006
    assert info['close_reason_len'] == len('texto livre x')
    assert 'close_reason' not in info

    frame2 = types.SimpleNamespace(code=1001, reason='keepalive ping timeout')
    ws2 = types.SimpleNamespace(state=types.SimpleNamespace(name='CLOSED'),
                                close_rcvd=frame2, close_sent=None)
    info2 = runner._diag_socket_feed(ws2)
    assert info2['close_reason'] == 'keepalive ping timeout'
