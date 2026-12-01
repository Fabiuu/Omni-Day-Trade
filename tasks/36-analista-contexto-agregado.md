# Tarefa 36 — Analista sombra de score de contexto agregado (funding + long/short + sentimento)

## Objetivo

Adicionar um novo analista sombra determinístico que agrega o contexto de mercado já
coletado (funding rate, open interest, long/short ratio) e o sentimento (news_summary)
num único score de contexto, votando *approve* + *confidence* + *rationale*. O voto é
registrado como sombra (não influencia a decisão atual; acumula evidência para promoção
futura via Scoreboard da tarefa 16/19). O analista entra no time via `build_team()`
depois do `MonteCarloAgent` e antes do `SynthesisAgent`.

## Arquivos que podem ser criados/alterados

- `engine/agents/analysts.py` (adicionar classe `ContextScoreAnalyst`)
- `engine/agents/team.py` (importar e inserir no `build_team` na posição correta)
- `tests/test_36_analista_contexto.py` (criar; SQLite temporário, relógio falso, sem rede,
  sem IA, HTTP/dados falsos)

Não alterar `engine/models.py`, `engine/storage/schema.sql`, `engine/storage/db.py`,
`tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/agents/analysts.py`

Adicionar uma nova classe `ContextScoreAnalyst` com a assinatura padrão dos analistas
sombra (atributo `name`, atributo `shadow = True`, método `async analyze(self,
candidate: Candidate, context: dict) -> Vote`).

O analista deve ser **100% determinístico** (nenhuma chamada de rede, nenhuma IA,
nenhum estado mutável externo). O cálculo usa apenas o que já vem no `context`:

- `context["market_context"]`: dicionário `{symbol: {funding_rate, funding_time,
  open_interest, long_short_ratio, ratio_time, ...}}` preenchido pelo orquestrador a
- `context["news_summary"]`: string com o resumo de sentimento RSS + calendário
  econômico já montado no orquestrador (tarefas 17, 26). Pode ser string vazia.
