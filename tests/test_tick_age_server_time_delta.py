import json
import pytest
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS, time_request
from engine.data.current_public_stream import StreamStopped

NOW = 1700000040  # divisivel por 60

def tick(f, epoch=NOW):
    return dict(msg_type='tick', req_id=2, echo_req=f.requests()[1],
                subscription=dict(id='fixture'),
                tick=dict(symbol=f.config.symbol, epoch=epoch, quote=1.2))

def time_resp(f, server_epoch):
    return dict(msg_type='time', req_id=4, echo_req=time_request(),
                time=server_epoch)

def test_future_tick_accepted_with_server_reference():
    # Repro do smoke do Driver (02:07): PC ~0,7s ATRASADO do servidor; o
    # tick "adiantado" -0,7s era recusado como tick_age. Com o offset do
    # servidor medido via `time` publico, o mesmo tick e aceito.
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW + 1)), received_epoch=NOW)
    f.ingest_tick(json.dumps(tick(f, NOW + 1)), received_epoch=NOW,
                  monotonic_now=100)
    assert f.ticks[-1][0] == NOW + 1

def test_future_tick_up_to_2s_boundary_accepted():
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)
    f.ingest_tick(json.dumps(tick(f, NOW + 2)), received_epoch=NOW,
                  monotonic_now=100)
    assert f.ticks[-1][0] == NOW + 2

def test_future_tick_beyond_2s_rejected():
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)
    with pytest.raises(StreamStopped) as e:
        f.ingest_tick(json.dumps(tick(f, NOW + 3)), received_epoch=NOW,
                      monotonic_now=100)
    assert e.value.args == ('tick_age',)

def test_old_tick_over_60s_still_rejected():
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)
    with pytest.raises(StreamStopped) as e:
        f.ingest_tick(json.dumps(tick(f, NOW - 61)), received_epoch=NOW,
                      monotonic_now=100)
    assert e.value.args == ('tick_age',)

def test_large_negative_delta_still_rejected():
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)
    with pytest.raises(StreamStopped) as e:
        f.ingest_tick(json.dumps(tick(f, NOW + 10)), received_epoch=NOW,
                      monotonic_now=100)
    assert e.value.args == ('tick_age',)

def test_without_server_time_strict_behavior_kept():
    # Sem resposta de time: guardrail ESTRITO atual (qualquer futuro recusado).
    f = ForexPublicFeed(PAIRS[0])
    with pytest.raises(StreamStopped) as e:
        f.ingest_tick(json.dumps(tick(f, NOW + 1)), received_epoch=NOW,
                      monotonic_now=100)
    assert e.value.args == ('tick_age',)

def test_clock_offset_beyond_5s_stops():
    f = ForexPublicFeed(PAIRS[0])
    with pytest.raises(StreamStopped) as e:
        f.ingest_time(json.dumps(time_resp(f, NOW + 6)), received_epoch=NOW)
    assert e.value.args == ('clock_offset',)

def test_time_response_correlation_enforced():
    f = ForexPublicFeed(PAIRS[0])
    bad = time_resp(f, NOW); bad['req_id'] = 999
    with pytest.raises(StreamStopped) as e:
        f.ingest_time(json.dumps(bad), received_epoch=NOW)
    assert e.value.args == ('response_correlation',)

def test_time_response_identity_enforced():
    f = ForexPublicFeed(PAIRS[0])
    bad = time_resp(f, 'nope')
    with pytest.raises(StreamStopped) as e:
        f.ingest_time(json.dumps(bad), received_epoch=NOW)
    assert e.value.args == ('server_time_identity',)

def test_snapshot_tick_age_uses_server_reference():
    # Tick aceito via offset NAO aparece "futuro" no snapshot.
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW + 1)), received_epoch=NOW)
    f.ingest_tick(json.dumps(tick(f, NOW + 1)), received_epoch=NOW,
                  monotonic_now=100)
    assert f.snapshot(NOW, 100)['tick_age_s'] == 0


# ---------- v2: handshake VALIDADO + semantica coerente snapshot ----------

def test_snapshot_available_with_future_tick_within_tolerance():
    # Tick aceito a -2s na referencia do servidor: feed DISPONIVEL (ingest e
    # snapshot coerentes), com candles validos. Repro do Driver no v1:
    # tick aceito com delta -2 dava snapshot_status unavailable.
    from datetime import datetime, timezone
    f = ForexPublicFeed(PAIRS[0])
    epoch = NOW - NOW % 60
    candles = dict(msg_type='candles', req_id=1, echo_req=f.requests()[0],
                   candles=[dict(epoch=e, open=1., high=2., low=.5, close=1.1)
                            for e in (epoch - 120, epoch - 60, epoch)])
    f.ingest_candles(candles, datetime.fromtimestamp(NOW, timezone.utc))
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)  # offset 0
    f.ingest_tick(json.dumps(tick(f, NOW + 2)), received_epoch=NOW,
                  monotonic_now=100)  # 2s "no futuro"
    s = f.snapshot(NOW, 100)
    assert s['tick_age_s'] == -2
    assert s['snapshot_status'] == 'available'  # NAO esconde: -2 e valido


