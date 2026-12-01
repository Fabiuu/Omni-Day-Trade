# Tarefa 07 — Camada de IA: debate a favor e contra

## Objetivo

Os dois primeiros agentes de IA (favor e contra) votando nos candidatos filtrados, com placar e modo sombra. A IA só entra nos poucos candidatos de cada ciclo: entrada enxuta, resposta curta em formato fixo.

## Arquivos que você pode criar/alterar

- `engine/agents/llm.py` (criar: camada única de IA)
- `engine/agents/debaters.py` (criar: agentes FavorAgent e ContraAgent)
- `engine/agents/scoreboard.py` (implementar)
- `tests/test_07_ia.py` (criar, com IA falsa — nunca chamar API real em teste)

## Implementação exata

- `engine/agents/llm.py`:
  ```python
  class LlmClient(Protocol):
      async def complete(self, system: str, user: str, model: str) -> str: ...

  class HttpLlmClient:  # implementa o provedor do .env (AI_PROVIDER/AI_API_KEY)
      """Uma única classe com troca de provedor por configuração e fallback de cota.
      Limite diário: AI_DAILY_CALL_LIMIT; ao estourar, levanta QuotaExceeded
      (o orquestrador cai para o modo só numérico). Cache: nunca reanalisar
      o mesmo contexto (chave = hash do prompt)."""

  class FakeLlmClient:  # para testes: resposta fixa em JSON
      ...
  ```
- `FavorAgent` e `ContraAgent` implementam `AgentPlugin` (ver `engine/agents/base.py`), usando `SYSTEM_FAVOR`/`SYSTEM_CONTRA` e `build_user_prompt` de `engine/agents/prompts.py` (já prontos, não alterar). Parse do JSON da resposta com tolerância (extrair o primeiro `{...}` válido); em falha de parse, voto `approve=False, confidence=0.0, rationale="resposta inválida da IA"`.
- `Scoreboard`: peso = `wins / (wins + losses)` na tabela `agent_scores` por `(agent_name, regime)`; agente sem histórico → peso neutro `0.5`; `record_outcome` faz upsert. Agentes em modo sombra (`shadow:`) registram normalmente, mas o orquestrador (tarefa 10) não conta o voto deles.
- Testes com `FakeLlmClient`: os dois agentes devolvem `Vote` válido; resposta malformada vira voto neutro de rejeição; placar sobe/desce com `record_outcome`; estouro de cota levanta `QuotaExceeded`.

## Critério de pronto

1. `.venv/bin/pytest tests/test_07_ia.py -q` passa. 2. `.venv/bin/pytest -q` limpo. 3. `PROGRESS.md` atualizado.
