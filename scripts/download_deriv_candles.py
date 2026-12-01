#!/usr/bin/env python3
"""Baixa candles da Deriv (chamada oficial ticks_history) para data/ em CSV.

Rode do PC do dono: datacenters podem ser recusados pela Deriv (HTTP 520,
observado em 2026-11-05). Não precisa de token para dados públicos.

Uso:
  .venv/bin/python scripts/download_deriv_candles.py R_100 300 5000

Detalhes da chamada: references/deriv-api.md (seção ticks_history).
IMPORTANTE: índices sintéticos (R_*) são gerados por RNG da Deriv; o histórico
longo deles não ensina padrões. Use para formato/qualidade de dados, e foque a
análise histórica em ativos reais (references/dados.md).
"""
from __future__ import annotations

import asyncio
import csv
import json
import sys
from pathlib import Path

import websockets

WS = "wss://ws.derivws.com/websockets/v3?app_id=1089"


async def main() -> None:
    symbol, granularity, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    out = Path(f"data/deriv-{symbol}-{granularity}s.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    end: str | int = "latest"
    remaining = count
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["epoch", "open", "high", "low", "close"])
        async with websockets.connect(WS) as ws:
            while remaining > 0:
                n = min(remaining, 5000)  # máximo por chamada da API
                await ws.send(json.dumps({
                    "ticks_history": symbol, "adjust_start_time": 1, "count": n,
                    "end": end, "granularity": granularity, "style": "candles",
                }))
                resp = json.loads(await ws.recv())
                if "error" in resp:
                    raise SystemExit(f"erro da API: {resp['error']}")
                candles = resp.get("candles", [])
                if not candles:
                    break
                for c in candles:
                    w.writerow([c["epoch"], c["open"], c["high"], c["low"], c["close"]])
                end = candles[0]["epoch"] - 1  # anda para trás
                remaining -= len(candles)
                print(f"{len(candles)} candles (faltam {remaining})")
                await asyncio.sleep(0.5)  # respeito à API
    print(f"gravado {out}")


if __name__ == "__main__":
    asyncio.run(main())
