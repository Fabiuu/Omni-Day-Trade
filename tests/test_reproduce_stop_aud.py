# v22x36o: teste local do reproduce (mock de rede, sem Deriv real).
# Prova que um frame de erro cru e capturado integralmente pelo gravador RAW
# e que os 5 AUD sao aceitos (sem ValueError, subscribe montado).
import asyncio, json, sys
sys.path.insert(0, '.')
from scripts.reproduce_stop_aud import run, AUDS


class _MockWS:
    def __init__(self, frames):
        self.frames = list(frames)
        self.sent = []
    async def send(self, body):
        self.sent.append(body)
    async def recv(self):
        if self.frames:
            return self.frames.pop(0)
        raise asyncio.TimeoutError()


class _MockConnect:
    def __init__(self, ws):
        self.ws = ws
    async def __aenter__(self):
        return self.ws
    async def __aexit__(self, *a):
        return False


def _mock_connect(frames):
    def connect_fn(*a, **kw):
        return _MockConnect(_MockWS(frames))
    return connect_fn


def test_aud_feeds_aceitos_e_subscribe_montado():
    # Os 5 AUD sao aceitos (universo de 25 pares) e o subscribe e montado.
    result = asyncio.run(run(connect_fn=_mock_connect([]), seconds=1,
                             out=lambda *a: None))
    assert set(result['feeds']) == set(AUDS)
    for s, f in result['feeds'].items():
        assert f.last_subscribe_requests is not None, s
        ticks = [r for r in f.last_subscribe_requests if 'ticks' in r]
        assert ticks and ticks[0]['ticks'] == s, s
    # 10 frames enviados (candle + tick por par).
    assert len(result['sent']) == 10


def test_frame_erro_cru_capturado_integralmente():
    # Um frame de erro cru (MarketIsClosed) e capturado integralmente.
    err = {'error': {'code': 'MarketIsClosed',
                     'message': 'Market is closed for this symbol'},
           'msg_type': 'buy', 'req_id': 99,
           'echo_req': {'ticks': 'frxAUDCAD'}}
    err_raw = json.dumps(err)
    frames = [json.dumps({'msg_type': 'time', 'time': 1234567890, 'req_id': 4}),
              err_raw]
    result = asyncio.run(run(connect_fn=_mock_connect(frames), seconds=1,
                             out=lambda *a: None))
    # O frame de erro cru esta em recv, integral (nao cortado).
    err_recv = [r for r in result['recv'] if 'MarketIsClosed' in r]
    assert err_recv, 'frame de erro nao capturado'
    assert err_recv[0] == err_raw, 'frame de erro cortado/alterado'
    assert 'Market is closed for this symbol' in err_recv[0]
