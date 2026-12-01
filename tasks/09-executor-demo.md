# Tarefa 09 — Executor na conta demo

## Objetivo

Transformar uma decisão aprovada em uma operação real na conta DEMO da Deriv, com registro exato de cada passo e recuperação limpa em reinício.

## Arquivos que você pode criar/alterar

- `engine/execution/executor.py` (implementar)
- `tests/test_09_executor.py` (criar — pode estender o servidor falso em `tests/fakes.py`; não altere `conftest.py`, mova o handler para um módulo importado pelos dois)

## Implementação exata

Sequência oficial (payloads em `references/deriv-api.md`):

1. `execute(decision)`: `authorize` já deve ter sido feito (is_virtual == 1 obrigatório). Depois `proposal` com `amount = decision.stake`, `basis = "stake"`, `contract_type = decision.candidate.direction.value`, `currency = "USD"`, `duration = decision.candidate.duration_s // 60`, `duration_unit = "m"`, `symbol = ...`, `subscribe = 0`. Guarde `proposal.id` e `ask_price`. Então `buy` com `{"buy": proposal_id, "price": ask_price}`. Grave a ordem no banco (`orders`) e no `journal` com `buy_price`, `contract_id` e `epoch_open` exatos. Em erro de `buy`, NÃO tente de novo no automático: consulte `portfolio` antes (risco de compra dupla) e registre.
2. `wait_result(order)`: `proposal_open_contract` com `subscribe: 1` até `is_sold == 1` ou `is_expired == 1`; o `profit` final define `won = profit > 0`; atualize `orders.status` e grave `Result` no journal; atualize o placar (`Scoreboard.record_outcome`) para cada voto da decisão.
3. `recover_open_orders()`: `call({"portfolio": 1})`, reconcilie com `orders` abertas no banco, e retome o acompanhamento das que existirem.
- Testes (servidor falso estendido com proposal/buy/portfolio/proposal_open_contract): ordem completa registra contract_id e buy_price; resultado vitorioso marca `won=True`; `recover_open_orders` após "queda" encontra a ordem aberta.

## Critério de pronto

1. `.venv/bin/pytest tests/test_09_executor.py -q` passa. 2. `.venv/bin/pytest -q` limpo. 3. `PROGRESS.md` atualizado.
