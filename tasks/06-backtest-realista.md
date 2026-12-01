# Tarefa 06 — Backtest realista sobre dados próprios

## Objetivo

Medir se uma estratégia tem vantagem real antes de qualquer operação: simulação com atraso e diferença de preço, validação walk-forward, comparação com robô aleatório e intervalo de confiança.

## Arquivos que você pode criar/alterar

- `engine/backtest/__init__.py` e `engine/backtest/runner.py` (criar)
- `tests/test_06_backtest.py` (criar)

## Implementação exata

- Use **backtesting.py como ferramenta separada** (AGPL-3.0: instale à parte, nunca copie código — ver `references/repositorios.md`) OU um laço próprio simples sobre a tabela `candles`. Recomendado neste estágio: laço próprio (o núcleo da simulação é nosso).
- `BacktestRunner`:
  ```python
  @dataclass(frozen=True)
  class SimResult:
      trades: int; wins: int; win_rate: float
      ci_low: float; ci_high: float   # IC de 95% (Wilson)
      beats_random: bool; beats_break_even: bool

  class BacktestRunner:
      def __init__(self, db_path: str, delay_ms: int = 500, slippage_pips: float = 1.0) -> None
      def run(self, strategy, symbol: str, granularity_s: int,
              start_epoch: int, end_epoch: int, payout: float, duration_s: int) -> SimResult
      def run_random_baseline(self, ..., seed: int = 42) -> SimResult
      def run_walk_forward(self, strategy, windows: list[tuple[int, int]]) -> list[SimResult]
  ```
- Execução realista: a entrada acontece `delay_ms` depois do sinal e a `slippage_pips` pips contra a entrada; o resultado sai do candle de fechamento do prazo.
- Estratégia de teste nos testes: uma função trivial (ex.: entra CALL se fechou acima da abertura) para validar o motor de simulação; e o baseline aleatório com semente fixa deve ficar perto de 50% em amostra grande.
- IC de Wilson: implementação própria curta (fórmula padrão) — não adicionar dependência.
- Reprodutibilidade: grave no `journal` (kind `"backtest"`) a configuração usada e a versão do código (`git rev-parse HEAD` se houver).

## Critério de pronto

1. `.venv/bin/pytest tests/test_06_backtest.py -q` passa (inclui: IC contém a taxa real em caso sintético conhecido; baseline aleatório ~50% ± 5 p.p. em 1000 trades com semente fixa).
2. `.venv/bin/pytest -q` sem erros de coleta. 3. `PROGRESS.md` atualizado.
