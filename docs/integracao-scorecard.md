# Guia de integração — scorecard de evidência (tarefa 138)

Para quem for fazer o wiring no orquestrador (dev principal ou PR futuro).

## 1. Registrar duration_s na memória
`AgentMemoryStore.store_decision` não grava a duração do contrato. Adicionar
coluna `duration_s INTEGER` em `agent_memory` (migração: `ALTER TABLE`), passar
a duração do sinal no `store_decision` e incluir no SELECT de
`_rows_to_entries`. Até lá, `from_memory_entries` usa duration_s=0 (todos os
prazos na mesma série — aceitável enquanto o motor opera um prazo por produto).

## 2. Rodar o scorecard (diagnóstico sombra)
```bash
python scripts/run_evidence_scorecard.py data/omnidayt.sqlite
python scripts/run_evidence_scorecard.py data/omnidayt.sqlite --as-of 1730000000
```
O `--as-of` aplica o corte temporal duplo (resultado E geração do registro).

## 3. Uso programático
```python
from engine.agents.evidence_scorecard import from_memory_entries, score_decisions
decisions = from_memory_entries(entries)          # memória -> decisões
scores = score_decisions(decisions, as_of_ts=...)  # lista de AgentScore
for s in scores:
    print(s.agent, s.symbol, s.n, s.t_stat, s.multiplier)
```

## 4. O que o scorecard NÃO faz
- Não altera peso ativo de nenhum agente. O multiplicador é sugestão de
  diagnóstico; promoção real segue o fluxo existente de acurácia fora da
  amostra (test_16_ponderacao_acuracia / test_19_promocao_sombra).
- Não chama IA nem rede. Custo zero por execução.

## 5. Regras de isolamento (feedback da revisão 17:23)
- Série por (agent, symbol, direction, duration_s); nunca agregar cruzado.
- as_of compara `resolved_ts` E `generated_ts` (backfill tardio não vaza).
- Apenas votos a favor com outcome win/loss entram; void e rejeitados, fora.

## 6. Wiring completo do ciclo paper (PR após integração da t134)
Ordem proposta no orchestrator, após o estágio de modelos:
1. Decisão aprovada vira `PaperPosition` (entry_spot do snapshot, entry_ts do
   sinal, duration_s do produto) e é registrada como pendente.
2. A cada novo tick/candle gravado, `reconcile_many` tenta fechar pendentes
   vencidas; outcomes alimentam `AgentMemoryStore` (store_decision +
   mark_outcome) e o scoreboard.
3. Scorecard/replay (tarefas 138/139) rodam sob demanda ou em job periódico
   como diagnóstico sombra — nunca alteram peso ativo.
4. Salvaguardas: nada de ordem real neste fluxo; PaperOutcome carrega
   proxy=True/calibrated=False; lições da memória entram no prompt como DADOS
   sanitizados (tarefa 135); teto de chamadas IA via BudgetedLlmClient.
Depende de: coluna duration_s na memória (seção 1) e commit final do dev na
t134 (memory_runtime.py).