def test_snapshot_unavailable_beyond_future_tolerance():
    # Alem de -2s o INGEST ja recusa; e um tick_age alem da tolerancia nunca
    # aparece como disponivel (sem esconder dado invalido).
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW)
    with pytest.raises(StreamStopped):
        f.ingest_tick(json.dumps(tick(f, NOW + 3)), received_epoch=NOW,
                      monotonic_now=100)


def test_runner_snapshot_gate_future_tick():
    # Gate do runner (_snapshot_available) coerente: -2 disponivel, -3 nao.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'aceite_1_live_demo', 'scripts/aceite_1_live_demo.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    base = dict(snapshot_status='available', market_status='open',
                candle_channel_age_s=3, candle_age_s=3)
    # COM offset do servidor na view: -2 disponivel, -3 nao, 61 nao.
    assert mod._snapshot_available(dict(base, tick_age_s=-2,
                                        server_offset_s=0.8)) is True
    assert mod._snapshot_available(dict(base, tick_age_s=-3,
                                        server_offset_s=0.8)) is False
    assert mod._snapshot_available(dict(base, tick_age_s=61,
                                        server_offset_s=0.8)) is False
    # SEM offset (contrato legado): qualquer futuro = replay/adulterado.
    assert mod._snapshot_available(dict(base, tick_age_s=-1)) is False


# ---------- v2: handshake do pump (time VALIDADO antes das assinaturas) ----

import asyncio as _asyncio


class _PumpWS:
    """WS falso minimo para o handshake: responde na ordem dada."""

    def __init__(self, frames, stop_flag, stop_on_empty=True):
        self.frames = list(frames)
        self.sent = []
        self.stop_flag = stop_flag
        self.stop_on_empty = stop_on_empty

    async def send(self, text):
        self.sent.append(text)

    async def recv(self):
        if not self.frames:
            if self.stop_on_empty:
                self.stop_flag['stop'] = True
            raise _asyncio.TimeoutError()
        return self.frames.pop(0)


class _PumpConnect:
    def __init__(self, ws):
        self.ws = ws

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


def _sched_frames(symbol):
    from datetime import datetime as dt, timedelta as td, timezone as tz
    base = dt.now(tz.utc).date()
    out = []
    for i in range(4):
        day = (base - td(days=i)).isoformat()
        out.append(json.dumps(dict(
            msg_type='trading_times', req_id=16 + i,
            echo_req=dict(trading_times=day, req_id=16 + i),
            trading_times=dict(markets=[dict(submarkets=[dict(symbols=[
                dict(underlying_symbol=symbol,
                     times=dict(open=['00:00:00'], close=['23:59:59'],
                                settlement='23:59:59'))])])]))))
    out.append(json.dumps(dict(
        msg_type='active_symbols', req_id=20,
        echo_req=dict(active_symbols='brief', req_id=20),
        active_symbols=[dict(symbol=symbol, exchange_is_open=1)])))
    return out


def _time_frame(offset=0):
    import time as _t
    return json.dumps(dict(msg_type='time', req_id=4,
                           echo_req=dict(time=1, req_id=4),
                           time=int(_t.time()) + offset))


def _load_runner():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'aceite_1_live_demo', 'scripts/aceite_1_live_demo.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pump_validates_time_before_subscriptions():
    # Ordem: agenda -> time VALIDADO -> assinaturas; offset medido.
    runner = _load_runner()
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    stop_flag = {'stop': False}
    ws = _PumpWS(_sched_frames('frxEURUSD') + [_time_frame()], stop_flag)
    _asyncio.run(runner._feed_pump(
        {'frxEURUSD': feed}, stop_flag,
        connect=lambda *a, **k: _PumpConnect(ws), poll_s=0.01))
    sent = [json.loads(s) for s in ws.sent]
    assert all('trading_times' in s for s in sent[0:4])
    assert 'active_symbols' in sent[4]
    assert sent[5] == {'time': 1, 'req_id': 4}
    assert 'ticks_history' in sent[6] and 'ticks' in sent[7]
    assert feed.server_offset_s is not None  # offset medido no handshake


