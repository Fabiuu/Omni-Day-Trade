# API de leitura do painel

Documentação dos endpoints `GET` definidos em `engine/api/main.py`. Todas as rotas abaixo consultam o SQLite configurado por `OMNIDAYT_DB` (padrão `data/omnidayt.db`) por meio de `_db()`, exceto os campos de estado em memória indicados em `/status`. Os exemplos são ilustrativos. `Regime` aceita `trend`, `sideways`, `volatile` e `unknown`.

## `GET /status`

Sem parâmetros. Resume o estado em memória e a atividade registrada para o dia corrente.

Exemplo:

```json
{
  "running": true,
  "mode": "observe",
  "trades_today": 4,
  "wins_today": 3,
  "daily_loss": 2.5,
  "remaining": {"trades": 26, "daily_loss": 47.5}
}
```

- `running`, `mode`: `runtime` em memória; início padrão `true` e `observe`.
- `trades_today`, `wins_today`: contagem de linhas de `orders` cujo `epoch_open` é desde a meia-noite UTC do dia atual; vitória conta `status='won'`.
- `daily_loss`: soma de `-buy_price` das ordens com `status='lost'` desde esse instante.
- `remaining.trades`, `remaining.daily_loss`: limites de `runtime["limits"]` menos o uso/valor de perda. Valores limitados a zero; perda diária usa `max_daily_loss_pct` como teto.

## `GET /live`

Sem parâmetros. Retorna a decisão mais recente e suas justificativas/votos. Se não houver decisão, todos os itens vêm vazios/nulos.

Exemplo:

```json
{
  "operation": {"id": 9, "symbol": "R_100", "direction": "CALL", "approved": true, "regime": "trend", "epoch": 1790000000},
  "for": [{"agent": "favor", "reason": "Tendência confirmada"}],
  "against": []
}
```

`operation` vem da linha mais recente de `decisions` ligada a `signals`: `id` e `approved` de `decisions`, `direction` de `decisions`, `symbol`, `regime` e `epoch` de `signals`. `for` lista votos ligados ao sinal da decisão, com `approve` verdadeiro, expondo `agent_name` como `agent` e `rationale` como `reason`. `against` concatena os motivos de `decisions.reasons` quando a decisão não foi aprovada com votos que a reprovaram. Sem decisão: `{"operation": null, "for": [], "against": []}`.

## `GET /scoreboard`

Sem parâmetros. Consulta o placar persistido em `agent_scores`, ordenado por agente e cenário.

Exemplo:

```json
{"agents": [{"agent": "favor", "scenario": "trend", "weight": 0.75, "wins": 3, "losses": 1}]}
```

Cada item: `agent` = `agent_name`, `scenario` = `regime`, `wins` e `losses` vêm da tabela. `weight` é `wins / (wins + losses)`; se não houver nenhum, é `0.5`. Este endpoint representa essa tabela de placar e não o cálculo comprovado do `Scoreboard.weight()` das rotas de acurácia.

## `GET /curve?symbol=&hour=`

Parâmetros de query opcionais:

- `symbol` (string, padrão vazio): filtra pelo símbolo exato; vazio não filtra.
- `hour` (inteiro de 0 a 23, opcional): hora UTC de `signals.epoch`; valor inválido no tipo/formato é rejeitado pelo FastAPI.

Exemplo de chamada: `/curve?symbol=R_100&hour=14`

Resposta:

```json
{"points": [{"decision_id": 3, "result": 0.8}, {"decision_id": 7, "result": -0.2}]}
```

Origem: decisões aprovadas (`decisions.approved=1`) ligadas a `signals`, com `orders` opcional por `decision_id`, em ordem crescente de decisão. Cada ponto inclui o `decision_id` e o acumulado arredondado a duas casas: ordem `won` soma `0.8 * buy_price`, `lost` subtrai `buy_price`; demais estados ou ausência de ordem não alteram o acumulado. Símbolo vem de `signals.symbol`; hora é extraída de `signals.epoch` como hora UTC. O acumulado reinicia em zero para cada consulta.

## `GET /agents/accuracy?regime=&agent_name=`

Parâmetros opcionais:

- `regime`: valor de `Regime`; valor inválido retorna HTTP 422.
- `agent_name`: nome persistido exato, inclusive o prefixo `shadow:`.

