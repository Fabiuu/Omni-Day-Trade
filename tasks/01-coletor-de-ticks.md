# Tarefa 01 — Coletor de ticks (passo zero)

## Objetivo

Gravar ticks da Deriv em tempo real no SQLite, rodando sem parar. Este histórico próprio é o maior ativo de teste do projeto.

## Arquivos que você pode criar/alterar

- `engine/data/deriv_client.py` (implementar os métodos marcados "Tarefa 01")
- `engine/data/tick_recorder.py` (implementar tudo)

Não toque em mais nada. `tests/conftest.py` já tem o servidor falso pronto.

## Implementação exata

### `DerivClient` (em `engine/data/deriv_client.py`)

Protocolo oficial completo em `references/deriv-api.md` (leia antes de codar).

- `__init__` já existe. Guarde o websocket e um contador `self._req_id = 0`, e um dict `self._pending: dict[int, asyncio.Future]`.
- `connect()`: `websockets.connect(f"{self.ws_url}?app_id={self.app_id}")` e inicie `self._reader = asyncio.create_task(self._read_loop())`.
- `_read_loop()`: laço `async for raw in self._ws`. Cada mensagem é JSON. Se tiver `req_id` presente em `self._pending`, resolva a future correspondente. Se `msg_type == "tick"`, entregue na(s) fila(s) de assinatura de ticks (dict `self._tick_queues: dict[str, asyncio.Queue]` por símbolo).
- `call(request)`: incremente `self._req_id`, inclua `"req_id"` no request, crie a future, envie `json.dumps(request)`, aguarde a future com `asyncio.wait_for(..., timeout=30)`. Na resposta: se houver `"error"`, levante `DerivError(error["code"], error["message"])`; senão devolva o dict.
- `ping()`: `return await self.call({"ping": 1})`.
- `authorize()`: `resp = await self.call({"authorize": self.token})`; se `resp["authorize"].get("is_virtual") != 1`, levante `DerivError("RealAccountForbidden", "conta real proibida: use apenas o token da demo")`; devolva `resp`.
- `subscribe_ticks(symbol)`: crie a fila do símbolo, envie `{"ticks": symbol, "subscribe": 1}` via `call` (a primeira resposta já traz um tick; trate como parte do fluxo ou devolva-a pela fila também), depois `yield` os itens da fila convertidos: `Tick(symbol=t["symbol"], epoch=t["epoch"], quote=t["quote"], pip_size=t["pip_size"], received_ms=time.time_ns() // 1_000_000)`.
- `close()`: cancele o reader e feche o websocket.

### `TickRecorder` (em `engine/data/tick_recorder.py`)

- `run_once(max_ticks=None) -> int`:
  1. `conn = db.connect(self.db_path)`; `await self.client.connect()`.
  2. Para cada símbolo, crie uma task consumindo `subscribe_ticks(symbol)` e gravando em lotes: acumule até 20 ticks (ou 1 segundo) e chame `db.insert_ticks(conn, lote)` via `asyncio.to_thread`.
  3. Conte os ticks gravados; ao atingir `max_ticks`, cancele as tasks, feche (`await self.client.close()`) e devolva o total.
- `run_forever()`: laço infinito chamando `run_once()`; em exceção, `db.log_journal(conn, "error", {...})` e `await asyncio.sleep(backoff)` com backoff 1s → 2s → ... → teto 60s; zere o backoff após uma rodada estável (>60s sem erro).
- `main()`: `settings = get_settings()`; monta `DerivClient(settings.deriv_ws_url, settings.deriv_app_id, settings.deriv_api_token)` e `TickRecorder(..., settings.database_path, settings.symbols)`; `asyncio.run(recorder.run_forever())`. Antes de assinar, se `settings.deriv_api_token` existir, chame `authorize()` (que barra conta real).

## Não faça

- Não abra uma conexão por símbolo: uma conexão só.
- Não faça polling: use `subscribe`.
- Não registre o token em nenhum log.

## Critério de pronto

1. `.venv/bin/pytest tests/test_01_coletor.py -q` passa (4 testes).
2. `.venv/bin/pytest -q` sem erros de coleta.
3. `PROGRESS.md` atualizado: tarefa 01 `concluída` + nota de 2 linhas.
