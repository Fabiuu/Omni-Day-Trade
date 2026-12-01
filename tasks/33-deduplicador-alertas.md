# Tarefa 33 — Deduplicador genérico de alertas

## Objetivo

Extrair em `engine/alerts.py` um deduplicador genérico, persistente e
reutilizável para a fila de alertas informativos. Integrá-lo aos alertas de
promoção/rebaixamento da tarefa 21 e ao alerta de queda de acurácia da tarefa
30, preservando exatamente os textos e a frequência efetiva atuais desses
fluxos. O deduplicador deve também permitir uso por futuros tipos de alerta.

## Arquivos que você pode criar/alterar

- `engine/alerts.py` (extrair e integrar o deduplicador genérico aos fluxos
  existentes)
- `tests/test_33_dedup_alertas.py` (criar; SQLite temporário, sem rede e sem
  bind)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/alerts.py`

Implementar um mecanismo genérico de deduplicação persistente para alertas. A
chave lógica é a combinação de tipo do alerta, alvo e janela de deduplicação
em segundos. Tipo e alvo devem distinguir alertas independentes (por exemplo,
promoção e rebaixamento de um mesmo agente, ou agentes/regimes diferentes).
Uma ocorrência só deve suprimir outra ocorrência da mesma chave enquanto
houver registro dentro da janela indicada; ao expirar a janela, permitir novo
alerta. Chaves distintas não devem interferir entre si.

Persistir os registros de deduplicação em estrutura própria criada/gerida por
`engine/alerts.py` ou em registro apropriado no journal existente. Não exigir
alterações em modelos, schema ou camada de banco de dados. Usar o relógio de
forma testável (por exemplo, aceitar/injetar o instante atual na função de
deduplicação); comparar tempos com precisão suficiente para respeitar a
expiração da janela. Entradas inválidas, como janela não positiva ou tipo/alvo
vazios, não podem causar supressão incorreta.

Usar o mesmo mecanismo nos dois fluxos existentes:

- Promoção/rebaixamento da tarefa 21: preservar o texto atual e não reduzir a
  frequência efetiva de alertas de transições legítimas. Eventos distintos
  que atualmente geram alertas devem continuar gerando-os; deduplicar apenas
  reprocessamento da mesma ocorrência, conforme a identidade disponível no
  evento/journal, sem colapsar transições legítimas sucessivas.
- Queda de acurácia da tarefa 30: preservar texto, critérios e limite atual
  de no máximo um alerta por agente/regime em cada janela de 24 horas. Usar
  tipo e alvo de modo que agentes e regimes diferentes permaneçam isolados.

A chamada do deduplicador deve ocorrer antes de enfileirar o alerta, e a marca
de deduplicação deve ser persistida de forma consistente com a decisão de
enfileiramento, evitando registrar como emitido um alerta que não entrou na
fila. Não alterar payloads dos eventos existentes no journal, não escrever
registros de operação e não enviar notificações externas. Manter o
comportamento tolerante existente para tabelas parciais/ausentes quando
aplicável, sem ocultar erros de banco não relacionados.

### Testes (`tests/test_33_dedup_alertas.py`)

Usar SQLite temporário, sem rede, sem iniciar servidor, sem bind, sem
`DerivClient` e sem IA. Criar fixtures explícitas para alertas e eventos do
journal; controlar o relógio sem depender de espera real. Verificar:

- Uma mesma chave suprime repetição antes da expiração e permite novo alerta
  no limite da expiração ou depois dela, conforme a janela em segundos.
- Tipo, alvo e janela fazem parte da chave: alvos ou tipos distintos não se
  suprimem; janelas diferentes seguem seus próprios prazos.
- O estado de deduplicação sobrevive à criação de uma nova conexão/ciclo
  usando o mesmo SQLite temporário.
- Reprocessamento do mesmo evento de promoção/rebaixamento não duplica o
  alerta, enquanto transições legítimas distintas continuam gerando alertas.
  Texto e frequência efetiva do fluxo da tarefa 21 permanecem inalterados.
- Ciclos repetidos do alerta de queda de acurácia continuam deduplicados por
  agente/regime durante 24 horas; após a janela, pode ser enfileirado novo
  alerta. Critérios e texto da tarefa 30 permanecem inalterados.
- A integração continua usando a fila informativa existente e não cria ou
  altera registros de operação nem payloads de eventos existentes.

## Critérios de pronto

1. `.venv/bin/pytest tests/test_33_dedup_alertas.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. Os fluxos das tarefas 21 e 30 usam o deduplicador genérico e mantêm textos
   e frequência efetiva atuais.
4. Não foram alterados `models.py`, `schema.sql`, `db.py` ou `conftest.py`, e
   nenhuma dependência foi adicionada.
5. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
