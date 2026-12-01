# Tarefa 20 — API read-only de acurácia e estado dos agentes

## Objetivo

Expor no painel, por agente e regime, a acurácia comprovada da tarefa 16, o
peso atual calculado por `Scoreboard.weight()`, o estado sombra/ativo da tarefa
19 e o histórico de promoções/rebaixamentos persistido no journal. Os endpoints
são somente leitura: não alteram o motor, o placar, o journal ou qualquer
operação. O uso é pessoal e não requer autenticação nova.

## Arquivos que você pode criar/alterar

- `engine/api/main.py` (acrescentar somente endpoints e helpers de leitura)
- `tests/test_20_api_acuracia_agentes.py` (criar; SQLite temporário, sem rede e
  sem IA real)

Não alterar schema, scoreboard, orquestrador, modelos, autenticação ou outros
arquivos. Não adicionar dependências.

## Implementação exata

### `engine/api/main.py`

Manter os endpoints existentes e acrescentar consultas read-only usando a
conexão SQLite já aberta por `_db()` e `Scoreboard` de
`engine.agents.scoreboard`. Não usar `agent_scores` como fonte de acurácia ou
peso. Usar `Scoreboard.accuracy_stats(agent_name, regime)`,
`Scoreboard.weight(agent_name, regime)` e `Scoreboard.promotion_status(agent_name,
regime)`, conforme as tarefas 16 e 19. A conexão usada pela API não deve ser
compartilhada com o loop do motor.

#### `GET /agents/accuracy`

Parâmetros opcionais:

- `regime`: string compatível com `Regime.value`; quando informado, limitar a
  resposta a esse regime. Valor inválido retorna HTTP 422.
- `agent_name`: filtra pelo nome persistido exato, inclusive nomes com prefixo
  `shadow:`. Se informado e sem evidência, ainda devolver a linha com zeros e
  peso `0.1`.

Retornar HTTP 200 com exatamente este formato:

```json
{
  "agents": [
    {
      "agent_name": "shadow:analyst_technical",
      "regime": "trend",
      "eligible": 30,
      "correct": 18,
      "accuracy": 0.6,
      "weight": 0.64,
      "state": "active"
    }
  ]
}
```

A lista inclui os pares agente/regime encontrados em `votes` ligado a
`signals`, mais qualquer `agent_name` explicitamente pedido. Com filtro de
regime, retornar apenas esse regime. Sem filtro, considerar os regimes
existentes na tabela `signals`; para agente solicitado, incluir também os
regimes aceitos pelo enum `Regime`, para que combinações sem histórico sejam
visíveis com `eligible=0`, `correct=0`, `accuracy=0.0`, `weight=0.1` e
`state="shadow"`. Cada item usa os valores atuais retornados pelo `Scoreboard`;
`state` é `"active"` se `promotion_status(...)["active"]` for verdadeiro e
`"shadow"` caso contrário. Ordenar por `agent_name`, depois `regime`.

A rota não chama `is_active()`, pois essa função pode registrar transições no
journal. A consulta deve somente refletir o último evento já persistido e não
promover nem rebaixar agentes.

#### `GET /agents/promotions`

Parâmetros opcionais `agent_name` (igualdade exata) e `regime` (valor de
`Regime`; inválido retorna HTTP 422). Consultar somente `journal.kind` igual a
`promotion` ou `demotion`, em ordem cronológica crescente de `journal.id`.

Retornar HTTP 200 com exatamente este formato:

```json
{
  "events": [
    {
      "id": 42,
      "kind": "promotion",
      "agent_name": "shadow:analyst_technical",
      "regime": "trend",
      "eligible": 30,
      "correct": 18,
      "accuracy": 0.6
    }
  ]
}
```

Decodificar `journal.payload` como JSON e incluir apenas eventos cujo payload
seja objeto com `agent_name`, `regime`, `eligible`, `correct` e `accuracy`
utilizáveis. Ignorar eventos malformados, sem essas chaves ou com `kind`
diferente. Não inferir nem reconstruir histórico a partir de `agent_scores`.
Os parâmetros opcionais filtram os eventos antes da resposta. Não alterar
payloads existentes.

Ambas as rotas não executam SQL de escrita, não chamam `commit()` para gravar
alterações e não acionam funções do motor que possam transicionar estados.
Erros de banco que não sejam tabela ausente/parcial devem propagar como erro da
API, sem mascaramento.

### Testes (`tests/test_20_api_acuracia_agentes.py`)

Usar SQLite temporário com o schema do projeto e inserir fixtures explícitas
para votos, sinais, decisões, ordens e resultados válidos no journal. Não
usar rede, `DerivClient`, cliente HTTP externo ou IA. Testar as funções das
rotas diretamente, sem `TestClient`: o bind de socket pode falhar no sandbox.
Injetar/substituir `_db()` para fornecer a conexão temporária e fechar o banco
no teardown.

- `/agents/accuracy` retorna acurácia, contagem e peso comprovados pelas regras
da tarefa 16; estados ativo/sombra refletem os eventos da tarefa 19.
- Votos sem ordem/resultados válidos não entram nas estatísticas; dados de
  `agent_scores` não alteram a resposta.
- Filtros de agente e regime funcionam; agente sem histórico retorna valores
  neutros e estado sombra. A ordenação é determinística.
- A consulta de acurácia não escreve no banco nem registra promoção/rebaixamento.
- `/agents/promotions` devolve eventos na ordem crescente do journal; filtros
  de agente/regime funcionam e payloads malformados ou de outros tipos são
  ignorados.
- Regime inválido produz HTTP 422.
- Testes não iniciam servidor, não fazem bind, não chamam IA e não acessam rede.

## Critério de pronto

1. `.venv/bin/pytest tests/test_20_api_acuracia_agentes.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (erros de bind em
   `127.0.0.1` conhecidos no sandbox não devem ser contornados).
3. `PROGRESS.md` atualizado com estado da tarefa e nota de 2 linhas para a
   próxima sessão.
