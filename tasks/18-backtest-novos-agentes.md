# Tarefa 18 — Backtest comparativo do time completo de agentes

## Objetivo

Executar offline o backtest realista da tarefa 06 para comparar, sobre os mesmos candles e sinais, a decisão do time antigo (favor/contra) com a do time completo (favor/contra, cinco analistas sombra e síntese). O time completo deve usar os pesos de acurácia comprovada da tarefa 16, calculados apenas com evidência elegível persistida antes do período avaliado. Relatar taxa de acerto e lucro simulado de cada time, além da acurácia individual dos analistas sombra medida contra o resultado futuro dos mesmos candidatos.

O processamento é exclusivamente local: não consulta rede, não executa operações nem altera ordens/resultados reais. Em testes, usar `FakeLlmClient` e dados sintéticos; nunca chamar IA real. Dados históricos podem vir de `references/` e/ou de candles já persistidos no SQLite. Registrar no relatório origem, intervalo, parâmetros e limitações dos dados usados.

## Arquivos que você pode criar/alterar

- `engine/backtest/team_comparison.py` (criar; carregamento offline, execução comparativa e relatório)
- `tests/test_18_backtest_novos_agentes.py` (criar; dados locais/sintéticos, `FakeLlmClient`, sem rede e sem IA real)

Não alterar `engine/backtest/runner.py`, agentes, orquestrador, schema SQLite, `PROGRESS.md` ou arquivos de dados. Não adicionar dependências. O relatório é retornado pelo código e impresso pelo módulo/CLI definido nesta tarefa; não criar artefatos extras no repositório.

## Implementação exata

### `engine/backtest/team_comparison.py`

Implementar API síncrona para que testes e execução não dependam de serviço externo:

```python
@dataclass(frozen=True)
class AgentAccuracy:
    agent_name: str
    eligible: int
    correct: int
    accuracy: float

@dataclass(frozen=True)
class TeamMetrics:
    signals: int
    trades: int
    wins: int
    win_rate: float
    simulated_profit: float

@dataclass(frozen=True)
class ComparisonReport:
    data_source: str
    start_epoch: int
    end_epoch: int
    old_team: TeamMetrics
    full_team: TeamMetrics
    shadow_agents: list[AgentAccuracy]

class TeamComparisonBacktest:
    def __init__(self, db_path: str | None = None,
                 delay_ms: int = 500, slippage_pips: float = 1.0,
                 stake: float = 1.0) -> None: ...
    def run(self, candles, symbol: str, granularity_s: int,
            start_epoch: int, end_epoch: int, payout: float,
            duration_s: int, client, model: str,
            db_path: str | None = None) -> ComparisonReport: ...
```

