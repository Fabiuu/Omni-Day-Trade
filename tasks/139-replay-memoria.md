# Tarefa 139 — Replay temporal do scorecard

Recalcula o scorecard (tarefa 138) em cada corte temporal, como um backtest:
em cada corte só entram decisões cujo resultado E cujo registro já existiam
naquele instante. Prova por construção a ausência de lookahead e de vazamento
por backfill tardio, e mostra a evolução da evidência/multiplicador de cada
produto ao longo do tempo.

- `engine/agents/memory_replay.py`: `replay_cuts` (cortes explícitos ou por
  step_s) e `multiplier_series` (evolução do multiplicador de um produto).
- Determinístico, sem IA, sem rede, diagnóstico sombra.
- `tests/test_139_memory_replay.py`: 6 testes (cortes, lookahead, backfill,
  evolução do multiplicador).