def test_pump_fails_closed_without_time_response():
    # Sem resposta de time: NENHUMA assinatura enviada (barreira real).
    runner = _load_runner()
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    stop_flag = {'stop': False}
    ws = _PumpWS(_sched_frames('frxEURUSD'), stop_flag,
                 stop_on_empty=False)  # sem time; conexao SEGURA aberta
    mono = iter(range(0, 100000, 20))  # deadline do handshake estoura ja
    try:
        _asyncio.run(runner._feed_pump(
            {'frxEURUSD': feed}, stop_flag,
            connect=lambda *a, **k: _PumpConnect(ws), poll_s=0.01,
            monotonic=lambda: next(mono)))
        raised = None
    except ValueError as e:
        raised = str(e)
    assert raised == 'server_time_handshake'
    sent = [json.loads(s) for s in ws.sent]
    assert not any('ticks' in s or 'ticks_history' in s for s in sent)


def test_pump_rejects_out_of_order_tick_in_handshake():
    # Resposta FORA DE ORDEM (tick antes da validacao do time) = violacao de
    # protocolo, fail-closed; nenhuma assinatura sai.
    runner = _load_runner()
    feed = ForexPublicFeed('frxEURUSD', duration_s=2100, history_count=3)
    stop_flag = {'stop': False}
    frames = _sched_frames('frxEURUSD') + [
        json.dumps(dict(msg_type='tick', req_id=2,
                        tick=dict(symbol='frxEURUSD', epoch=1, quote=1.1),
                        echo_req=dict(ticks='frxEURUSD', req_id=2)))]
    ws = _PumpWS(frames, stop_flag)
    try:
        _asyncio.run(runner._feed_pump(
            {'frxEURUSD': feed}, stop_flag,
            connect=lambda *a, **k: _PumpConnect(ws), poll_s=0.01))
        raised = None
    except ValueError as e:
        raised = str(e)
    assert raised is not None and 'handshake_unexpected_frame' in raised
    sent = [json.loads(s) for s in ws.sent]
    assert not any('ticks' in s or 'ticks_history' in s for s in sent)

def test_truncation_integer_epoch_fractional_local():
    # o dono/assistente e registro: o epoch do tick Deriv vem em segundos
    # INTEIROS (truncado) e o relogio local tem fracao, entao o delta oscila
    # ate ~1s mesmo com relogio certo; offset real medido ~0,85s em slew.
    # Cenario: servidor e local perfeitamente sincronizados; resposta de time
    # inteira recebida com local fracionario; tick com epoch truncado.
    f = ForexPublicFeed(PAIRS[0])
    base = NOW + 0.0  # base inteira conhecida
    # Handshake: servidor responde int(base+1); local recebe em base+1.999.
    # offset medido = int - fracionario = -0.999 (truncagem da resposta).
    f.ingest_time(json.dumps(time_resp(f, int(base + 1))),
                  received_epoch=base + 1.999)
    # Tick com epoch truncado int(base+2), recebido em base+2.05:
    # delta corrigido = 2.05 - 0.999 - 2 = -0.949 (~1s de oscilacao).
    f.ingest_tick(json.dumps(tick(f, int(base + 2))),
                  received_epoch=base + 2.05, monotonic_now=100)
    assert f.ticks[-1][0] == int(base + 2)
    from datetime import datetime, timezone
    epoch = NOW - NOW % 60
    candles = dict(msg_type='candles', req_id=1, echo_req=f.requests()[0],
                   candles=[dict(epoch=e, open=1., high=2., low=.5, close=1.1)
                            for e in (epoch - 120, epoch - 60, epoch)])
    f.ingest_candles(candles, datetime.fromtimestamp(NOW, timezone.utc))
    snap = f.snapshot(base + 2.05, 100)
    assert snap['server_offset_s'] == pytest.approx(-0.999)
    assert snap['tick_age_s'] == pytest.approx(-0.949)
    assert snap['snapshot_status'] == 'available'

def test_truncation_floor_boundary_2s():
    # Piso -2s apos a referencia do servidor: cobre truncagem dupla (~-1s)
    # SOMADA ao slew do relogio local (registro: offset real ~0,85s
    # caindo devagar). No limite exato -2,0: aceito; -2,001: rejeitado.
    f = ForexPublicFeed(PAIRS[0])
    f.ingest_time(json.dumps(time_resp(f, NOW)), received_epoch=NOW + 0.999)
    # offset medido = -0.999; tick epoch inteiro recebido 1.0s "antes":
    # delta corrigido = -1.0 - 0.999 = -1.999 (dentro do piso -2).
    f.ingest_tick(json.dumps(tick(f, NOW)), received_epoch=NOW - 1.0,
                  monotonic_now=100)
    assert f.ticks[-1][0] == NOW
    g = ForexPublicFeed(PAIRS[0])
    g.ingest_time(json.dumps(time_resp(g, NOW)), received_epoch=NOW + 0.999)
    with pytest.raises(StreamStopped) as e:
        # delta corrigido = -1.002 - 0.999 = -2.001: alem do piso, fail-closed.
        g.ingest_tick(json.dumps(tick(g, NOW)), received_epoch=NOW - 1.002,
                      monotonic_now=100)
    assert e.value.args == ('tick_age',)
