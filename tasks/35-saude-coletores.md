# Tarefa 35 — Saúde dos coletores e alerta de dados velhos

## Objetivo

Adicionar uma verificação de frescor dos coletores de dados usados pelo motor.
Ela consulta no SQLite o registro mais recente de cada fonte e enfileira um
alerta informativo quando os dados ultrapassarem o limiar configurado. Usar o
deduplicador persistente da tarefa 33 para limitar cada fonte a um alerta por
janela de 6 horas. Integrar a verificação ao ciclo de observação existente sem
iniciar servidor, abrir bind ou fazer chamadas de rede.

## Arquivos que podem ser criados/alterados

- `engine/collector_health.py` (criar; consulta de frescor e enfileiramento)
- `engine/orchestrator.py` (integrar a verificação ao ciclo de observação)
- `tests/test_35_saude_coletores.py` (criar; SQLite temporário, relógio falso,
  sem rede e sem bind)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação

### `engine/collector_health.py`

Implementar uma função pública de verificação que receba a conexão SQLite e os
limiares configurados, consulte a frescura das fontes e use a fila informativa
e o deduplicador da tarefa 33. Permitir injetar o instante atual em epoch UTC
para tornar o comportamento determinístico nos testes. A função não coleta,
não atualiza nem infere dados: apenas consulta os registros persistidos.

Verificar as fontes existentes e seus registros mais recentes:

  e 31; considerar os registros de contexto de mercado e long/short, usando o
  mais recente por fonte/símbolo quando aplicável.
- `economic_calendar`: último evento persistido em
  `economic_calendar_events` (tarefa 17).
- `rss_sentiment`: último item persistido em `news_sentiment_items` (tarefa
  26).
- `deriv_candles` e `deriv_ticks`: registros de candles/ticks persistidos
  pelos coletores das tarefas 01/02, respeitando símbolo e granularidade
  disponíveis no banco.

Usar por padrão os limiares configuráveis abaixo, aceitando sobrescrita por
fonte e, para candles, por granularidade:

- market context: 900 segundos (15 minutos);
- RSS: 7.200 segundos (2 horas);
- calendário econômico: 86.400 segundos (24 horas);
- candles: configuração por `granularity_s`, com padrão de 2 vezes a
  granularidade (mínimo de 300 segundos), ajustável pelo chamador;
- ticks: limiar configurável, com padrão de 300 segundos.

Para cada fonte com registro, calcular a idade em segundos a partir do
timestamp persistido e do relógio injetado. Considerar velho somente quando a
idade for estritamente maior que o limiar; ignorar registros futuros, sem
timestamp válido ou sem fonte identificável. Se não houver nenhum registro da
fonte, tratá-la como indisponível e alertar com idade indicada como
“indisponível”, respeitando o limiar configurado. Não criar ou alterar schema;
usar as tabelas e colunas dos coletores existentes. Uma tabela ausente ou
incompatível deve ser tratada de forma tolerante para aquela fonte, sem
interromper a verificação das demais, e sem ocultar outros erros SQLite.

Para cada ocorrência elegível, enfileirar no máximo um alerta por fonte/alvo
usando o deduplicador da tarefa 33 com tipo estável de saúde de coletor,
alvo que identifique a fonte (incluindo símbolo/granularidade quando isso
separa streams), e janela de 21.600 segundos. Chamar deduplicador antes do
enfileiramento e preservar a consistência entre a decisão e a fila conforme o
contrato da tarefa 33. Uma nova conexão/ciclo deve respeitar deduplicação
persistida. A verificação deve continuar emitindo alertas para fontes/alvos
distintos sem que um suprima o outro.

O texto do alerta deve ser em português do Brasil e informar claramente a
fonte, a idade observada e o limiar aplicado. Exemplo de formato:

```text
Dados do coletor RSS estão velhos: idade 3h (limiar 2h).
```

Para idade indisponível, informar que não há registro recente e incluir o
limiar. Não incluir tokens, segredos ou conteúdo integral dos dados coletados.
Não gravar decisões/ordens no journal nem enviar notificações externas; usar
somente a fila informativa existente.

### `engine/orchestrator.py`

Executar a verificação uma vez por ciclo OBSERVE no fluxo já existente, usando
a conexão SQLite e a fila configuradas pelo motor. A consulta deve ser local
e síncrona, sem HTTP, WebSocket, inicialização de coletor ou servidor. Falha
isolada da saúde de uma fonte não deve impedir o ciclo OBSERVE nem modificar
decisões, contexto de análise, ordens ou resultados. Manter o comportamento
tolerante dos coletores opcionais quando não configurados.

### Testes (`tests/test_35_saude_coletores.py`)

Usar SQLite temporário com tabelas/linhas representativas dos esquemas
existentes, relógio falso injetado e fila informativa controlada. Não acessar
rede, não iniciar servidor, não fazer bind, não instanciar `DerivClient` e não
usar IA real.

Verificar:

- Consulta do timestamp mais recente de cada fonte no SQLite, incluindo
- Limiar padrão e configurações sobrescritas; candles respeitam granularidade.
- Fonte dentro do limiar não gera alerta; idade maior que o limiar gera texto
  pt-BR com fonte, idade e limiar; ausência de registro gera alerta explícito.
- Registros futuros/ inválidos não são classificados como dados velhos.
- Deduplicação de 6h é persistente entre ciclos/conexões: repetição da mesma
  fonte/alvo é suprimida dentro da janela e volta a alertar após a expiração;
  fontes, símbolos e granularidades distintas não se suprimem.
- Falha ou tabela ausente em uma fonte não impede a inspeção das demais e não
  grava eventos de operação nem altera o schema global.
- Integração executa a verificação uma vez no ciclo OBSERVE, sem rede, bind ou
  espera de coleta, e mantém o ciclo funcional diante de falha da verificação.
- Alertas usam a fila informativa e o deduplicador da tarefa 33; nenhum envio
  externo ocorre.

## Critérios de pronto

1. `.venv/bin/pytest tests/test_35_saude_coletores.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. Cada fonte é consultada no SQLite e alerta quando fica mais velha que seu
   limiar configurável, com deduplicação persistente de 6 horas.
4. O ciclo OBSERVE integra a verificação sem rede, bind ou interrupção do
   ciclo por falha isolada de uma fonte.
5. Não foram alterados `models.py`, `schema.sql`, `db.py` ou `conftest.py`, e
   nenhuma dependência foi adicionada.
6. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
