# Tarefa 25 — Backtest comparativo multiativo e multitempo

## Objetivo

Estender o módulo `engine/backtest/team_comparison.py` da tarefa 18 para
comparar o time antigo e o time completo em todos os símbolos e granularidades
que tenham candles suficientes no SQLite local. O carregamento e a execução
são exclusivamente offline: não baixar dados, não acessar rede e não criar
cliente externo. Além das métricas comparativas já existentes, agregar a
acurácia de cada agente por regime e por símbolo, preservando a separação entre
símbolos e informando quantas previsões elegíveis sustentam cada acurácia.

Nenhuma operação real ou demo é executada. O backtest não escreve sinais,
votos, decisões, ordens ou resultados no banco.

## Arquivos que você pode criar/alterar

- `engine/backtest/team_comparison.py` (estender o carregamento, execução,
  agregação e CLI da tarefa 18)
- `tests/test_25_backtest_multiativo.py` (criar; SQLite temporário e dados
  sintéticos, sem rede e sem bind)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não alterar outros arquivos e
não adicionar dependências.

## Implementação exata

### `engine/backtest/team_comparison.py`

- Reutilizar o contrato, mecânica de backtest, carregamento local, clientes
  injetados e regras de decisão da tarefa 18. Manter compatibilidade com a API
  existente; acrescentar apenas o necessário para execução multiativo e
  multitempo.
- Consultar o SQLite local e descobrir todos os pares distintos de símbolo e
  granularidade que tenham candles suficientes para gerar ao menos um
  candidato completo conforme as regras da tarefa 18. Usar somente candles já
  persistidos. Não consultar `references/` para completar lacunas, não mesclar
  fontes silenciosamente e não buscar nem atualizar dados.
- Executar cada par símbolo/granularidade de forma independente, usando os
  mesmos parâmetros e critérios da tarefa 18. Cada candidato respeita ordem
  cronológica, contexto causal, atraso, slippage, expiração e limite do período;
  não pode usar candles posteriores ao sinal para contexto ou decisão.
- Pares sem candles suficientes são omitidos, sem impedir o processamento dos
  demais. Se nenhum par elegível existir, falhar com mensagem objetiva e
  código de saída não zero. O relatório deve identificar os pares processados
  e os omitidos por insuficiência de dados.
- Agregar acurácia individual por agente, regime e símbolo, usando somente
  votos elegíveis e resultados conhecidos para os mesmos candidatos. Um
  resultado deve permanecer associado ao símbolo e regime do candidato; nunca
  combinar contagens de símbolos diferentes em uma linha por símbolo. Expor,
  para cada grupo, `eligible`, `correct` e `accuracy` (`0.0` quando não houver
  votos elegíveis). Incluir agentes sombra conforme o contrato da tarefa 18.
- Preservar também as métricas comparativas de cada time por símbolo e
  granularidade: candidatos, trades, vitórias, taxa de acerto e lucro simulado.
  Totais gerais devem ser somas/razões coerentes das métricas subjacentes, sem
  média simples de taxas ou acurácias.
- A execução em todos os pares deve ser determinística para os mesmos dados,
  configuração e seeds dos agentes. Falhas de um par não podem ser ocultadas:
  apresentar o par e a causa em erro claro, sem retornar relatório parcial como
  se estivesse completo.
- Disponibilizar CLI pelo módulo `python -m engine.backtest.team_comparison`,
  aceitando o caminho do SQLite e os parâmetros já previstos na tarefa 18.
  Imprimir em tabela texto legível em português do Brasil: comparação dos times
  por símbolo/granularidade, totais gerais e acurácia dos agentes agrupada por
  regime e símbolo, com elegíveis, corretos e acurácia. Imprimir também origem,
  intervalo e pares omitidos. Não exigir pandas, rich ou qualquer dependência
  nova.
- A CLI deve usar cliente falso/determinístico compatível com os agentes, sem
  criar cliente de IA real. Nenhum caminho de execução pode acessar a rede,
  chamar executor ou mutar o SQLite.

### Testes (`tests/test_25_backtest_multiativo.py`)

Usar candles sintéticos determinísticos persistidos em SQLite temporário e
cliente falso compatível com o contrato da tarefa 18. Não usar rede, cliente de
IA real, executor, servidor ou bind de socket.

- Banco com vários símbolos e granularidades gera uma execução independente
  para cada par com candles suficientes; candles insuficientes são omitidos e
  identificados. Banco sem par elegível falha claramente.
- Métricas por símbolo/granularidade e totais gerais conferem com resultados
  sintéticos conhecidos, inclusive símbolos com trades e sem trades. Totais de
  taxas são calculados das contagens agregadas.
- A acurácia tem agrupamento isolado por agente, regime e símbolo; fixtures
  verificam aprovações corretas/incorretas, rejeições corretas/incorretas,
  `eligible`, `correct` e `accuracy`, inclusive grupo sem votos elegíveis.
- Causalidade temporal, resultado de expiração, parâmetros de atraso/slippage
  e regras do backtest da tarefa 18 permanecem válidos em cada símbolo e
  granularidade. Nenhum candidato usa contexto futuro.
- Repetir a execução sobre os mesmos dados e configuração produz métricas
  idênticas. Nenhuma tabela operacional é alterada e nenhuma chamada de rede
  ou cliente real é feita.
- CLI imprime tabelas em pt-BR com pares, totais e acurácia agrupada; caminho
  ausente ou ausência de pares elegíveis encerra com mensagem clara e código
  não zero, sem rede e sem bind.

## Critério de pronto

1. `.venv/bin/pytest tests/test_25_backtest_multiativo.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta; erros de bind em
   `127.0.0.1` já documentados no projeto são conhecidos e não devem ser
   contornados.
3. A CLI demonstra comparação em múltiplos símbolos e granularidades usando
   exclusivamente SQLite local e cliente falso, com tabelas texto em pt-BR e
   sem mutações operacionais.
4. Nenhum arquivo fora dos dois listados na especificação é criado ou alterado
   pela implementação da tarefa.
5. `PROGRESS.md` atualizado com estado da tarefa e nota de 2 linhas para a
   próxima sessão.