- Reutilizar mecânica de entrada, atraso, slippage, fechamento, payout e resultado de `BacktestRunner` da tarefa 06. Não duplicar fórmula de resultado divergente do runner. Lucro por trade: `+stake * payout` em vitória, `-stake` em derrota; sem composição e sem aumento de stake.
- Gerar uma sequência cronológica única de candidatos elegíveis no período, com contexto causal: cada candidato/agente só recebe candles e contexto disponíveis até o instante do sinal. O resultado usa apenas o candle de expiração conforme tarefa 06. Excluir sinais cujo prazo ultrapasse `end_epoch`.
- Avaliar ambos os times em cada candidato com exatamente o mesmo contexto. Instanciar o time completo por `build_team(client, model)` e o antigo somente com `FavorAgent` e `ContraAgent`. O cliente é injetado; não criar cliente HTTP nem acessar rede. Avaliar sem executor e sem persistir signals, votes, decisions, orders ou resultados no SQLite.
- O time antigo usa o cálculo de decisão vigente de favor/contra. O completo usa o cálculo vigente do orquestrador e os pesos `Scoreboard.weight(agent_name, regime)` da tarefa 16. Votos sombra não entram na soma de aprovação; síntese permanece sombra, conforme `build_team`. Relatar ação comparada (`CALL`, `PUT` ou sem trade), respeitando o critério de aprovação vigente; não forçar trades.
- Evitar vazamento temporal nos pesos: ao avaliar sinal em `t`, o scoreboard só consulta resultados comprovados com epoch de término estritamente anterior a `t`. Implementar limite de corte apenas no módulo desta tarefa, com consulta equivalente às regras da tarefa 16; não gravar ou inventar evidência. Banco ausente ou sem histórico elegível implica peso neutro `0.1`. Candles do período avaliado nunca alimentam pesos.
- Medir acurácia dos cinco analistas sombra nos candidatos em que emitiram voto: correto se `approve == won`. Incluir rejeições que antecedem resultado perdedor; expor `eligible`, `correct` e `accuracy`, com 0.0 sem votos elegíveis. Não usar confiança ou síntese como verdade. A medição é diagnóstica e não altera decisões nem pesos da janela.
- `TeamMetrics.signals` conta candidatos comuns; `trades` conta os aprovados pelo respectivo time; `wins` conta vitórias; `win_rate = wins / trades` (0.0 sem trades). `simulated_profit` soma o lucro definido acima e é 0.0 sem trades. O relatório informa unidade de stake e payout.
- `ComparisonReport.data_source` identifica arquivo ou caminho/SQLite e filtros usados. Resultados são determinísticos para os mesmos dados, configuração e seeds dos agentes.
- Disponibilizar execução com `python -m engine.backtest.team_comparison`, usando dados locais em `references/` ou SQLite e argumentos CLI configuráveis. Sem fonte/base disponível, encerrar com mensagem objetiva e código não zero; nunca buscar dados na rede. Imprimir em português comparação lado a lado, acurácia e contagem de cada sombra, origem, intervalo e lucro simulado.

### Testes (`tests/test_18_backtest_novos_agentes.py`)

Usar candles determinísticos em memória ou CSV temporário, SQLite temporário construído pelo schema existente e `FakeLlmClient`; sem rede, cliente real, executor ou mutação de operações. Não exigir que o CSV de exemplo gere aprovação ou lucro positivo.

- Carregamento offline de CSV e SQLite preserva ordem, epochs e valores; fonte ausente/período sem candles falha claramente; nenhuma tentativa de rede.
- Comparação avalia ambos os times na mesma sequência e usa atraso/slippage do runner, mesma janela e resultado futuro; nenhuma decisão lê candle posterior ao sinal.
- Fixtures sintéticas conhecidas verificam sinais/trades/vitórias, taxa de acerto e lucro de ambos os times, inclusive janela sem trades.
- Pesos usam scoreboard da tarefa 16 e somente evidências encerradas antes de cada sinal; são neutros sem histórico. Resultados da simulação não são gravados nem passam a influenciar pesos.
- Time antigo contém somente favor/contra; time completo contém os dois, cinco analistas e síntese, com `shadow=True` nos seis papéis novos. Decisão ativa não muda com votos sombra; usar contrato vigente do orquestrador.
- Cada analista sombra tem `eligible`, `correct` e acurácia calculados pelos resultados conhecidos; cobrir aprovações corretas, rejeições corretas e nenhum voto elegível.
- `FakeLlmClient` fornece respostas fixas para debatedores/síntese; comprovar ausência de criação/chamada de API real. Nenhuma tabela `orders`, `journal`, `votes`, `signals` ou `decisions` é alterada.
- CLI imprime origem, período, comparação, stake/payout e desempenho sombra; ausência de dados termina com erro claro sem rede.

## Critério de pronto

1. `.venv/bin/pytest tests/test_18_backtest_novos_agentes.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (erros de bind em `127.0.0.1` já documentados no projeto são conhecidos; não contornar).
3. Execução demonstrativa usa somente dados locais e `FakeLlmClient`, imprime relatório comparativo completo e não chama executor nem altera journal.
4. `PROGRESS.md` atualizado com estado da tarefa e nota de 2 linhas para a próxima sessão.