- `context["symbol"]`: símbolo do candidato (ex.: "R_100") — usado para escolher o
  sub-dicionário correto dentro de `market_context` quando a chave do coletor for
  correspondência direta, usar a primeira entrada disponível de `market_context` (ordem
  tratar como "sem dados de contexto".

#### Regras de score (explícitas, limiares documentados na spec)

O score agregado varia de -3 a +3. Inicializa em 0. Cada regra soma/subtrai pontos.
Todas as regras são **opcionais** (se o dado não existe, a regra não pontua).

1. **Funding rate extremo** (por símbolo)
   - Obter `funding_rate` do `market_context[symbol]` (ou do primeiro símbolo
     disponível). O funding rate vem em taxa por período (ex.: 0.0001 = 0.01% a cada
     8h). Considerar o valor absoluto.
   - Se `|funding_rate| >= 0.0005` (0.05% por 8h ≈ 0.6%/ano): **−1 ponto** (funding
     muito caro, risco de reversão / squeeze).
   - Se `0.0001 <= |funding_rate| < 0.0005`: **0 pontos** (neutro).
   - Se `|funding_rate| < 0.0001`: **+1 ponto** (funding barato/neutro, favorável à
     continuação da tendência).
   - Se não houver funding_rate: regra não pontua.

2. **Long/Short ratio muito desbalanceado** (por símbolo)
   - Obter `long_short_ratio` do `market_context[symbol]` (ou do primeiro símbolo
     disponível). Ratio = longs / shorts. Valor típico ~1.0.
   - Se `ratio >= 2.0` ou `ratio <= 0.5`: **−1 ponto** (posicionamento extremo,
     risco de contra-movimento / liquidação em cascata).
   - Se `1.5 <= ratio < 2.0` ou `0.5 < ratio <= 0.67`: **0 pontos** (desbalanceado
     mas não extremo).
   - Se `0.67 < ratio < 1.5`: **+1 ponto** (equilibrado, saudável).
   - Se não houver long_short_ratio: regra não pontua.

3. **Sentimento fortemente negativo** (via `news_summary`)
   - Usar o mesmo dicionário de palavras-chave do `NewsAnalyst` (palavras de alto
     impacto) e estender com termos de sentimento negativo explícito:
     `NEGATIVE_TERMS = ("crash", "collapse", "bankruptcy", "default", "liquidation",
     "bearish", "downgrade", "recession", "crisis", "panic", "selloff", "plunge",
     "tumble", "slump", "halt", "suspended", "investigation", "fraud", "hack",
     "exploit", "rug", "rugpull", "depeg", "insolvency")`.
   - Converter `news_summary` para minúsculas.
   - Se **qualquer** termo de `NEGATIVE_TERMS` aparecer no summary: **−1 ponto**.
   - Se `news_summary` for string vazia ou não contiver termos negativos: **0 pontos**
     (neutro — não há evidência negativa; não premia ausência de notícias).
   - Não há regra positiva para sentimento (evita viés de alta por "boas notícias").

#### Decisão de voto

- `approve = True` se `score >= 1`
- `approve = False` se `score <= -1`
- `approve = False` (neutro, não aprova) se `score == 0`

#### Confidence

- `confidence = 0.5 + 0.15 * abs(score)` limitado a `[0.5, 0.95]`.
  - score ±3 → 0.95
  - score ±2 → 0.8
  - score ±1 → 0.65
  - score 0 → 0.5

#### Rationale (pt-BR, uma linha, informativo)

Formato sugerido (incluir apenas as partes que pontuaram):

```text
contexto agregado: score {score} (funding={funding_pts}, long_short={ls_pts}, sentimento={sent_pts})
```

Exemplos:
- `contexto agregado: score 2 (funding=+1, long_short=+1, sentimento=0)`
- `contexto agregado: score -2 (funding=-1, long_short=-1, sentimento=0)`
- `contexto agregado: score -1 (sentimento=-1)`

Se `market_context` estiver vazio e `news_summary` vazio:
`contexto agregado: score 0 (sem dados de contexto)`

#### Registro

O voto é registrado normalmente no journal pelo orquestrador (tabela `votes`),
como os demais analistas sombra. O `Scoreboard` da tarefa 16/19 já trata analistas
sombra separadamente (acumulam evidência, não influenciam decisão até promoção).

### `engine/agents/team.py`

- Importar `ContextScoreAnalyst` no topo.
- No `build_team()`, inserir `ShadowAgent(ContextScoreAnalyst())` **depois do
  `MonteCarloAgent` e antes do `SynthesisAgent`**.
  Ordem final esperada:
  ```
  FavorAgent, ContraAgent,
  ShadowAgent(TechnicalAnalyst()), ShadowAgent(VolatilityAnalyst()),
  ShadowAgent(NewsAnalyst()), ShadowAgent(EntryTimerAgent()),
  ShadowAgent(MonteCarloAgent()), ShadowAgent(ContextScoreAnalyst()),
  ShadowAgent(SynthesisAgent(client, model))
  ```

### Testes (`tests/test_36_analista_contexto.py`)

Usar SQLite temporário, relógio falso injetado, HTTP/dados falsos, sem rede, sem
IA. Criar fixtures de `Candidate` e `context` variando os campos de
`market_context` e `news_summary`.

Verificar:

1. **Determinismo**: mesma entrada → mesmo `Vote` (aprove, confidence, rationale
   idênticos). Instanciar duas vezes e comparar.
2. **Funding rate**:
   - funding_rate = 0.0006 → -1 ponto (extremo)
   - funding_rate = 0.0003 → 0 pontos
   - funding_rate = 0.00005 → +1 ponto (barato)
   - funding_rate ausente → regra não pontua
3. **Long/Short ratio**:
   - ratio = 2.5 → -1 ponto (extremo)
   - ratio = 1.8 → 0 pontos
   - ratio = 1.2 → +1 ponto (equilibrado)
   - ratio = 0.4 → -1 ponto (extremo baixa)
   - ratio ausente → regra não pontua
4. **Sentimento**:
   - news_summary contém "crash" → -1 ponto
   - news_summary contém "bearish outlook" → -1 ponto
   - news_summary vazio ou neutro → 0 pontos
   - Não premiar sentimento positivo
5. **Combinação e voto**:
   - score 2 → approve=True, confidence≈0.8, rationale contém "score 2"
   - score -2 → approve=False, confidence≈0.8, rationale contém "score -2"
   - score 0 → approve=False, confidence=0.5, rationale "score 0"
   - score 1 → approve=True, confidence≈0.65
   - score -1 → approve=False, confidence≈0.65
6. **Fallback de símbolo**: quando `context["symbol"]` não bate com chaves de
7. **Sem dados de contexto**: market_context vazio + news_summary vazio → score 0,
   rationale "sem dados de contexto", approve=False, confidence=0.5.
8. **Integração no time**: `build_team()` retorna lista com `ContextScoreAnalyst`
   na posição correta (índice 7, depois de MonteCarloAgent índice 6 e antes de
   SynthesisAgent índice 8). Verificar `name` e `shadow=True`.
9. **Contrato de voto**: retorno é instância de `Vote` com campos corretos
   (`agent_name == "analyst_context_score"`, `approve` bool, `confidence` float
   0.5–0.95, `rationale` str não vazia).

## Critérios de pronto

1. `.venv/bin/pytest tests/test_36_analista_contexto.py -q` passa.
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. Analista é determinístico, sem rede/IA, vota approve/confidence/rationale com
   regras explícitas e limiares documentados.
4. Entra no time via `build_team()` na posição correta (após MonteCarloAgent,
   antes de SynthesisAgent).
5. Voto registrado como sombra (não influencia decisão, acumula evidência no
   Scoreboard).
6. Não foram alterados `models.py`, `schema.sql`, `db.py` ou `conftest.py`, e
   nenhuma dependência foi adicionada.
7. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
