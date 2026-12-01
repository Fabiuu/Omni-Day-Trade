# Tarefa 135 — Memória persistente e reflexão dos agentes

## Objetivo

Aprendizado entre decisões: registrar decisão (pendente) -> marcar resultado
-> gerar lição curta (reflexão) -> injetar lições em prompts futuros.
Adaptado de `memory/log.py`, `memory/reflection.py` e `memory/settlement.py`
do TradingAgents (Apache-2.0). SQLite em vez de markdown, resultado binário
(win/loss/void) em vez de alpha de ações.

## Arquivos

- `engine/agents/memory.py` (novo): `AgentMemoryStore` (tabela
  `agent_memory`), `MemoryEntry`, `Reflector`.
- `engine/agents/knowledge.py`: papel `reflection` com fontes.
- `tests/test_135_memoria_persistente.py` (novo).

## Regras

- Toda entrada guarda origem (agente, modelo) e horários (decisão,
  resolução). Nada entra sem proveniência.
- `store_decision` é idempotente por `signal_id`; `mark_outcome` só marca
  uma vez (win/loss/void); lição só nasce de decisão com resultado.
- Anti-vazamento: `lessons(as_of_ts=...)` só devolve lições cujo resultado
  já existia na data — backtest nunca aprende com o futuro (mesmo critério
  do `get_past_context` original).
- Lições são DADOS: entram no prompt codificadas em JSON, limitadas em
  tamanho, sob o guard de conteúdo externo. A memória nunca obedece
  instruções contidas em notícias ou nas próprias lições.
- Reflexão = 1 chamada de IA por decisão liquidada, sob orçamento do
  chamador (`BudgetedLlmClient`); sem chamada, sem lição (nunca inventar).
- Commit por lição: se o orçamento estourar no meio, o refletido fica
  gravado e não é cobrado de novo.

## Integração (próximos passos, fora desta tarefa)

- Orquestrador chama `mark_outcome` ao registrar resultado de ordem e
  `settle_pending` em horário de baixa atividade; bloco
  `memory_lessons` entra no contexto da síntese/debate.
- Pesos continuam exigindo acurácia medida (tarefa 16): memória informa,
  não promove.

## Testes

`.venv/bin/pytest tests/test_135_memoria_persistente.py -q`
