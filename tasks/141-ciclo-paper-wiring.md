# Tarefa 141 — Wiring do ciclo paper no orchestrator

Base: main 8ae0211 (1569 testes do dev). Worktree/branch própria.

## Peças
- `engine/jobs/paper_cycle.py` (PaperCycle): decisão aprovada -> posição paper
  pendente (tabela paper_positions, nova) + uma linha de memória por voto de
  agente, TODAS com escopo JSON `provenance_class=paper_price_proxy`,
  `environment=paper` — escopo separado do contrato demo confirmado. Ticks já
  gravados (tabela ticks) fecham posições vencidas via reconciliador (T140);
  outcomes marcam a memória proxy e alimentam o scorecard (T138). Sem Deriv,
  sem ordem, sem IA.
- `engine/orchestrator.py` (só aditivo): parâmetro opcional `paper_cycle`;
  reconciliação no início de run_cycle; registro da posição após decisão
  aprovada (spot de entrada = último tick <= epoch do sinal). Falhas do ciclo
  paper são logadas e nunca afetam a decisão.
- Scorecard T138 corrigido conforme revisão: chave completa
  (agent, symbol, direction, duration_s, broker, product, environment,
  provenance) + validações numéricas fail-closed (ambiente ∈
  demo/paper/backtest, payout plausível, resultado não anterior à decisão,
  duração positiva). Sem promoção de pesos por essa estatística.
- CLI `scripts/run_evidence_scorecard.py` lê o escopo por linha; linha sem
  escopo legível não entra no placar.

## Salvaguardas
- Resultado por preço é proxy (proxy=True, calibrated=False) e NUNCA passa
  por memory_runtime.mark_verified_journal_outcomes (exige
  confirmed_demo_contract com evidência completa de broker).
- Reflexão/lições continuam bloqueadas para escopo proxy.
- Não toca coletores novos do dev nem memory_runtime.py.

## Testes
69 verdes (134-141 + 07) sobre main 8ae0211. Suíte completa fica para o
Codespace (Python 3.12/pandas-ta).
