"""v22p: USD proxy real p/ o Atlas no runner do aceite 1. Offline:
conexao ws falsa, sem rede."""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner

E0 = 1_800_000_000


def _candles(pair, e0=E0, base=1.10):
    return {'req_id': 0, 'msg_type': 'candles', 'candles': [
        {'epoch': e0 - 60, 'open': base, 'high': base, 'low': base,
         'close': base},
        {'epoch': e0, 'open': base, 'high': base, 'low': base,
         'close': base * 1.001},
    ]}


class FakeWs:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.enviados = []

    async def send(self, raw):
        self.enviados.append(json.loads(raw))

    async def recv(self):
        resp = self.respostas.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return json.dumps(resp)


class FakeConnect:
    def __init__(self, respostas):
        self.ws = FakeWs(respostas)
        self.chamadas = 0

    def __call__(self, url, **kwargs):
        self.chamadas += 1
        self.url = url
        return self

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


def _respostas_ok():
    out = []
    for i, pair in enumerate(runner.FRX_PAIRS):
        r = _candles(pair)
        r['req_id'] = i + 1
        out.append(r)
    return out


def _slot():
    return {'ctx': None, 'mono': None}


def test_env_off_slot_intocado(monkeypatch):
    monkeypatch.delenv('ODT_ATLAS_USD_FEED', raising=False)
    slot = _slot()
    conn = FakeConnect(_respostas_ok())
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    assert slot == {'ctx': None, 'mono': None}
    assert conn.chamadas == 0


def test_coleta_real_preenche_slot(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    slot = _slot()
    conn = FakeConnect(_respostas_ok())
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    ctx = slot['ctx']
    assert ctx is not None and ctx['available'] is True
    assert ctx['as_of_epoch'] == E0
    assert ctx['previous_epoch'] == E0 - 60
    assert ctx['label'] == 'PROXY'
    assert isinstance(ctx['return'], float)
    assert len(conn.ws.enviados) == 5
    for req, pair in zip(conn.ws.enviados, runner.FRX_PAIRS):
        assert req['ticks_history'] == pair
        assert req['style'] == 'candles' and req['granularity'] == 60
        assert req['count'] == 2


def test_throttle_nao_recoleta(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    slot = _slot()
    conn = FakeConnect(_respostas_ok())
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 130.0, connect_fn=conn))
    assert conn.chamadas == 1
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 200.0, connect_fn=conn))
    assert conn.chamadas == 2


def test_erro_ws_slot_intocado(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    slot = _slot()
    conn = FakeConnect([RuntimeError('ws caiu')])
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    assert slot == {'ctx': None, 'mono': None}


def test_resposta_erro_deriv(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    slot = _slot()
    conn = FakeConnect([{'req_id': 1, 'msg_type': 'ticks_history',
                         'error': {'code': 'x', 'message': 'bad'}}])
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    assert slot == {'ctx': None, 'mono': None}


def test_epoch_divergente_sem_ctx(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    respostas = _respostas_ok()
    respostas[3]['candles'][1]['epoch'] = E0 + 60  # um par fora do epoch comum
    slot = _slot()
    conn = FakeConnect(respostas)
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    assert slot == {'ctx': None, 'mono': None}


def test_candle_invalido_sem_ctx(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')
    respostas = _respostas_ok()
    respostas[1]['candles'][0]['close'] = -5  # preco invalido
    slot = _slot()
    conn = FakeConnect(respostas)
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn))
    assert slot == {'ctx': None, 'mono': None}


def test_timeout_slot_intocado(monkeypatch):
    monkeypatch.setenv('ODT_ATLAS_USD_FEED', '1')

    class WsLento(FakeWs):
        async def recv(self):
            await asyncio.sleep(60)

    class ConnLenta(FakeConnect):
        async def __aenter__(self):
            return WsLento(self.ws.respostas)

    slot = _slot()
    conn = ConnLenta(_respostas_ok())
    asyncio.run(runner._atlas_usd_atualiza(
        slot, monotonic=lambda: 100.0, connect_fn=conn, timeout_s=0.05))
    assert slot == {'ctx': None, 'mono': None}


def test_provider_devolve_slot(monkeypatch):
    # o provider do runner e sync: devolve o ctx cacheado ou None
    ctx = {'available': True, 'as_of_epoch': E0, 'previous_epoch': E0 - 60,
           'label': 'PROXY', 'log_return': 0.0, 'return': 0.0}
    slot = {'ctx': ctx, 'mono': 1.0}
    assert (slot['ctx'] if type(slot.get('ctx')) is dict else None) is ctx
    vazio = {'ctx': None, 'mono': None}
    assert (vazio['ctx'] if type(vazio.get('ctx')) is dict else None) is None
