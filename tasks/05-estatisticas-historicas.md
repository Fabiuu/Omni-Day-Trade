# Tarefa 05 — Estatísticas históricas pré-computadas

## Objetivo

Pré-computar offline o que a IA precisaria "descobrir": tabelas regime × hora × ativo e um recuperador de situações parecidas. Os agentes (tarefa 07) recebem **10 a 20 números** por candidato, nunca dados crus.


## Arquivos que você pode criar/alterar

- `engine/stats/__init__.py` e `engine/stats/history.py` (criar)
- `engine/storage/schema.sql` (pode ADICIONAR a tabela `stats_regime_hour`; não altere as existentes)

## Implementação exata

- Nova tabela:
  ```sql
  CREATE TABLE IF NOT EXISTS stats_regime_hour (
      symbol TEXT NOT NULL, regime TEXT NOT NULL, hour_utc INTEGER NOT NULL,
      samples INTEGER NOT NULL, wins INTEGER NOT NULL,
      PRIMARY KEY (symbol, regime, hour_utc)
  );
  ```
  "Vitória" histórica = direção do candle seguinte igual à direção medida (fechamento atual vs. próximo), computada sobre candles reais.
- `engine/stats/history.py`:
  ```python
  def compute_regime_hour_table(conn, symbol: str, granularity_s: int = 300) -> int:
      """Percorre os candles do banco (ou de um CSV via load_csv_candles), classifica
      regime com signals.detect_regime em janelas de 50 candles, e acumula
      (regime, hora UTC) -> samples/wins. Upsert na tabela. Devolve n de linhas."""

  def load_csv_candles(path: str, symbol: str, granularity_s: int = 60) -> list[Candle]:
      """Lê CSV no formato da amostra (open_time_ms, open..close) ou do banco."""

  def similar_situations(candles: list[Candle], k: int = 20) -> dict:
      """Vizinhos mais próximos do candle atual no vetor
      [rsi_14, adx_14, atr_14/close, ema_20-ema_50] (z-score). Devolve:
      {n, win_rate_up, win_rate_down, avg_move_next, regime, hour_utc} —
      é esse dict de 10-20 números que alimenta o contexto dos agentes."""
  ```
- Testes: tabela calculada sobre a amostra real gera linhas coerentes (samples somam o esperado); `similar_situations` devolve as chaves acima com `n <= k`.

## Critério de pronto

1. `.venv/bin/pytest tests/test_05_estatisticas.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta. 3. `PROGRESS.md` atualizado.
