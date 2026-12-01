# Tarefa 15 — Inicialização do motor em modo OBSERVE

Conectar o ciclo de análise ao processo iniciado por `python -m
engine.orchestrator`. Ao subir, o processo monta o time de agentes com
`build_team(client, model)` e executa `Orchestrator.run_cycle()` em intervalo
periódico sobre os candles persistidos no SQLite. Cada ciclo registra sinal,
votos e decisão no journal. Esta tarefa mantém o sistema em modo OBSERVE e
não cria nem chama executor.

## Arquivos que você pode criar/alterar

- `engine/orchestrator.py` (alterar inicialização e acrescentar loop periódico)
- `tests/test_15_inicializacao_motor.py` (criar; servidor/coletor fake, sem rede
  externa e sem IA real)

Não alterar `engine/models.py`, `engine/storage/schema.sql`,
`engine/storage/db.py` ou `tests/conftest.py`. Não adicionar dependências.

## Implementação exata

### `engine/orchestrator.py`

Acrescentar a função:

```python
async def run_cycle_loop(orchestrator: Orchestrator,
                         interval_s: float = 60.0,
                         stop_event=None) -> None:
    """Roda ciclos em sequência; stop_event opcional encerra o loop."""
```

O loop executa `await orchestrator.run_cycle()` imediatamente na entrada e,
depois, aguarda `interval_s` segundos antes do próximo ciclo. Quando
`stop_event` for fornecido, aguarda com timeout usando
`await asyncio.wait_for(stop_event.wait(), timeout=interval_s)`; se o evento
for sinalizado, retorna. Sem `stop_event`, usa `await asyncio.sleep(interval_s)`.
Propagar `asyncio.CancelledError` para permitir desligamento limpo. Erros de
um ciclo devem ser registrados com `_log("error", {"step": "run_cycle",
"message": str(exc)})` e o loop continua após o intervalo.

Em `_serve()`:

1. Manter o endpoint de saúde e o coletor de ticks existentes.
2. Abrir uma conexão SQLite dedicada ao orquestrador usando
   `engine.storage.db.connect(settings.database_path)`; não compartilhar a
   conexão que o `TickRecorder` abre e fecha internamente.
3. Criar `HttpLlmClient` usando os valores configurados em `settings`:
   `provider=settings.ai_provider`, `api_key=settings.ai_api_key` e
   `daily_call_limit=settings.ai_daily_call_limit`.
4. Usar `settings.ai_model_cheap` como `model`. Se estiver vazio, não iniciar
   o time/ciclo: registrar no journal `error` com payload
   `{"step": "motor_start", "message": "AI_MODEL_CHEAP não configurado"}` e
   manter o coletor e `/health` ativos.
5. Quando houver modelo, construir
   `Orchestrator(Mode.OBSERVE, conn=conn, symbols=settings.symbols,
   agents=build_team(client, model), executor=None)` e iniciar
   `run_cycle_loop(orchestrator)` como tarefa asyncio em paralelo ao coletor.
   O ciclo lê os candles de `conn` por `run_cycle`; nenhuma chamada a
   `executor.execute` ou `executor.wait_result` pode ocorrer em OBSERVE.
6. Fechar a conexão do orquestrador no `finally`; cancelar e aguardar a tarefa
   do loop e a tarefa do servidor HTTP, mesmo quando o coletor encerrar ou
   falhar. O encerramento não deve fechar a conexão enquanto um ciclo ainda
   estiver em execução.

O ciclo existente já persiste a linha de `signals`, cada `votes` e a linha de
`decisions`, chamando `_log` com os tipos `signal`, `vote` e `decision`.
Preservar esses payloads e essa ordem. O ciclo roda sobre candles já gravados
no banco; não consultar a Deriv nem buscar candles por rede nesta tarefa.

### Testes (`tests/test_15_inicializacao_motor.py`)

Usar SQLite temporário e os candles de `tests/test_10_orquestrador.py`. Não
abrir conexão de rede, não instanciar cliente HTTP real e não chamar IA real.
Usar `FakeLlmClient` ou cliente falso equivalente, `FakeAgent`/time substituto,
e coletor/servidor fake injetados via monkeypatch nas dependências de `_serve`.

- `run_cycle_loop` executa imediatamente e repete após o intervalo; com
  `stop_event` sinalizado, encerra sem uma execução adicional.
- Um erro levantado por `run_cycle` gera entrada `error` no journal e o loop
  permanece executável para o ciclo seguinte.
- Teste de inicialização substitui o coletor e servidor HTTP por fakes que
  encerram de forma controlada; verifica que `_serve` cria o orquestrador em
  `Mode.OBSERVE`, chama `build_team(client, settings.ai_model_cheap)`, passa
  `executor=None`, inicia e cancela o loop e fecha a conexão SQLite.
- Com `ai_model_cheap` vazio, verificar que o journal recebe o erro
  `motor_start`, e que coletor e servidor continuam sendo iniciados sem criar
  time ou ciclo.
- Testar `run_cycle()` com agente falso e banco SQLite: `signals`, `votes` e
  `decisions` são persistidos e o journal contém `signal`, `vote` e
  `decision`; nenhum método de executor é chamado.
- Verificar que o loop e a conexão do banco são encerrados em cancelamento.

## Critério de pronto

1. `.venv/bin/pytest tests/test_15_inicializacao_motor.py -q` passa.
2. `.venv/bin/pytest -q` sem erros de coleta (os 5 erros de bind em
   `127.0.0.1` no sandbox são conhecidos; não contornar).
3. `PROGRESS.md` atualizado com o estado da tarefa e nota de 2 linhas para a
   próxima sessão.
