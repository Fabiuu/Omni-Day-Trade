# Tarefa 03 — Indicadores e detector de regime

## Objetivo

Transformar candles em números: o conjunto fixo de indicadores e a classificação do cenário. Sem IA aqui: só pandas/pandas-ta.

## Arquivos que você pode criar/alterar

- `engine/signals/indicators.py` (implementar)
- `tests/test_03_indicadores.py` (criar)

## Implementação exata

- `compute_indicators(candles) -> dict[str, float]`: monte um DataFrame com colunas `open, high, low, close` (nomes em minúsculas, index por epoch), na ordem crescente, e calcule com pandas-ta (uso em `references/bibliotecas.md`): `rsi(14)`, `macd(12,26,9)`, `bbands(20,2)`, `atr(14)`, `ema(20)`, `ema(50)`, `adx(14)`. Devolva o ÚLTIMO valor de cada um, com as chaves de `INDICATOR_NAMES` (já definidas no módulo). Exija pelo menos 50 candles; com menos, levante `ValueError("poucos candles")`.
- `detect_regime(candles, indicators) -> Regime` (regras fixas):
  - `VOLATILE` se `atr_14 / close > limiar_vol_extrema(granularity_s)`
    (fonte unica em `engine/signals/indicators.py`: 0,0022 em M15,
    percentil 99,9 real de 25 pares forex em 12 meses, escalado por
    `sqrt(granularidade/900)`; o 0,004 antigo ficava acima do maximo
    real observado e a faixa era vazia);
  - senão `TREND` se `adx_14 >= 25` e `ema_20 != ema_50`;
  - senão `SIDEWAYS`.
- Testes novos (`tests/test_03_indicadores.py`): série sintética em tendência de alta (preço subindo com ruído pequeno e semente fixa) deve dar `Regime.TREND`; série lateral deve dar `Regime.SIDEWAYS`; todas as chaves de `INDICATOR_NAMES` presentes e finitas.

## Critério de pronto

1. `.venv/bin/pytest tests/test_03_indicadores.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta. 3. `PROGRESS.md` atualizado.
