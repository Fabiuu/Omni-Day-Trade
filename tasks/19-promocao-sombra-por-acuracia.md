# Tarefa 19 — Promoção automática de agentes sombra por acurácia

Promover um agente analista sombra a ativo somente quando sua acurácia
comprovada, calculada pelas regras da tarefa 16, atingir o limiar com amostra
mínima no mesmo regime. Rebaixar agentes promovidos quando a acurácia cair
abaixo de um segundo limiar. A mudança de estado deve ser persistida no
journal e consultável. O voto de um agente ativo entra na soma ponderada do
orquestrador; agentes ainda sombra continuam apenas observáveis. Nenhuma
operação nova é criada por esta tarefa.

Valores fixos: promoção com acurácia `>= 0.55` e pelo menos `30` votos
elegíveis; rebaixamento com acurácia `< 0.50`. A faixa entre os limiares
preserva o estado anterior (histerese). O estado é independente por agente e
regime. Os agentes começam sombra, inclusive após reinício do processo; o
último evento de promoção/rebaixamento no journal reconstrói o estado.

## Arquivos que você pode criar/alterar

- `engine/agents/scoreboard.py` (acrescentar consulta de acurácia e estado de
  promoção; manter as regras da tarefa 16)
- `engine/orchestrator.py` (alterar somente a seleção de votos ativos e a
  avaliação de estado antes da soma ponderada)
- `tests/test_19_promocao_sombra.py` (criar; SQLite temporário, sem rede e sem
  IA real)

Não alterar `engine/models.py`, `engine/agents/base.py`,
`engine/storage/schema.sql`, `engine/storage/db.py`, `engine/agents/team.py` ou
`tests/conftest.py`. Não adicionar dependências. Não alterar o formato dos
votos já persistidos nem o critério da tarefa 16 para elegibilidade.

## Implementação exata

### `engine/agents/scoreboard.py`

Manter `Scoreboard.weight()` e `record_outcome()` compatíveis com a tarefa 16.
Extrair/reutilizar a mesma consulta comprovada para acrescentar:

```python
PROMOTION_MIN_ACCURACY = 0.55
DEMOTION_MAX_ACCURACY = 0.50
PROMOTION_MIN_VOTES = 30

class Scoreboard:
    def accuracy_stats(self, agent_name: str, regime: Regime) -> tuple[int, int, float]: ...
    def promotion_status(self, agent_name: str, regime: Regime) -> dict: ...
    def is_active(self, agent_name: str, regime: Regime) -> bool: ...
```

`accuracy_stats()` retorna `(eligible, correct, accuracy)` usando exatamente
os pares ordem/voto comprovados e as validações da tarefa 16, sem ler
`agent_scores`; `accuracy` é `correct / eligible`, ou `0.0` sem amostra. O
retorno e a filtragem são isolados por agente e regime.

`promotion_status()` devolve exatamente as chaves
`agent_name`, `regime`, `active`, `eligible`, `correct`, `accuracy`.
`active` é reconstruído pelo evento mais recente entre `promotion` e
`demotion` para o mesmo agente e regime no journal; sem evento, é `False`.
Reconstruir lendo `journal` em ordem decrescente de `id` e comparando
`payload.agent_name` e `payload.regime`. Eventos malformados ou sem essas
chaves são ignorados. Não criar tabela nem alterar o schema.

`is_active()` consulta as estatísticas atuais e o estado persistido. Se
inativo, promove apenas quando `eligible >= 30` e `accuracy >= 0.55`. Se
ativo, rebaixa quando `accuracy < 0.50`; não exigir novamente amostra mínima
para rebaixar, pois a amostra elegível é acumulada. Na faixa `0.50 <= accuracy
< 0.55`, conserva o estado anterior. Sem evento e sem limiar de promoção,
permanece inativo. Ao ocorrer transição, registrar exatamente uma linha no
journal via `log_journal(conn, kind, payload)`:

```python
{"agent_name": agent_name, "regime": regime_value,
 "eligible": eligible, "correct": correct, "accuracy": accuracy}
```

Usar `kind="promotion"` ao ativar e `kind="demotion"` ao desativar. Não
registrar evento em ciclos sem transição. `promotion_status()` deve refletir
imediatamente a transição gravada, tornando o estado consultável pelo
journal e pela API Python. Cada regime tem estado próprio. Uma tabela ausente
ou banco sem evidência segue retornando zero estatísticas e mantém o agente
inativo, sem ocultar erros de escrita do journal.

### `engine/orchestrator.py`

Antes de montar `active_votes`, identificar agentes que tenham
`shadow=True`. Para cada um, consultar
`self.scoreboard.is_active(agent.name, regime)`; agentes sem scoreboard
permanecem sombra. Agentes sem `shadow=True` continuam ativos como antes.
Montar `active_votes` incluindo os votos de agentes sombra cujo estado no
regime atual seja ativo. Preservar `agent_name` do voto (inclusive o prefixo
`shadow:`), as confianças existentes, os pesos de `scoreboard.weight()`, as
fórmulas de `yes`, `no` e aprovação, e a ordem e payloads atuais de persistência
dos votos e decisões. Não promover nem rebaixar o objeto do agente em
memória: o journal é a fonte durável e a verificação ocorre em cada ciclo.
Isso permite que uma promoção seja aplicada ao voto do próprio ciclo no
cálculo da decisão. O modo OBSERVE continua sem chamar executor.

### Testes (`tests/test_19_promocao_sombra.py`)

Usar schema SQLite existente e fixtures explícitas com ordens e resultados
válidos no journal. Sem `DerivClient`, cliente HTTP, LLM, rede ou executor.

- Sem evidência e com menos de 30 votos elegíveis, o agente permanece sombra;
  29 votos com acurácia alta não promovem.
- Com exatamente 30 elegíveis e acurácia `0.55`, promove e grava um único
  evento `promotion` com agente, regime, elegíveis, acertos e acurácia.
- Abaixo de `0.55` sem estado ativo não promove; `0.50` exato mantém ativo
  após promoção, e abaixo de `0.50` rebaixa com evento `demotion`.
- A transição persiste após criar novo `Scoreboard`; `promotion_status()`
  devolve as seis chaves especificadas e reflete a última transição.
- Estados, contagens e transições de agentes e regimes diferentes não se
  misturam; eventos de journal malformados não mudam o estado.
- Ciclos repetidos no mesmo estado não duplicam `promotion`/`demotion`.
- Integração com orquestrador: voto sombra não influencia a soma antes da
  promoção; após promoção entra na soma ativa no mesmo ciclo; após
  rebaixamento deixa de influenciar. Votos persistidos e payloads de decisão
  permanecem no formato vigente.
- Acurácia e elegibilidade usadas nas transições coincidem com as regras da
  tarefa 16; linhas `agent_scores`, confiança e resultado simulado não
  provocam transição.

## Critério de pronto

1. `.venv/bin/pytest tests/test_19_promocao_sombra.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (os erros de bind conhecidos em
   `127.0.0.1` no sandbox não devem ser contornados).
3. `PROGRESS.md` atualizado com estado da tarefa e nota de 2 linhas para a
   próxima sessão.
