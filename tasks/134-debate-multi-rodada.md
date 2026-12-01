# Tarefa 134 — Debate multi-rodada (adaptação do TradingAgents)

## Objetivo

Trocar o debate de uma rodada só (favor/contra) por um debate em N rodadas
com estado explícito, fechado por síntese — adaptado do fluxo bull/bear ->
research manager do TradingAgents (Apache-2.0, fonte em
`vendor/TradingAgents/tradingagents/agents/`). Entra SEMPRE em modo sombra;
não muda o critério ativo de aprovação nem os pesos.

## Arquivos

- `engine/agents/debate_rounds.py` (novo): estado do debate, rodadas,
  fallback determinístico e plugin `MultiRoundDebateAgent`.
- `engine/agents/debaters.py`: prompt aceita bloco de debate (histórico +
  último argumento do oponente) quando `debate_round` está no contexto;
  sem o bloco, comportamento idêntico ao atual.
- `engine/agents/synthesis.py`: prompt aceita transcrição do debate e
  lições de memória (ambos como DADOS), opcionais e limitados.
- `engine/agents/llm.py`: `BudgetedLlmClient` + `BudgetExceeded`
  (teto finito de chamadas por candidato, além do limite diário/RPM).
- `engine/agents/team.py`: `build_team(..., debate_rounds=0)` — padrão
  mantém o time atual; `debate_rounds>=1` adiciona `shadow:multiround_debate`.
- `engine/agents/knowledge.py`: papel `multiround_debate` com fontes.
- `tests/test_134_debate_multiround.py` (novo).

## Regras

- Orçamento finito: `max_calls` por candidato cobre rodadas + síntese; ao
  estourar, degrada para voto determinístico das rodadas concluídas
  (`truncated=True`), nunca erro nem chamada extra.
- Resposta inválida da IA em qualquer fala vira rejeição (contrato atual).
- Nenhuma chamada à Deriv; nenhuma ordem; somente DEMO/sombra.
- Histórico e argumentos do oponente entram no prompt como DADOS
  (guard de conteúdo externo já presente nos system prompts).

## Testes

`.venv/bin/pytest tests/test_134_debate_multiround.py -q`
