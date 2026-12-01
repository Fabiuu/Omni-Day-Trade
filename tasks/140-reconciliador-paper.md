# Tarefa 140 — Reconciliador de decisões paper pelo preço

Fecha o ciclo de simulação sem NENHUMA chamada à Deriv e sem ordem: decisão
simulada vira win/loss/void comparando spot de entrada com spot no vencimento
(entry_ts + duration_s), via fonte de preço injetada (ticks/candles já
gravados). Empate exato = void (conservador). Janela de tolerância de 5s para
casar o tick do vencimento; sem preço disponível, a posição segue pendente.

- `engine/agents/paper_reconciler.py`: puro, sem IO; `reconcile` e
  `reconcile_many`.
- Todo PaperOutcome sai marcado `proxy=True, calibrated=False`: simulação por
  preço não é resultado de contrato real e não promove peso.
- Gravação na memória/placar fica no PR de wiring do orchestrator.
- `tests/test_140_paper_reconciler.py`: 10 testes.
