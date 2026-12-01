# Tarefa 44 — Job de backup/exportação do banco SQLite

## Objetivo

Criar um módulo de job `engine/jobs/backup.py` que exporta o banco SQLite (tabelas `journal`, `votes`, `candles`, `engine_state` e outras) para arquivo `.db` compactado (`.db.gz`) ou dump SQL (`.sql.gz`) em pasta configurável, com rotação mantendo os últimos N=7 arquivos. O módulo deve ter uma função pura (sem I/O de rede) e interface CLI.

## Escopo

### O que entra
- Novo diretório `engine/jobs/` com `__init__.py`
- Novo módulo `engine/jobs/backup.py` com:
  - Função pura `export_database(db_path: str, output_dir: str, format: str = "db", keep: int = 7) -> Path`
    - `format="db"`: copia o arquivo SQLite para `output_dir/backup_YYYYMMDD_HHMMSS.db.gz` (gzip)
    - `format="sql"`: faz dump SQL via `sqlite3 .dump` para `output_dir/backup_YYYYMMDD_HHMMSS.sql.gz` (gzip)
    - Rotaciona: mantém apenas os `keep` arquivos mais recentes no `output_dir` (apaga os mais antigos)
    - Retorna `Path` do arquivo criado
  - Função `main()` CLI que lê argumentos:
    - `--db-path` (padrão: `settings.database_path` do config)
    - `--output-dir` (padrão: `data/backups/`)
    - `--format` (`db` ou `sql`, padrão: `db`)
    - `--keep` (padrão: 7)
    - `--help` mostra uso
  - Usa apenas stdlib: `sqlite3`, `gzip`, `shutil`, `argparse`, `datetime`, `pathlib`
  - Não altera `schema.sql`, `models.py`, `conftest.py`
  - `db.py` só se precisar de helper mínimo (ex.: `count_rows` já existe)

### O que NÃO entra
- Novas dependências (apenas stdlib)
- Upload para nuvem, S3, etc. — fora do escopo
- Agendamento/cron — o job é chamado externamente (ex.: systemd, cron, orchestrator)
- Tabelas que não existam no schema (apenas exporta o que tiver)

## Mudanças por módulo

### 1. `engine/jobs/__init__.py` (novo)
```python
# Vazio ou exports públicos
```

### 2. `engine/jobs/backup.py` (novo)
**Assinaturas principais:**
```python
from pathlib import Path

def export_database(
    db_path: str,
    output_dir: str,
    format: str = "db",
    keep: int = 7,
) -> Path:
    """
    Exporta o banco SQLite para arquivo compactado com rotação.

    Args:
        db_path: Caminho do arquivo .db origem (ex.: data/robo.db)
        output_dir: Pasta de destino dos backups (ex.: data/backups/)
        format: "db" (copia binária .db.gz) ou "sql" (dump .sql.gz)
        keep: Quantos backups mais recentes manter (padrão 7)

    Returns:
        Path do arquivo de backup criado.

    Raises:
        FileNotFoundError: se db_path não existe
        ValueError: se format inválido
    """
    ...

def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Retorna código de saída (0=sucesso)."""
    ...
```

**Detalhes de implementação:**
- `format="db"`: usar `shutil.copy2` + `gzip.open` para comprimir o arquivo .db inteiro
- `format="sql"`: usar `sqlite3.connect(db_path).iterdump()` + `gzip.open` para escrever dump
- Nome do arquivo: `backup_YYYYMMDD_HHMMSS.{db|sql}.gz` (UTC)
- Rotação: listar `output_dir/backup_*.gz`, ordenar por mtime decrescente, apagar excedentes
- Criar `output_dir` se não existir (`Path.mkdir(parents=True, exist_ok=True)`)
- Logs mínimos via `print()` (stdout) para CLI, sem `logging` module

### 3. `tests/test_44_backup.py` (novo)
**Fixtures:** `tmp_path` do pytest para banco e pasta de saída temporários.
**Casos de teste:**
1. **export_database formato db**: cria `.db.gz`, arquivo existe e é gzip válido, conteudo igual ao original
2. **export_database formato sql**: cria `.sql.gz`, arquivo existe e é gzip válido, contém `CREATE TABLE` e `INSERT`
3. **Rotação keep=3**: cria 5 backups, só mantém 3 mais recentes
4. **CLI main db**: `main(["--db-path", "...", "--output-dir", "...", "--format", "db"])` retorna 0
5. **CLI main sql**: `main(["--db-path", "...", "--output-dir", "...", "--format", "sql"])` retorna 0
6. **CLI ajuda**: `main(["--help"])` sai com código 0 (ou SystemExit 0)
7. **Erro db inexistente**: `export_database` levanta `FileNotFoundError`
8. **Erro formato inválido**: `export_database` levanta `ValueError`
9. **Tabelas alvo**: verificar que `journal`, `votes`, `candles`, `engine_state` (se existir) estão no backup

## Plano de testes (pytest, sem novas dependências)

Arquivo: `tests/test_44_backup.py`

- Usar `tmp_path` para isolamento total (sem rede, sem arquivos permanentes)
- Criar banco SQLite temporário com schema mínimo (copiar de `engine/storage/schema.sql` ou recriar tabelas necessárias)
- Popular com dados de teste nas tabelas `journal`, `votes`, `candles`
- Verificar arquivo gerado com `gzip.open` e `sqlite3` (para formato db) ou leitura de texto (para sql)
- Testar CLI via `main()` passando lista de args (não subprocess)

## Critérios de aceite

1. `.venv/bin/pytest tests/test_44_backup.py -q` passa (todos os testes).
2. `.venv/bin/pytest -q` roda sem erros de coleta (nenhum teste existente quebrou).
3. `engine/jobs/backup.py` usa **apenas** stdlib.
4. `export_database` é função pura (determinística, sem side effects além de escrever arquivo).
5. Rotação funciona: mantém exatamente `keep` arquivos mais recentes.
6. CLI `python -m engine.jobs.backup --help` mostra uso e sai.
7. `PROGRESS.md` atualizado com estado da tarefa e 2 linhas de nota para próxima sessão.
8. **Não alterados**: `schema.sql`, `models.py`, `conftest.py`; `db.py` só se helper mínimo.
