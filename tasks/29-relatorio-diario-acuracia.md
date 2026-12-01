# Tarefa 29 — Relatório diário read-only de acurácia

## Objetivo

Acrescentar um endpoint de relatório diário que reúna, por agente e regime,
as métricas de acurácia acumulada e móvel, o estado sombra/ativo e a última
transição registrada no journal. A resposta também inclui um resumo textual
curto em pt-BR com destaques úteis. O relatório é somente leitura e não altera
o motor nem qualquer estado persistido.

## Arquivos que você pode criar/alterar

- `engine/api/main.py` (acrescentar endpoint e helpers de leitura)
- `tests/test_29_relatorio_diario.py` (criar; SQLite temporário, sem bind e sem
  rede)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py`, `tests/conftest.py`, o Scoreboard ou o motor. Não
adicionar dependências.

## Implementação exata

### `engine/api/main.py`

Acrescentar `GET /agents/relatorio-diario`, usando a conexão read-only já
disponível via `_db()` e as consultas existentes do Scoreboard. Para cada par
agente/regime apresentado, retornar:

- `agent_name` e `regime`;
- `eligible`, `correct` e `accuracy` acumulados, segundo as regras de
  elegibilidade da tarefa 16;
- `acuracia_7d` e `acuracia_30d`, conforme as janelas da tarefa 24;
- `state`, com valor `active` ou `shadow`, refletindo o estado persistido da
  tarefa 19;
- `ultima_transicao`, objeto com `kind`, `id` e `payload` do evento mais
  recente `promotion` ou `demotion` para aquele agente/regime, ou `null` se não
  houver transição.

O relatório deve incluir os pares agente/regime com evidência em `votes`
ligados a `signals`, e os agentes/regimes sem histórico quando houver uma
forma determinística de enumerar os agentes conhecidos pela API. Não inferir
estado ou acurácia a partir de `agent_scores`. A ordem dos itens deve ser
determinística, por `agent_name` e depois `regime`.

Retornar HTTP 200 com este formato:

```json
{
  "agents": [
    {
      "agent_name": "shadow:analyst_technical",
      "regime": "trend",
      "eligible": 30,
      "correct": 18,
      "accuracy": 0.6,
      "acuracia_7d": 0.7,
      "acuracia_30d": 0.62,
      "state": "active",
      "ultima_transicao": {
        "id": 42,
        "kind": "promotion",
        "payload": {
          "agent_name": "shadow:analyst_technical",
          "regime": "trend",
          "eligible": 30,
          "correct": 18,
          "accuracy": 0.6
        }
      }
    }
  ],
  "resumo": "Destaques em 7 dias: melhor ...; pior ... ."
}
```

`resumo` deve ser uma frase curta em português brasileiro, sem recomendar nem
acionar operações. Quando houver amostra mínima de 30 casos elegíveis em 7
dias, incluir os agentes com maior e menor `acuracia_7d` entre os que atendem
ao mínimo, informando agente, regime, percentual e tamanho da amostra. Em
empates, usar ordenação determinística. Se não houver ao menos dois pares
elegíveis para comparação, informar que não há amostra mínima suficiente para
destacar melhor e pior agente. Escapar/sanitizar nomes para que o resumo
continue sendo texto simples.

A última transição deve ser obtida somente de eventos `promotion` e
`demotion` persistidos no journal, selecionada por maior `journal.id` para o
par agente/regime. Decodificar o payload JSON e ignorar eventos malformados,
payloads que não sejam objetos ou eventos sem `agent_name` e `regime`
utilizáveis. Não chamar `is_active()` nem qualquer função que possa promover,
rebaixar, escrever no journal ou alterar o motor. O campo `state` reflete o
último evento válido, ou `shadow` sem evento.

Tratar tabelas ausentes/parciais da mesma forma tolerante já adotada pelas
consultas de acurácia da API, sem ocultar outros erros de banco. A rota não
executa SQL de escrita nem grava alterações na conexão. Não modificar as
rotas existentes nem seus contratos.

### Testes (`tests/test_29_relatorio_diario.py`)

Usar SQLite temporário com o schema do projeto e inserir fixtures explícitas
para sinais, votos, decisões, ordens e eventos válidos/malformados no journal.
Substituir `_db()` para fornecer a conexão temporária e fechar o banco no
teardown. Chamar diretamente a função da rota, sem `TestClient`, servidor,
bind de socket, rede, `DerivClient` ou IA real.

- A resposta contém métricas acumuladas, `acuracia_7d`, `acuracia_30d`, estado
  e última transição corretos para cada agente/regime; pares diferentes não
  se misturam.
- Métricas seguem as regras de elegibilidade das tarefas 16 e 24; dados em
  `agent_scores` não as alteram.
- A última transição selecionada é a mais recente por `journal.id`; eventos
  malformados, payloads não objeto e eventos de outros tipos são ignorados.
- Estado sem transição é `shadow`; consultar a rota não promove, rebaixa nem
  grava eventos no journal.
- O resumo é texto curto em pt-BR, escolhe corretamente melhor e pior em 7
  dias apenas com amostra mínima de 30, resolve empates deterministicamente e
  informa quando a amostra é insuficiente.
- A ordenação dos pares agente/regime é determinística e a consulta não
  modifica dados persistidos.
- Os testes não alteram `models.py`, `schema.sql`, `db.py` ou `conftest.py`,
  não iniciam servidor, não fazem bind e não acessam rede.

## Critério de pronto

1. `.venv/bin/pytest tests/test_29_relatorio_diario.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (erros de bind conhecidos em
   `127.0.0.1` no sandbox não devem ser contornados).
3. Nenhuma dependência nova é adicionada e nenhum arquivo fora dos listados
   nesta especificação é criado ou alterado pela implementação da tarefa.
4. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
