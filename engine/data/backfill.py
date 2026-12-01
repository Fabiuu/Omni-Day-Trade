"""Baixa histórico de candles da Deriv para o banco local."""
from __future__ import annotations

import asyncio

from engine.config import get_settings
from engine.data.deriv_client import DerivClient
from engine.storage import db


async def backfill(
    client: DerivClient,
    db_path: str,
    symbols: list[str],
    granularities_s: list[int] = [60, 300],
    days: int = 30,
) -> int:
    """Baixa `days` de candles por símbolo/granularidade e grava no SQLite."""
    total = 0
    conn = db.connect(db_path)
    try:
        first_call = True
        for symbol in symbols:
            for granularity_s in granularities_s:
                if not first_call:
                    await asyncio.sleep(0.5)
                first_call = False
                count = days * 24 * 60 * 60 // granularity_s
                candles = await client.get_candles(symbol, granularity_s, count)
                db.insert_candles(conn, candles)
                total += len(candles)
        return total
    finally:
        conn.close()


async def _run() -> None:
    settings = get_settings()
    client = DerivClient(
        settings.deriv_ws_url, settings.deriv_app_id, settings.deriv_api_token
    )
    await client.connect()
    try:
        if client.token:
            await client.authorize()
        total = await backfill(client, settings.database_path, settings.symbols)
        print(f"Backfill concluído: {total} candles gravados.")
    finally:
        await client.close()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
