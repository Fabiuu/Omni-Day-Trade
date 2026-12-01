# Tarefa 30 — Alerta de queda de acurácia recente de agente ativo

## Objetivo

Identificar agente ativo cuja acurácia comprovada recente caiu abaixo do
limiar definido e enfileirar um alerta informativo para acompanhamento. A
verificação usa a acurácia móvel de 7 dias da tarefa 24, respeita o estado
persistido por agente/regime da tarefa 19 e usa a fila existente da tarefa 21.
Não altera pesos, decisões, estado de promoção ou operações do motor.

## Arquivos que você pode criar/alterar

- `engine/alerts.py` (acrescentar verificação e integração no ciclo existente de
  observação/enfileiramento)
- `tests/test_30_alerta_queda.py` (criar; SQLite temporário, sem rede e sem
  bind)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/alerts.py`

Acrescentar função pura que receba os dados necessários dos agentes e retorne
quais pares agente/regime atendem aos critérios, sem acessar banco, relógio,
rede, fila ou estado global. A função deve considerar um agente elegível
somente quando estiver `active`, tiver ao menos `15` votos elegíveis na janela
de 7 dias e `acuracia_7d < 0.45`. O limite de amostra é inclusivo; acurácia
exatamente `0.45` não dispara alerta. Validar dados ausentes ou inválidos de
forma segura, sem classificar como queda uma amostra insuficiente.

Integrar a verificação ao ciclo de observação/enfileiramento já existente em
`engine/alerts.py` ou ao ponto de observação já usado pelo orquestrador. Não
criar servidor, socket nem bind. Consultar o estado ativo persistido da tarefa
19 por agente e regime, sem promover/rebaixar agentes nem escrever eventos de
transição. Consultar a janela de 7 dias da tarefa 24 e a contagem de votos
elegíveis correspondente; usar as regras de evidência da tarefa 16/24, sem
inferir amostra de votos brutos, `agent_scores` ou resultados inválidos.

Para cada par ativo que atenda aos limites, enfileirar alerta informativo na
fila existente da tarefa 21. O texto deve estar em português brasileiro e
identificar agente, regime, acurácia de 7 dias e tamanho da amostra. Usar um
formato determinístico de alerta para permitir deduplicação. Enfileirar no
máximo um alerta por agente/regime/janela; não repetir alerta idêntico se já
houver sido enfileirado nas últimas 24 horas. A deduplicação pode usar a
própria fila ou o journal existente, sem alterar schema ou payloads de eventos
já definidos. Se a fila/journal não oferecer campo apropriado, consultar
registros existentes sem gravar em tabelas de operação. Registrar somente o
alerta informativo pela interface já existente; não enviar notificações
externas diretamente.

A verificação é somente informativa: não muda acurácia, peso, estado ativo,
votos, decisões, risco ou ordens. Tabelas ausentes/parciais devem seguir o
comportamento tolerante já adotado pelas consultas do Scoreboard e da fila;
erros de banco não relacionados não devem ser ocultados.

### Testes (`tests/test_30_alerta_queda.py`)

Usar SQLite temporário com schema existente e fixtures explícitas de sinais,
votos, decisões, ordens, resultados no journal e estado ativo. Testes não
iniciam servidor, não fazem bind, não acessam rede, não usam `DerivClient`,
cliente HTTP ou IA real. Substituir dependências de ciclo/fila conforme
necessário para chamar diretamente a função pura e a integração.

- A função pura sinaliza agente ativo com acurácia abaixo de `0.45` e pelo
  menos `15` elegíveis; rejeita agente sombra, amostra menor que `15` e
  acurácia `0.45` exata.
- A integração consulta a janela móvel de 7 dias e o estado ativo por
  agente/regime; regimes e agentes diferentes permanecem isolados.
- A contagem usa somente resultados elegíveis da janela conforme tarefas 16 e
  24; evidência inválida, duplicada ou fora da janela não aumenta a amostra.
- Um par que atende aos critérios enfileira um alerta informativo com agente,
  regime, acurácia e amostra em pt-BR; pares que não atendem não enfileiram.
- Ciclos repetidos não duplicam alerta idêntico dentro de 24 horas; após 24
  horas, um novo alerta pode ser enfileirado. Chaves distintas de
  agente/regime/janela não se deduplicam entre si.
- A checagem não grava promoção/rebaixamento, não altera registros de
  operação e não modifica schema ou payloads existentes.

## Critério de pronto

1. `.venv/bin/pytest tests/test_30_alerta_queda.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta (erros conhecidos de bind em
   `127.0.0.1` no sandbox não devem ser contornados).
3. Nenhum arquivo fora dos listados nesta especificação é criado ou alterado
   pela implementação da tarefa; nenhuma dependência nova é adicionada.
4. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
