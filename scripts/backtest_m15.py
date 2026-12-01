"""CLI do backtest M15 (item 6). Somente leitura; sem rede por padrao.

  python scripts/backtest_m15.py --candles-dir <pasta com <par>.json>
      [--payouts arq.json] [--payout 0.85] [--stake 1]
      [--grafico-ultimas N] [--json]

--coleta-publica baixa ~5000 velas M15 por par pelo WS publico da Deriv
(read-only, sem token) e as grava SO em --candles-dir (cache proprio do
backtest, nunca em agents-memory).
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.backtest import backtest_m15 as bt  # noqa: E402

WS = 'wss://ws.derivws.com/websockets/v3?app_id=1089'


async def _coleta(symbols, destino):
    from websockets.asyncio.client import connect
    Path(destino).mkdir(parents=True, exist_ok=True)
    for s in symbols:
        req = {'ticks_history': s, 'adjust_start_time': 1, 'count': 5000,
               'end': 'latest', 'granularity': 900, 'style': 'candles'}
        async with connect(WS, open_timeout=25, max_size=4194304) as ws:
            await ws.send(json.dumps(req))
            resp = json.loads(await ws.recv())
        rows = resp.get('candles') if type(resp) is dict else None
        if type(rows) is list and len(rows) > 201:
            fecha = [[r['epoch'], r['open'], r['high'], r['low'], r['close']]
                     for r in rows[:-1]]
            (Path(destino) / ('%s.json' % s)).write_text(json.dumps(fecha))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--candles-dir', required=True)
    ap.add_argument('--payouts')
    ap.add_argument('--payout', type=float, default=bt.PAYOUT_PADRAO)
    ap.add_argument('--stake', type=float, default=bt.STAKE_PADRAO)
    ap.add_argument('--grafico-ultimas', type=int, default=0)
    ap.add_argument('--coleta-publica', default='',
                    help='lista de pares separados por virgula')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    if a.coleta_publica:
        asyncio.run(_coleta([s for s in a.coleta_publica.split(',') if s],
                            a.candles_dir))
    payouts = None
    if a.payouts:
        try:
            payouts = json.loads(Path(a.payouts).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            payouts = None
    r = bt.roda(bt.carrega_dir(a.candles_dir), payouts=payouts,
                payout=a.payout, stake=a.stake,
                grafico_ultimas=a.grafico_ultimas)
    print(json.dumps(r, sort_keys=True) if a.json else bt.texto(r))
    return 0


if __name__ == '__main__':
    sys.exit(main())
