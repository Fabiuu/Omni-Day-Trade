# Tarefa 14 — Agente síntese (fecha a decisão) em modo sombra

Fecha o debate: lê o resumo do candidato e os votos dos outros agentes e
devolve o veredito final. Usa IA (uma chamada por candidato, com o mesmo
cache e limite de cota da tarefa 07) e entra em modo sombra como os demais
agentes novos. Inspirado nos papéis de gestor do TradingAgents (Apache-2.0)
e do ai-hedge-fund (MIT) — código 100% nosso.

## Arquivos que você pode criar/alterar

- `engine/agents/prompts.py` (acrescentar; não alterar o que já existe)
- `engine/agents/synthesis.py` (criar)
- `engine/agents/team.py` (criar)
- `engine/orchestrator.py` (alterar apenas o laço de votação, ver abaixo)
- `tests/test_14_sintese.py` (criar; usar `FakeLlmClient`, nunca API real)

## Implementação exata

### `prompts.py` (acrescentar)

```python
SYSTEM_SYNTHESIS = (
    "Você é o agente SÍNTESE de um robô de day trade em opções binárias (conta demo). "
    "Você recebe o resumo do candidato e os votos dos demais agentes (a favor, contra e analistas em modo sombra). "
    "Pese os votos, destaque o que pesa mais a favor e contra, e dê o veredito final. "
    "Responda somente em JSON: "
    '{"approve": true|false, "confidence": 0.0-1.0, "rationale": "até 2 frases em português"}.'
)

def build_synthesis_user_prompt(context: dict) -> str:
    """Resumo do candidato (build_user_prompt) + uma linha por voto em context["votes"]."""
```

`build_synthesis_user_prompt` reutiliza `build_user_prompt(context)` e anexa
uma linha por voto: `- {agent}: {"sim" se approve senão "não"} (confiança
{confidence:.2f}): {rationale}`.

### Orquestrador (laço de votação)

Antes de cada `agent.analyze(candidate, context)`, atualizar
`context["votes"]` com os votos já coletados neste ciclo, como lista nova de
dicts: `{"agent": v.agent_name, "approve": v.approve, "confidence":
v.confidence, "rationale": v.rationale}`. Agentes que não usam `votes`
ignoram a chave.

### `engine/agents/synthesis.py`

```python
class SynthesisAgent:
    name = "synthesis"
    def __init__(self, client: LlmClient, model: str) -> None: ...
    async def analyze(self, candidate, context) -> Vote:
        # igual aos debatedores: SYSTEM_SYNTHESIS + build_synthesis_user_prompt,
        # parse_vote_json com tolerância; em falha de parse,
        # Vote(self.name, False, 0.0, "resposta inválida da IA")
```

### `engine/agents/team.py`

```python
def build_team(client: LlmClient, model: str) -> list:
    """Time completo: debatedores ativos + agentes novos em modo sombra.

    Ordem fixa: favor, contra, analistas, timemachine e por último a síntese
    (ela precisa ver os votos anteriores em context["votes"])."""
```

Ordem: `FavorAgent`, `ContraAgent`, `ShadowAgent(TechnicalAnalyst())`,
`ShadowAgent(VolatilityAnalyst())`, `ShadowAgent(NewsAnalyst())`,
`ShadowAgent(EntryTimerAgent())`, `ShadowAgent(MonteCarloAgent())`,
`ShadowAgent(SynthesisAgent(client, model))`.

### Testes (`tests/test_14_sintese.py`)

- SynthesisAgent devolve `Vote` válido com `FakeLlmClient` (JSON fixo);
  resposta malformada vira rejeição neutra (`approve=False, confidence=0.0`).
- `build_team` devolve a ordem esperada, com os 5 agentes novos em modo
  sombra (atributo `shadow` verdadeiro e nome com prefixo `shadow:`) e a
  síntese por último.
- Integração com o orquestrador: um agente espião registra que
  `context["votes"]` contém os votos anteriores (reaproveitar as fixtures
  de `tests/test_10_orquestrador.py`).

## Critério de pronto

1. `.venv/bin/pytest tests/test_14_sintese.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (5 erros de bind conhecidos no
   sandbox; não contornar).
3. `PROGRESS.md` atualizado (estado + nota de 2 linhas).
