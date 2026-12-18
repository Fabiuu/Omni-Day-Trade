# Tarefa 13 — Agentes analistas numéricos em modo sombra

Novos papéis inspirados no repositório day-trader-skill (licença MIT, ver
`references/repositorios.md`): código 100% nosso, escrito do zero sobre o
nosso contrato `AgentPlugin`. Nenhum destes agentes chama IA: são
determinísticos e leem apenas o `context` numérico. Todos entram em modo
sombra (`ShadowAgent`): votam e registram no placar, mas o orquestrador já
ignora o peso deles (ver `active_votes` em `engine/orchestrator.py`).

## Arquivos que você pode criar/alterar

- `engine/agents/analysts.py` (criar)
- `engine/agents/timemachine.py` (criar)
- `engine/orchestrator.py` (alterar apenas o bloco que monta `context`, ver abaixo)
- `tests/test_13_analistas.py` (criar; sem IA real, sem rede)

## Implementação exata

### Contexto (orquestrador)

Em `run_cycle`, ao montar `context`, acrescentar:
- `context["granularity_s"] = 60`
- `context["close"] = float(candles[-1].close)`
- `context["returns"]`: lista (`list[float]`) dos últimos 120 retornos
  simples close-a-close (`close[i] / close[i-1] - 1`) calculada a partir de
  `candles` (ordem crescente).
- `context["news_summary"]`: string curta com os títulos dos eventos do
  calendário econômico numa janela de ±2h do epoch do sinal, separados por
  "; ", ou `""` quando não houver (usar os `events` já carregados no ciclo;
  ver `engine/data/news.py`).

### `engine/agents/analysts.py`

Cada classe implementa `AgentPlugin` (`analyze(candidate, context) -> Vote`,
rationale curta em português). Determinísticas: nenhuma recebe `LlmClient`.

- `TechnicalAnalyst` (`name = "analyst_technical"`): lê
  `context["indicators"]` (chaves: `rsi_14`, `macd_hist`, `ema_20`,
  `ema_50`, `adx_14`). Para a `candidate.direction`: +1 se
  `ema_20 > ema_50` (CALL) ou `<` (PUT); +1 se o sinal de `macd_hist`
  concorda com a direção; +1 se `adx_14 >= 20`; -1 se `rsi_14 > 70` (CALL)
  ou `rsi_14 < 30` (PUT) (exaustão). `approve = score >= 2`;
  `confidence = min(0.9, 0.5 + 0.15 * abs(score))` quando aprova; quando
  rejeita, `confidence = min(0.9, 0.5 + 0.15 * max(-score, 0))`.
- `VolatilityAnalyst` (`name = "analyst_volatility"`): se
  `context["regime"] == "volatile"` ou
  `indicators["atr_14"] / context["close"] > limiar_vol_extrema(context.get("granularity_s", 60))` (fonte unica calibrada, ver tarefa 03), `approve=False`,
  `confidence=0.8`, rationale "volatilidade alta: risco de pavio"; senão
  `approve=True`, `confidence=0.5`, rationale "volatilidade dentro do
  normal".
- `NewsAnalyst` (`name = "analyst_news"`): lê
  `context.get("news_summary", "")`. Se contiver alguma palavra de alto
  impacto (lista fixa, comparação em minúsculas: "nfp", "payroll", "cpi",
  "fomc", "rate decision", "interest rate", "gdp", "inflation", "powell",
  "ecb", "boc", "boj"), `approve=False`, `confidence=0.8`, rationale
  citando a notícia; senão `approve=True`, `confidence=0.5`, rationale
  "sem notícias de alto impacto".
- `EntryTimerAgent` (`name = "entry_timer"`): inspiração trader-entry
  (MIT): a entrada só vale com o fechamento da barra confirmando. Para
  CALL: `approve` quando `macd_hist > 0`, `50 <= rsi_14 <= 70` e
  `close >= ema_20`; PUT espelhado (`macd_hist < 0`, `30 <= rsi_14 <= 50`,
  `close <= ema_20`). `confidence = min(0.9, 0.5 + adx_14 / 100)`. Caso
  contrário `approve=False`, `confidence=0.6`, rationale "aguardando o
  fechamento confirmar".

### `engine/agents/timemachine.py`

`MonteCarloAgent` (`name = "timemachine"`), inspiração trader-timemachine
(MIT): simula o restante do prazo reamostrando os retornos recentes.

```python
class MonteCarloAgent:
    def __init__(self, simulations: int = 2000, seed: int = 19) -> None: ...
    async def analyze(self, candidate, context) -> Vote:
        returns = context.get("returns") or []
        if len(returns) < 30:
            return Vote(self.name, False, 0.0, "dados insuficientes para simular")
        steps = max(1, int(context.get("duration_s", 300)) // int(context.get("granularity_s", 60)))
        rng = random.Random(self.seed)
        wins = 0
        for _ in range(self.simulations):
            total = sum(rng.choice(returns) for _ in range(steps))
            if (candidate.direction == Direction.CALL and total > 0) or \
               (candidate.direction == Direction.PUT and total < 0):
                wins += 1
        p_win = wins / self.simulations
        breakeven = 1.0 / (1.0 + float(context.get("payout", 0.0)))
        approve = p_win > breakeven + 0.03
        confidence = min(0.9, abs(p_win - breakeven))
        rationale = f"simulação: P(acerto)={p_win:.2f} vs mínimo {breakeven:.2f}"
```

### Testes (`tests/test_13_analistas.py`)

Sem rede e sem IA: contextos fixos montados à mão.
- TechnicalAnalyst aprova contexto alinhado e rejeita contexto oposto.
- VolatilityAnalyst rejeita em regime "volatile" e aprova em "trend".
- NewsAnalyst rejeita com "NFP" no resumo e aprova com resumo vazio.
- EntryTimerAgent aprova só com confirmação (CALL e PUT).
- MonteCarloAgent: com retornos majoritariamente positivos aprova CALL e
  rejeita PUT; com menos de 30 retornos, rejeita com confidence 0.0;
  mesmo seed → mesmo resultado.
- Orquestrador passa `returns`, `granularity_s`, `close` e `news_summary`
  no contexto (agente espião que registra o contexto recebido;
  reaproveitar as fixtures de `tests/test_10_orquestrador.py`).

## Critério de pronto

1. `.venv/bin/pytest tests/test_13_analistas.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (os 5 erros de bind em
   127.0.0.1 no sandbox são conhecidos; não contornar).
3. `PROGRESS.md` atualizado (estado + nota de 2 linhas).
