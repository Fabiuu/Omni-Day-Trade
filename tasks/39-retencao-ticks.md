# Tarefa 39 — Retenção e compactação de ticks

## Objetivo

Apagar ticks brutos antigos para evitar crescimento ilimitado do banco, mantendo candles e journal intactos. Roda sob demanda ou via cron.

## Arquivos que você pode criar/alterar

- `engine/jobs/retencao.py` (novo)
- `tests/test_39_retencao.py` (novo)
- `engine/storage/db.py` (apenas se precisar de helper de delete, mínimo)

Não toque em `schema.sql` — a tabela `ticks` já existe, só `DELETE` por `epoch`.

## Implementação exata

### `engine/jobs/retencao.py`

```python
"""Retenção de dados: apaga ticks antigos. Completo: sem dependências externas."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass


@dataclass
class RetencaoResult:
    deleted_ticks: int
    cutoff_epoch: int
    symbols_affected: list[str]
    duration_ms: float


def cleanup_ticks(
    conn: sqlite3.Connection,
    days_to_keep: int = 14,
    dry_run: bool = False,
) -> RetencaoResult:
    """
    Apaga ticks com `epoch` mais velhos que `days_to_keep` dias (padrão 14).
    `days_to_keep` deve ser >= 1.
    Se `dry_run=True`, só conta quantos seriam apagados sem executar o DELETE.
    Retorna `RetencaoResult` com contagem, corte e símbolos afetados.
    """
    # Calcular epoch de corte (agora - dias * 86400)
    cutoff = int(time.time()) - days_to_keep * 86400
    
    # Contar e listar símbolos afetados ANTES do delete
    cursor = conn.execute(
        "SELECT symbol, COUNT(*) as cnt FROM ticks WHERE epoch < ? GROUP BY symbol",
        (cutoff,),
    )
    rows = cursor.fetchall()
    symbols = [r["symbol"] for r in rows]
    total = sum(r["cnt"] for r in rows)
    
    if not dry_run and total > 0:
        conn.execute("DELETE FROM ticks WHERE epoch < ?", (cutoff,))
        conn.commit()
    
    return RetencaoResult(
        deleted_ticks=total,
        cutoff_epoch=cutoff,
        symbols_affected=symbols,
        duration_ms=0.0,  # opcional, pode medir se quiser
    )


def main() -> None:
    """Entry point CLI: lê DATABASE_PATH e RETENCAO_DIAS do ambiente (.env)."""
    import os
    from engine.storage.db import connect
    
    db_path = os.getenv("DATABASE_PATH", "data/robo.db")
    days = int(os.getenv("RETENCAO_DIAS", "14"))
    dry = os.getenv("RETENCAO_DRY_RUN", "").lower() in ("1", "true", "yes")
    
    conn = connect(db_path)
    try:
        result = cleanup_ticks(conn, days_to_keep=days, dry_run=dry)
        print(
            f"Retencao: deleted={result.deleted_ticks} "
            f"cutoff_epoch={result.cutoff_epoch} "
            f"symbols={result.symbols_affected} "
            f"dry_run={dry}"
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
```

### `tests/test_39_retencao.py`

```python
"""Tarefa 39: retenção de ticks. Falha até a tarefa ser implementada."""
import time
import pytest

from engine.storage import db
from engine.jobs.retencao import cleanup_ticks, RetencaoResult


@pytest.fixture
def temp_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    conn = db.connect(db_path)
    yield conn
    conn.close()


def test_cleanup_apaga_ticks_antigos(temp_db):
    now = int(time.time())
    old = now - 20 * 86400  # 20 dias atrás
    recent = now - 5 * 86400  # 5 dias atrás
    
    # Inserir ticks antigos e recentes para dois símbolos
    from engine.models import Tick
    ticks = [
        Tick("R_100", old, 100.0, 0.001, now),
        Tick("R_100", recent, 101.0, 0.001, now),
        Tick("R_75", old, 50.0, 0.001, now),
        Tick("R_75", recent, 51.0, 0.001, now),
    ]
    db.insert_ticks(temp_db, ticks)
    
    # Rodar limpeza com 14 dias (padrão) - deve apagar os de 20 dias
    result = cleanup_ticks(temp_db, days_to_keep=14)
    
    assert result.deleted_ticks == 2
    assert result.cutoff_epoch <= now - 13 * 86400  # ~14 dias
    assert set(result.symbols_affected) == {"R_100", "R_75"}
    
    # Verificar que só restam os recentes
    remaining = db.count_rows(temp_db, "ticks")
    assert remaining == 2
    rows = temp_db.execute("SELECT symbol, epoch FROM ticks").fetchall()
    assert all(r["epoch"] >= recent for r in rows)


def test_cleanup_mantem_candles_e_journal(temp_db):
    now = int(time.time())
    old = now - 20 * 86400
    
    from engine.models import Tick, Candle
    db.insert_ticks(temp_db, [Tick("R_100", old, 100.0, 0.001, now)])
    db.insert_candles(temp_db, [Candle("R_100", 60, old, 100.0, 101.0, 99.0, 100.5)])
    db.log_journal(temp_db, "signal", {"symbol": "R_100", "epoch": old})
    
    cleanup_ticks(temp_db, days_to_keep=14)
    
    # Ticks apagados, candles e journal intactos
    assert db.count_rows(temp_db, "ticks") == 0
    assert db.count_rows(temp_db, "candles") == 1
    assert db.count_rows(temp_db, "journal") == 1


def test_cleanup_dry_run_nao_apaga(temp_db):
    now = int(time.time())
    old = now - 20 * 86400
    
    from engine.models import Tick
    db.insert_ticks(temp_db, [Tick("R_100", old, 100.0, 0.001, now)])
    
    result = cleanup_ticks(temp_db, days_to_keep=14, dry_run=True)
    
    assert result.deleted_ticks == 1
    assert db.count_rows(temp_db, "ticks") == 1  # não apagou


def test_cleanup_zero_dias_levanta_erro(temp_db):
    with pytest.raises(ValueError):
        cleanup_ticks(temp_db, days_to_keep=0)


def test_cleanup_sem_ticks_antigos_retorna_zero(temp_db):
    now = int(time.time())
    recent = now - 1 * 86400
    
    from engine.models import Tick
    db.insert_ticks(temp_db, [Tick("R_100", recent, 100.0, 0.001, now)])
    
    result = cleanup_ticks(temp_db, days_to_keep=14)
    
    assert result.deleted_ticks == 0
    assert result.symbols_affected == []
    assert db.count_rows(temp_db, "ticks") == 1
```

## Não faça

- Não altere `schema.sql` nem crie tabelas novas.
- Não apague candles, journal, signals, votes, decisions, orders ou stats.
- Não use `VACUUM` (opcional, fora do escopo).
- Não adicione dependências.

## Critério de pronto

1. `.venv/bin/pytest tests/test_39_retencao.py -q` passa (5 testes).
2. `.venv/bin/pytest -q` roda sem erros de coleta.
3. `PROGRESS.md` atualizado: tarefa 39 `concluída` + nota de 2 linhas.