Exemplo:

```json
{"agents": [{"agent_name": "shadow:analyst_technical", "regime": "trend", "eligible": 30, "correct": 18, "accuracy": 0.6, "weight": 0.64, "acuracia_7d": 0.7, "acuracia_30d": 0.62, "state": "active"}]}
```

Os pares são descobertos em `votes` ligados a `signals`; ao pedir `agent_name`, combinações sem evidência também são incluídas para o regime pedido ou para cada valor do enum. A saída é ordenada por agente e regime.

- `eligible`, `correct`, `accuracy`: `Scoreboard.accuracy_stats()`, evidências comprovadas por votos, sinais, decisões, ordens encerradas e resultado válido no journal.
- `weight`: `Scoreboard.weight()`, calculado sobre a acurácia comprovada acumulada (não sobre janelas).
- `acuracia_7d`, `acuracia_30d`: acurácia comprovada na janela, baseada no `epoch_close` do resultado no journal.
- `state`: último evento persistido de promoção/rebaixamento consultado por `Scoreboard.promotion_status()`; `active` quando o último evento válido é promoção, senão `shadow`.

A rota apenas lê. Sem evidência, os valores neutros são `eligible=0`, `correct=0`, acurácias `0.0`, peso `0.1` e estado `shadow`.

## `GET /agents/promotions?agent_name=&regime=`

Parâmetros opcionais `agent_name` (igualdade exata) e `regime` (valor de `Regime`; valor inválido retorna 422). Busca apenas `journal.kind` igual a `promotion` ou `demotion`, por `id` crescente.

Exemplo:

```json
{"events": [{"id": 42, "kind": "promotion", "agent_name": "shadow:analyst_technical", "regime": "trend", "eligible": 30, "correct": 18, "accuracy": 0.6}]}
```

Os campos vêm do `id` e `kind` do journal e de `payload` JSON. Eventos com payload inválido/incompleto ou valores incompatíveis são ignorados. Filtros são aplicados aos eventos persistidos; nenhum histórico é inferido do placar.

## `GET /agents/relatorio-diario`

Sem parâmetros. Combina pares presentes em `votes`/`signals`, nomes de agentes do time padrão declarado na API em todos os regimes e pares com transição válida no journal. Ordena por `agent_name` e `regime`.

Exemplo:

```json
{
  "agents": [{
    "agent_name": "shadow:analyst_technical",
    "regime": "trend",
    "eligible": 30,
    "correct": 18,
    "accuracy": 0.6,
    "acuracia_7d": 0.7,
    "acuracia_30d": 0.62,
    "state": "active",
    "ultima_transicao": {"id": 42, "kind": "promotion", "payload": {"agent_name": "shadow:analyst_technical", "regime": "trend", "eligible": 30, "correct": 18, "accuracy": 0.6}}
  }],
  "resumo": "Amostra mínima insuficiente para destacar melhor e pior agente em 7 dias."
}
```

- `eligible`, `correct`, `accuracy`: métricas acumuladas comprovadas de `Scoreboard.accuracy_stats()`.
- `acuracia_7d`, `acuracia_30d`: `Scoreboard.accuracy_stats_window()`, por agente/regime.
- `state`: estado da última transição válida de `promotion`/`demotion`; sem evento válido, `shadow`.
- `ultima_transicao`: `null` ou evento mais recente por `journal.id`, com `id`, `kind` e o `payload` objeto original.
- `resumo`: frase em pt-BR. Havendo pelo menos dois pares com 30 ou mais casos elegíveis em 7 dias, destaca menor e maior acurácia de 7 dias, seus regimes e amostras; empates têm ordenação determinística. Caso contrário informa amostra insuficiente. Nomes são sanitizados para texto simples.

Este relatório não usa `agent_scores` nem aciona promoções/rebaixamentos. Eventos malformados, payloads não objeto ou sem agente/regime utilizáveis não definem transição.

## Rotas fora deste inventário

`engine/api/main.py` também define `POST /stop`, `POST /mode` e `POST /limits`; não são endpoints read-only e, portanto, não fazem parte desta documentação. A rota `/health` da tarefa 12 pertence a `engine/health.py`, não a `engine/api/main.py`.
