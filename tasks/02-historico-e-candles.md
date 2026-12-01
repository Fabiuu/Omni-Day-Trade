# Tarefa 02 — Histórico e candles

## Objetivo

Baixar o histórico de candles da Deriv para o banco, para indicadores e backtest terem massa de dados desde o início (sem esperar semanas de coleta).

## Arquivos que você pode criar/alterar

- `engine/data/deriv_client.py` (implementar `get_candles`, marcado "Tarefa 02")
- `engine/data/backfill.py` (criar)

## Implementação exata

- `DerivClient.get_candles(symbol, granularity_s, count) -> list[Candle]`: envie via `call`:
  `{"ticks_history": symbol, "adjust_start_time": 1, "count": count, "end": "latest", "granularity": granularity_s, "style": "candles"}`
  A resposta traz `candles: [{open, high, low, close, epoch}]`. Converta para `Candle` e devolva em ordem crescente de epoch. Máximo 5000 por chamada (limite da API); se `count > 5000`, faça várias chamadas andando `end` para trás (o campo `end` aceita epoch) e junte sem duplicar.
- `engine/data/backfill.py`:
  ```python
  async def backfill(client: DerivClient, db_path: str, symbols: list[str],
                     granularities_s: list[int] = [60, 300], days: int = 30) -> int:
      """Baixa `days` de candles por símbolo/granularidade e grava com db.insert_candles.
      Devolve o total gravado. Intervalo de 0.5s entre chamadas (respeito à API)."""
  ```
- `main()` no mesmo arquivo: `python -m engine.data.backfill` roda o backfill com os símbolos do `.env`.

## Critério de pronto

1. `.venv/bin/pytest tests/test_02_historico.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta.
3. `PROGRESS.md` atualizado.
