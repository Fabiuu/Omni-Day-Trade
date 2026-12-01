# Tarefa 08 — Gerente de risco

## Objetivo

As regras duras que nenhum agente quebra: limites de valor, perda e frequência, parada por sequência, dimensionamento por simulação de perdas.

## Arquivos que você pode criar/alterar

- `engine/risk/manager.py` (implementar)
- `tests/test_08_risco.py` (criar)

## Implementação exata

- `RiskManager.check(decision, day) -> (bool, list[str])` — reprova com motivo em português se qualquer um valer:
  - `day.daily_loss >= limits.max_daily_loss_pct * day.bankroll` → "perda máxima do dia atingida";
  - `day.consecutive_losses >= limits.max_consecutive_losses` → "sequência de perdas no limite";
  - `day.trades_today >= limits.max_trades_per_day` → "máximo de operações do dia";
  - `decision.stake > limits.max_stake_pct * day.bankroll` → "valor da entrada acima do limite";
  - `decision.stake <= 0` → "valor inválido".
- `size_stake(bankroll)`: `max_stake_pct * bankroll`, arredondado para 2 casas, mínimo 0.35 (menor aposta comum na demo da Deriv; confirmar na conta).
- `simulate_worst_streak(win_rate, n_trades, simulations=10_000) -> int`: Monte Carlo com `random.Random(42)`; devolve o percentil 95 da pior sequência de perdas. Uso: se `size_stake * worst_streak > 20% da banca`, reduzir o percentual por entrada e registrar no journal.
- Regra de disciplina (do dono): mudança de limite depois de sequência de perdas passa por lembrete de reflexão — implementar como função pura:
  ```python
  def discipline_reminder(old: RiskLimits, new: RiskLimits, day: DayState) -> str | None:
      """Se a mudança afrouxa limites e day.consecutive_losses > 0, devolve o texto
      do lembrete; senão None. A decisão final é sempre do dono."""
  ```
- Testes: cada limite individual dispara o veto correto; `simulate_worst_streak(0.56, 300)` fica entre 5 e 12; lembrete aparece só quando deve.

## Critério de pronto

1. `.venv/bin/pytest tests/test_08_risco.py -q` passa. 2. `.venv/bin/pytest -q` limpo. 3. `PROGRESS.md` atualizado.
