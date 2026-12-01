# v22x36o: reproduce do Stop nos AUD (read-only, sem compra, so subscribe).
# Gravador RAW: grava CADA frame enviado/recebido (req_id, msg_type, texto cru
# integral). Roteamento como a producao (ingest_time so para time, ingest_tick
# com raw JSON, ingest_candles com dict, por symbol). SEM except:pass (loga).
# Forex fecha 18-21h: rodar antes ou depois.
import asyncio, json, sys, time
from datetime import datetime, timezone
sys.path.insert(0, '.')
from websockets.asyncio.client import connect as _default_connect
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

AUDS = ['frxAUDCAD', 'frxAUDCHF', 'frxAUDJPY', 'frxAUDNZD', 'frxAUDUSD']
# Universo de 25 pares (mesmo caminho da producao): extra_symbols =
# FOREX_UNIVERSE - PAIRS (os 22 pares forex fora de PAIRS, frozenset).
EXTRA = frozenset(FOREX_UNIVERSE_20261112) - frozenset(PAIRS)

async def run(*, connect_fn, seconds=90, out=print):
    feeds = {s: ForexPublicFeed(s, duration_s=900, history_count=3,
                                extra_symbols=EXTRA) for s in AUDS}
    sent = []  # frames enviados (texto cru integral)
    recv = []  # frames recebidos (texto cru integral)
    async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25, close_timeout=5,
                          max_size=262144) as ws:
        for f in feeds.values():
            candle_req, tick_req = f.requests()
            for req in (candle_req, tick_req):
                body = json.dumps(req, allow_nan=False)
                sent.append(body)
                await ws.send(body)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), 5)
            except asyncio.TimeoutError:
                continue
            recv.append(raw)
            try:
                data = json.loads(raw)
            except Exception as e:
                out('JSON parse error: %s %s' % (type(e).__name__, str(e)[:200]))
                continue
            kind = data.get('msg_type')
            now = time.time(); mono = time.monotonic()
            if kind == 'time':
                for f in feeds.values():
                    try:
                        f.ingest_time(raw, received_epoch=now)
                    except Exception as e:
                        out('ingest_time error: %s %s' % (type(e).__name__, str(e)[:200]))
                continue
            echo = data.get('echo_req')
            symbol = (data.get('tick', {}).get('symbol') if kind == 'tick'
                      else echo.get('ticks_history') if type(echo) is dict else None)
            if type(symbol) is not str or symbol not in feeds:
                continue
            try:
                if kind == 'tick':
                    feeds[symbol].ingest_tick(raw, received_epoch=now, monotonic_now=mono)
                elif kind == 'candles':
                    feeds[symbol].ingest_candles(
                        data, datetime.fromtimestamp(now, timezone.utc))
            except Exception as e:
                out('ingest error (%s %s): %s %s' % (
                    kind, symbol, type(e).__name__, str(e)[:200]))
    out('=== FRAMES ENVIADOS (%d) ===' % len(sent))
    for body in sent:
        out('SENT: %s' % body)
    out('=== FRAMES RECEBIDOS (%d) ===' % len(recv))
    for raw in recv:
        out('RECV: %s' % raw)
    for s, f in feeds.items():
        out('=== %s ===' % s)
        out('last_subscribe_requests: %s' % json.dumps(f.last_subscribe_requests, default=str))
        out('last_stop_response: %s' % json.dumps(f.last_stop_response, default=str))
        out('stopped_reason: %s' % f.stopped_reason)
    return dict(sent=sent, recv=recv, feeds=feeds)

def main():
    asyncio.run(run(connect_fn=_default_connect))

if __name__ == '__main__':
    main()
