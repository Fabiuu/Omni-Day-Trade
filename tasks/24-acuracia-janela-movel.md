# Tarefa 24 — Acurácia em janela móvel no Scoreboard

Acrescentar ao Scoreboard consultas de acurácia comprovada em janelas móveis
de tempo e expor essas métricas na API read-only da tarefa 20. As janelas
permitem acompanhar o desempenho recente por agente e regime. O peso usado no
debate continua baseado na acurácia acumulada da tarefa 16; a janela móvel não
altera peso, elegibilidade ou decisões do motor.

## Arquivos que você pode criar/alterar

- `engine/agents/scoreboard.py` (acrescentar consulta de acurácia por janela)
- `engine/api/main.py` (acrescentar campos à resposta de `/agents/accuracy`)
- `tests/test_24_janela_movel.py` (criar; SQLite temporário, sem rede e sem IA)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/agents/scoreboard.py`

Manter os métodos existentes e acrescentar consulta de acurácia comprovada
para uma janela em dias, por agente e regime. A interface deve permitir ao
menos consultar 7 e 30 dias (por exemplo, com um método
`accuracy_stats_window(agent_name, regime, days)` que retorne
`(eligible, correct, accuracy)`). Validar `days` como inteiro positivo.

Usar exclusivamente evidências elegíveis pelas regras da tarefa 16: votos
ligados a sinais do regime, decisão, ordem encerrada (`won` ou `lost`) e
resultado correspondente válido no journal. Para a janela, considerar o
`epoch_close` do evento `result` mais recente de cada contrato e incluir
somente resultados cujo `epoch_close` esteja dentro dos últimos `days` dias,
contados em relação ao instante UTC da consulta. Usar intervalo com limite
inferior inclusivo e instante atual exclusivo. Um resultado duplicado para o
mesmo contrato continua contando no máximo uma vez, conforme a regra da tarefa
16. Eventos ausentes, malformados, inconsistentes com o estado da ordem ou sem
`epoch_close` utilizável não são evidência elegível na janela. Não usar a data
de criação de sinal, decisão, ordem ou voto como substituta de `epoch_close`.

Reutilizar a validação e a classificação de acerto da tarefa 16, alterando
somente o filtro temporal para esta consulta. O cálculo é `correct / eligible`,
ou `0.0` quando não há elegíveis. As janelas são independentes por agente e
regime. Uma tabela ausente/parcial deve seguir o comportamento tolerante já
adotado pelo Scoreboard para ausência de evidência; erros de banco não
relacionados devem propagar.

Não modificar `weight()`, `accuracy_stats()` acumulado, `record_outcome()`,
promoção/rebaixamento ou o orquestrador. Em particular, nenhum decaimento ou
resultado de janela pode alterar o peso atual: `weight()` permanece calculado
pela acurácia acumulada comprovada da tarefa 16.

### `engine/api/main.py`

Na rota read-only `GET /agents/accuracy` da tarefa 20, manter filtros,
ordenação e todos os campos existentes e acrescentar, em cada item,
`acuracia_7d` e `acuracia_30d`, com valores numéricos de acurácia entre `0.0`
e `1.0`. Calcular ambos por agente/regime usando a consulta de janela do
Scoreboard. A resposta de agente/regime sem evidência nas janelas inclui os
campos com valor `0.0`. Os campos `eligible`, `correct`, `accuracy`, `weight` e
`state` continuam representando os valores acumulados/atuais da tarefa 20;
`weight` não é recalculado a partir das janelas.

A rota continua somente leitura: não grava no banco, não chama funções que
possam promover/rebaixar agentes e não aciona operações do motor. Não alterar
o endpoint `/agents/promotions` nem os formatos dos eventos persistidos.

### Testes (`tests/test_24_janela_movel.py`)

Usar SQLite temporário com o schema existente e fixtures explícitas de sinais,
votos, decisões, ordens e eventos `result` no journal. Não usar rede,
`DerivClient`, cliente HTTP externo, IA real, servidor ou bind de socket. Não
instalar dependências.

- Acurácia e contagens de 7 e 30 dias incluem resultados dentro da janela e
  excluem os anteriores ao limite; testar também o limite inclusivo.
- O tempo da janela vem de `epoch_close` do resultado no journal, não das
  datas das demais tabelas.
- Resultados duplicados por contrato contam uma vez, usando o evento mais
  recente; resultado sem `epoch_close`, inválido ou inconsistente é ignorado.
- Evidência, contagens e acertos ficam isolados por agente e regime; votos sem
  ordem ou sem resultado válido continuam inelegíveis.
- Sem evidência na janela, retornar contagens zero e acurácia `0.0`.
- A API mantém campos e filtros da tarefa 20 e expõe `acuracia_7d` e
  `acuracia_30d` para cada agente/regime, inclusive quando não há evidência.
- A acurácia acumulada e `weight()` permanecem iguais antes e depois de
  consultar as janelas; a consulta não grava no banco nem registra transições.
- Testes chamam as funções das rotas diretamente e substituem `_db()` pela
  conexão temporária; não usam `TestClient` nem iniciam servidor.

## Critério de pronto

1. `.venv/bin/pytest tests/test_24_janela_movel.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (erros conhecidos de bind em
   `127.0.0.1` no sandbox não devem ser contornados).
3. Nenhum arquivo fora dos três listados nesta especificação é criado ou
   alterado pela implementação da tarefa.
4. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
