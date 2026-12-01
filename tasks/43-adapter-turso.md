# Tarefa 43 — Adapter de banco remoto para Turso (SQLite em nuvem)

## Objetivo

Criar um cliente HTTP minimalista para Turso (libsql over HTTP) usando apenas a biblioteca padrão (`urllib`), com fallback gracioso para SQLite local quando não configurado. Permite que o motor na nuvem (Render) use o Turso como banco principal, enquanto o PC local usa SQLite.

## Escopo

**Arquivos a criar:**
- `engine/storage/remoto.py` — novo módulo com cliente Turso
- `tests/test_43_remoto.py` — testes com HTTP falso injetado, sem rede real

**Não alterar:** `schema.sql`, `models.py`, `db.py`, `conftest.py`.

## Mudanças por módulo

### `engine/storage/remoto.py` (novo)

Interface pública (mesma assinatura que `db.py` usa para `sqlite3.Connection`):

```python
class TursoClient:
    def __init__(self, database_url: str, auth_token: str) -> None:
        """Inicializa com URL do banco (ex: libsql://xxx.turso.io) e token."""
    
    def execute(self, sql: str, params: tuple = ()) -> list[dict]:
        """Executa SQL (SELECT/INSERT/UPDATE/DELETE) e retorna lista de dicts (rows)."""
    
    def executemany(self, sql: str, params_list: list[tuple]) -> None:
        """Executa o mesmo SQL com múltiplos parâmetros (batch)."""
    
    def executescript(self, sql: str) -> None:
        """Executa múltiplas statements (schema)."""
    
    def commit(self) -> None:
        """No-op para compatibilidade (Turso é autocommit por request)."""
    
    def close(self) -> None:
        """Fecha conexão HTTP (limpa pool se houver)."""
    
    @property
    def row_factory(self) -> Any:
        """Retorna função que converte row em dict (compatível com sqlite3.Row)."""
    
    @row_factory.setter
    def row_factory(self, value: Any) -> None:
        """Ignorado (já retorna dicts)."""
```

Protocolo Turso (libsql over HTTP):
- Endpoint: `https://<database-name>-<org>.turso.io/v2/pipeline`
- Auth: header `Authorization: Bearer <token>`
- Request: JSON `{"requests": [{"type": "execute", "stmt": {"sql": "...", "args": [...]}}]}`
- Response: JSON `{"results": [{"type": "execute", "response": {"rows": [...], "rows_affected": N, "last_insert_rowid": M}}]}`
- Args: array de valores (null, number, string, blob como base64)

### `tests/test_43_remoto.py` (novo)

Testes com HTTP falso injetado (sem rede real):
- `test_turso_execute_select` — SELECT retorna rows como lista de dicts
- `test_turso_execute_insert` — INSERT retorna last_insert_rowid
- `test_turso_executemany_batch` — batch de inserts funciona
- `test_turso_executescript_schema` — múltiplas statements no schema
- `test_turso_fallback_local` — quando env vars ausentes, usa SQLite local (via db.connect)
- `test_turso_commit_noop` — commit é no-op
- `test_turso_close_limpa` — close não erra

## Plano de testes

1. Criar `engine/storage/remoto.py` com a classe `TursoClient` e função `connect_remote()` que tenta Turso e faz fallback para `db.connect()`.
2. Criar `tests/test_43_remoto.py` com `FakeHTTPHandler` que intercepta `urllib.request.urlopen` e devolve respostas Turso simuladas.
3. Rodar `.venv/bin/pytest tests/test_43_remoto.py -q` até passar.
4. Rodar `.venv/bin/pytest -q` para garantir que nada quebrou.

## Critérios de aceite

1. `TursoClient` implementa a interface completa compatível com `sqlite3.Connection` (para os métodos usados em `db.py`).
2. Fallback gracioso: se `TURSO_DATABASE_URL` e `TURSO_AUTH_TOKEN` não estiverem definidos, `connect_remote()` devolve conexão SQLite local via `db.connect()`.
3. Zero dependências novas: só `urllib`, `json`, `os`, `base64`, `ssl` da stdlib.
4. Testes passam com HTTP falso injetado (monkeypatch de `urllib.request.urlopen`), sem rede real.
5. `pytest -q` roda sem erros de coleta.
