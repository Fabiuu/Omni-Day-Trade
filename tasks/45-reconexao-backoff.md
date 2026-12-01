# Tarefa 45 — Reconexão robusta do coletor com backoff exponencial + jitter

## Objetivo

Substituir o backoff simples linear do `TickRecorder.run_forever()` por uma política de reconexão robusta:
- Backoff exponencial com jitter (full jitter)
- Contador de tentativas persistido (sobrevive a restart)
- Estado de saúde do coletor persistido em `engine_state` (tabela já existe)
- Módulo dedicado `engine/deriv/reconexao.py` testável isoladamente (sem rede, relógio/transporte falsos)

## Arquivos que você pode criar/alterar

- `engine/deriv/reconexao.py` (novo)
- `engine/data/tick_recorder.py` (integração mínima: usar o novo módulo)
- `tests/test_45_reconexao.py` (novo)

Não altere `schema.sql` — use `CREATE TABLE IF NOT EXISTS` em runtime se precisar de tabela extra (a tabela `engine_state` já existe).

## Implementação exata

### `engine/deriv/reconexao.py`

Nova classe `ReconnectPolicy` (stateless, só lógica pura):

```python
class ReconnectPolicy:
    def __init__(
        self,
        base_delay: float = 1.0,      # segundos
        max_delay: float = 60.0,      # teto do backoff
        max_attempts: int = 0,        # 0 = infinito
        jitter: str = "full",         # "full" | "decorrelated" | "none"
    ): ...

    def next_delay(self, attempt: int) -> float:
        """Calcula o delay para a `attempt`-ésima tentativa (1-indexed)."""
        ...

    def should_retry(self, attempt: int, last_error: Exception | None) -> bool:
        """True se deve tentar de novo. False se atingiu max_attempts ou erro fatal."""
        ...
```

Nova classe `ReconnectState` (persistência em `engine_state`):

```python
class ReconnectState:
    def __init__(self, db_path: str, collector_name: str = "tick_recorder"): ...
    # chaves em engine_state: f"{collector_name}.attempts", f"{collector_name}.last_error",
    # f"{collector_name}.last_success_ts", f"{collector_name}.healthy"

    def load(self) -> dict: ...
    def save(self, attempts: int, last_error: str | None, healthy: bool) -> None: ...
    def reset_on_success(self) -> None: ...
```

Nova função de conveniência `run_with_reconnect` (async, integra tudo):

```python
async def run_with_reconnect(
    db_path: str,
    collector_name: str,
    coro_factory: Callable[[], Awaitable[Any]],
    policy: ReconnectPolicy | None = None,
    on_attempt: Callable[[int, Exception | None], Awaitable[None]] | None = None,
    on_success: Callable[[], Awaitable[None]] | None = None,
    on_give_up: Callable[[Exception], Awaitable[None]] | None = None,
) -> Any:
    """
    Executa `coro_factory()` em loop com backoff.
    - `coro_factory`: função que retorna a corrotina da tentativa (ex.: `recorder.run_once`).
    - `on_attempt(attempt, last_error)`: chamado antes de cada tentativa (para log/journal).
    - `on_success()`: chamado após sucesso (reset do estado).
    - `on_give_up(error)`: chamado ao desistir (após max_attempts).
    Retorna o resultado da primeira execução bem-sucedida.
    """
    ...
```

Regras de cálculo (full jitter):
- `delay = min(base_delay * 2^(attempt-1), max_delay)`
- `delay = random.uniform(0, delay)`  # full jitter
- `attempt` começa em 1

Erros fatais (não retentáveis): `DerivError` com code `"RealAccountForbidden"`, `AuthorizationError`, `asyncio.CancelledError`. Qualquer outro erro é retentável.

### Integração em `engine/data/tick_recorder.py`

- Importe `run_with_reconnect`, `ReconnectPolicy` de `engine.deriv.reconexao`.
- Substitua a lógica de backoff manual em `run_forever()` por uma chamada a `run_with_reconnect`.
- Passe `coro_factory=lambda: self.run_once()` (ou similar).
- Em `on_attempt`, chame `db.log_journal(conn, "reconnect_attempt", {"attempt": n, "error": str(err)})`.
- Em `on_success`, log `reconnect_success` e zere backoff.
- Mantenha a verificação de conta demo (`is_virtual == 1`) — já existe no `authorize()`.

### `tests/test_45_reconexao.py`

Testes **sem rede**, com relógio e transporte falsos:

1. `test_reconnect_policy_full_jitter`: verifica que `next_delay` cresce exponencialmente, aplica jitter (0 ≤ delay ≤ teto), respeita `max_delay`.
2. `test_reconnect_policy_should_retry`: `max_attempts=3` para após 3 tentativas; erro fatal (`RealAccountForbidden`) para imediatamente; `CancelledError` para imediatamente.
3. `test_reconnect_state_persists`: `ReconnectState` salva/carrega em `engine_state` (use banco em memória `:memory:`).
4. `test_run_with_reconnect_succeeds_on_second_try`: `coro_factory` falha na 1ª, passa na 2ª; verifica `on_attempt` chamado 2 vezes, `on_success` 1 vez, estado resetado.
5. `test_run_with_reconnect_gives_up_after_max_attempts`: `max_attempts=2`, sempre falha; verifica `on_give_up` chamado, estado marca `healthy=0`.
6. `test_tick_recorder_usa_reconexao`: integração leve — `TickRecorder.run_forever` delega para `run_with_reconnect` (mockar `run_once` para falhar 1x e depois passar; verificar journal).

## Não faça

- Não adicione dependências novas.
- Não altere `schema.sql`.
- Não mexa no `DerivClient` nem no protocolo WebSocket.
- Não use `time.sleep` — só `asyncio.sleep`.
- Não faça polling de saúde; o journal já registra tudo.

## Critério de pronto

1. `.venv/bin/pytest tests/test_45_reconexao.py -q` passa (6 testes).
2. `.venv/bin/pytest -q` inteiro sem erros de coleta.
3. `PROGRESS.md` atualizado: tarefa 45 `concluída` + nota de 2 linhas.
