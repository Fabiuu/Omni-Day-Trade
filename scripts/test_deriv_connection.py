#!/usr/bin/env python3
"""Teste mínimo e legítimo de conectividade com a Deriv.

Abre SOMENTE o websocket público (app_id padrão 1089), envia ping e
assinatura de ticks públicos por alguns segundos. Sem token, sem ordens.
Serve para validar se o IP atual (ex.: PC residencial) é aceito pela Deriv
antes de rodar o motor inteiro.

Uso: .venv/bin/python scripts/test_deriv_connection.py
"""

import asyncio
import json
import sys
import time

import websockets

WS_URL = "wss://ws.derivws.com/websockets/v3?app_id=1089"


async def main() -> int:
    print(f"Abrindo {WS_URL} ...")
    t0 = time.monotonic()
    try:
        async with websockets.connect(WS_URL, open_timeout=15) as ws:
            t_open = time.monotonic() - t0
            print(f"OK  websocket aberto em {t_open:.2f}s")

            await ws.send(json.dumps({"ping": 1}))
            resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            if resp.get("ping") == "pong":
                print("OK  ping/pong")
            else:
                print(f"FALHA  resposta inesperada ao ping: {str(resp)[:200]}")
                return 1

            await ws.send(json.dumps({"ticks": "R_100", "subscribe": 1}))
            for i in range(2):
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                tick = msg.get("tick")
                if tick:
                    print(f"OK  tick {i + 1}: {tick.get('symbol')} = {tick.get('quote')}")
                elif msg.get("error"):
                    print(f"FALHA  erro da Deriv: {msg['error'].get('message')}")
                    return 1
            print("\nRESULTADO: conexão com a Deriv FUNCIONA a partir deste IP.")
            return 0
    except Exception as exc:  # noqa: BLE001 - diagnóstico amplo de propósito
        print(f"\nRESULTADO: FALHOU - {type(exc).__name__}: {exc}")
        print("Se o erro mencionar 520/403/Cloudflare: este IP (datacenter?) é recusado pela Deriv.")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
