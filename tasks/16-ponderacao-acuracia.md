# Tarefa 16 — Ponderação do debate pela acurácia comprovada

Fazer com que o peso usado pelo debate do orquestrador reflita exclusivamente
o histórico verificável de votos do agente comparado ao resultado real já
registrado. Acurácia é calculada no mesmo regime do sinal. Agentes novos ou
sem resultados válidos recebem peso neutro mínimo. Não usar confiança,
rationale, aprovação da decisão, placar em memória ou resultado simulado para
inferir acertos. Esta tarefa não altera os modelos de IA nem cria operações.

## Arquivos que você pode criar/alterar

- `engine/agents/scoreboard.py` (alterar)
- `engine/orchestrator.py` (alterar somente a chamada de peso no debate, se
  necessária para passar o regime)
- `tests/test_16_ponderacao_acuracia.py` (criar; SQLite temporário, sem rede e
  sem IA real)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/agents/scoreboard.py`

Manter a classe `Scoreboard` e sua interface pública. Implementar:

```python
class Scoreboard:
    def __init__(self, conn) -> None: ...
    def weight(self, agent_name: str, regime: Regime) -> float: ...
    def record_outcome(self, agent_name: str, regime: Regime,
                       agent_was_right: bool) -> None: ...
```

`weight()` consulta a evidência persistida em `journal` e nas tabelas
`votes`, `decisions`, `signals` e `orders`; não lê `agent_scores` como fonte
de verdade. Um voto só é elegível quando:

1. pertence a `signals` do regime solicitado;
2. existe decisão para o mesmo `signal_id` e uma ordem ligada a essa decisão;
3. a ordem terminou com `orders.status` `won` ou `lost`;
4. existe no `journal` uma entrada `result` cujo `contract_id` é o da ordem e
   cujo `won` booleano concorda com `orders.status` (`won`/`lost`).

Cada par elegível ordem/voto conta uma única vez. Se houver mais de uma
entrada `result` para o mesmo `contract_id`, considerar somente a de maior
`journal.id`. Resultados `sold`, abertos, ausentes ou inconsistentes são
ignorados. Não usar somente o estado do contrato sem a entrada de resultado
no journal.

Um voto é correto se `votes.approve` (booleano) for igual ao `won` da entrada
`result`. Assim, o sinal aprovado venceu ou o sinal rejeitado perdeu. A
confiança do voto não altera o cálculo. Não filtrar por `decisions.approved`:
votos de agentes sombra e de decisões não aprovadas também são evidência
quando há ordem e resultado real correspondentes.

Definir constantes `MIN_WEIGHT = 0.1` e `MAX_WEIGHT = 1.0`. Para `n` votos
elegíveis e `c` acertos:

```python
accuracy = c / n
weight = MIN_WEIGHT + (MAX_WEIGHT - MIN_WEIGHT) * accuracy
```

Se `n == 0`, retornar `MIN_WEIGHT` (inclui agente novo ou sem histórico
válido). Limitar o retorno ao intervalo `[MIN_WEIGHT, MAX_WEIGHT]`. O valor
deve refletir a taxa acumulada de acerto, sem bônus por volume, smoothing,
recência ou confiança. Comparar enum `Regime` pelo `.value`, aceitando também
string compatível.

`record_outcome()` permanece compatível com chamadas existentes e pode manter
`agent_scores` para compatibilidade/diagnóstico, mas `weight()` não pode usar
essa tabela para aumentar peso: somente as evidências definidas acima contam.
Não escrever resultados inventados no journal nem duplicar resultado já
registrado.

### `engine/orchestrator.py`

O bloco de soma ponderada deve continuar usando os votos ativos e as
confianças existentes, mas obter o peso de cada agente pelo
`scoreboard.weight(agent_name, regime)` baseado na nova consulta comprovada.
Manter as fórmulas atuais de `yes`, `no` e aprovação, sem substituir
confiança por acurácia nem ponderar o próprio voto novamente. Agentes sombra
continuam excluídos do total ativo conforme `active_votes`; seus pesos podem
ser consultados para relatórios, mas sua entrada não muda a decisão.

### Testes (`tests/test_16_ponderacao_acuracia.py`)

Criar bancos SQLite a partir do schema existente em memória/arquivo temporário
e inserir fixtures explícitas nas tabelas. Não chamar `DerivClient`, cliente
HTTP, LLM nem rede.

- Agente sem voto elegível retorna `0.1`.
- Com 4 acertos e 0 erros elegíveis retorna `1.0`; com 0 acertos e 4 erros
  retorna `0.1`; com 2 acertos e 2 erros retorna `0.55`.
- Acurácia é isolada por agente e regime.
- Linhas em `agent_scores` ou chamadas a `record_outcome()` sem evidência
  correspondente em ordem + resultado não alteram `weight()`.
- Votos sem ordem, ordem aberta, status `sold`, journal `result` ausente,
  discordância entre `won` e status e resultados de outro contrato são
  ignorados.
- Resultado duplicado para contrato é contado uma vez, usando o maior
  `journal.id`.
- Um voto `approve=False` é correto quando `won=False`; confiança não altera
  a classificação.
- Integração com o debate: pesos calculados do banco alimentam a soma
  ponderada existente; votos sombra não entram na soma ativa.

## Critério de pronto

1. `.venv/bin/pytest tests/test_16_ponderacao_acuracia.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (os 5 erros de bind em
   `127.0.0.1` no sandbox são conhecidos; não contornar).
3. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
