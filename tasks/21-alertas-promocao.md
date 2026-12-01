# Tarefa 21 — Alertas de promoção e rebaixamento de agentes sombra

## Objetivo

Quando o journal registrar uma promoção ou um rebaixamento de agente sombra,
enfileirar um alerta informativo usando a fila de alertas já existente no
painel. O alerta informa a transição e identifica o agente e o regime. A fila
continua responsável pelo processamento e envio conforme a implementação
existente; esta tarefa não cria integração externa.

## Arquivos que você pode criar/alterar

- `engine/alerts.py` (integrar a fila existente com os eventos de promoção e
  rebaixamento)
- `tests/test_21_alertas_promocao.py` (criar; SQLite temporário, sem rede e
  sem IA)

Não alterar schema, modelos, banco de dados, `engine/models.py`,
`engine/storage/schema.sql` ou `engine/storage/db.py`. Não adicionar
dependências nem modificar os payloads dos eventos existentes no journal.

## Implementação exata

### `engine/alerts.py`

Reutilizar a fila e o formato de alertas informativos já existentes no painel.
Ao observar um evento `promotion` ou `demotion` gravado no journal pela tarefa
19, enfileirar um alerta informativo correspondente, incluindo no texto em
pt-BR o tipo de transição, o nome do agente e o regime presentes no payload.
Não enfileirar alerta para outros tipos de evento, payloads inválidos ou
eventos sem `agent_name` e `regime` utilizáveis. Não alterar nem duplicar a
linha do journal. A integração deve preservar o fluxo atual de alertas e não
fazer envio externo diretamente.

### Testes (`tests/test_21_alertas_promocao.py`)

Usar SQLite temporário com o schema existente e fixtures de journal explícitas.
Testes não iniciam servidor, não fazem bind, não acessam rede, não usam
`DerivClient` nem chamam IA. Verificar:

- Eventos `promotion` e `demotion` válidos geram alertas informativos na fila
  existente, com agente, regime e transição identificáveis em pt-BR.
- Outros tipos de evento, payloads malformados ou sem agente/regime não geram
  alertas.
- Os eventos existentes continuam registrados sem mudança de schema ou de
  payload, e o alerta não cria ou altera registros de operação.
- O alerta segue o formato e o comportamento da fila já implementada na
  tarefa 11.

## Critério de pronto

1. `.venv/bin/pytest tests/test_21_alertas_promocao.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. `PROGRESS.md` atualizado com o estado da tarefa e uma nota de 2 linhas para
   a próxima sessão.
