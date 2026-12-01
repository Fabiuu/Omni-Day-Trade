"""Tarefa 02: histórico e candles. Falha até a tarefa ser implementada."""
from engine.data.deriv_client import DerivClient


async def test_get_candles_ordem_e_quantidade(fake_deriv_url):
    client = DerivClient(ws_url=fake_deriv_url, app_id=1089)
    await client.connect()
    try:
        candles = await client.get_candles("R_100", granularity_s=300, count=10)
        assert len(candles) == 10
        assert all(c.symbol == "R_100" and c.granularity_s == 300 for c in candles)
        epochs = [c.epoch for c in candles]
        assert epochs == sorted(epochs)
        assert all(c.high >= c.low for c in candles)
    finally:
        await client.close()
