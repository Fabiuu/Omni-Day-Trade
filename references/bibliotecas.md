# Bibliotecas — uso mínimo necessário (versões fixadas em requirements.txt)

Verificado no PyPI em 2026-11-05. Não adicionar outras dependências.

## websockets 17.4 — cliente WebSocket (asyncio)

```python
import websockets, json
async with websockets.connect(url) as ws:
    await ws.send(json.dumps({"ping": 1}))
    resp = json.loads(await ws.recv())
```
- Servidor (só nos testes): `websockets.serve(handler, host, port)` — ver `tests/conftest.py`.
- Docs: https://websockets.readthedocs.io/

## pydantic-settings 2.16.2 — configuração

Já usada em `engine/config.py` (padrão `BaseSettings` + `.env`). Não reinventar.

## pandas 2.3.3 + pandas-ta 0.4.71b0 — indicadores (tarefa 03)

pandas-ta exige Python ≥ 3.12 (metadata do PyPI, 2026-11-05) e puxa numba 0.61.2.
```python
import pandas as pd, pandas_ta as ta
df = pd.DataFrame(candles)  # colunas em minúsculas: open, high, low, close
df.ta.rsi(length=14, append=True)              # coluna RSI_14
df.ta.macd(fast=12, slow=26, signal=9, append=True)  # MACD_12_26_9, MACDs_..., MACDh_...
df.ta.bbands(length=20, std=2, append=True)    # BBU_20_2.0, BBM_..., BBL_...
df.ta.atr(length=14, append=True)              # ATRr_14
df.ta.ema(length=20, append=True)              # EMA_20
df.ta.adx(length=14, append=True)              # ADX_14
```
- Docs: https://github.com/twopirllc/pandas-ta (MIT)

- Pesado (puxa torch): instalar só quando a tarefa chegar; seguir o README oficial da versão fixada.

## fastapi 0.162.0 + uvicorn 0.54.0 — API do painel (tarefa 11)

```python
from fastapi import FastAPI
app = FastAPI()
# rodar: .venv/bin/uvicorn engine.api.main:app --port 8000
# testar sem rede: from fastapi.testclient import TestClient
```

## httpx 0.28.1 — HTTP assíncrono (RSS, tarefa 04)

```python
import httpx
async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "robo-day-trade/0.1"}) as c:
    r = await c.get(url); r.raise_for_status()
```

## pytest 9.2.0 + pytest-asyncio 1.4.1.post1

`pytest.ini` já está em `asyncio_mode = auto`: testes `async def` rodam direto.
