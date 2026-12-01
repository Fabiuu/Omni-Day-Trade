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
    if days_to_keep < 1:
        raise ValueError("days_to_keep deve ser >= 1")
    
    start_time = time.perf_counter()
    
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
    
    duration_ms = (time.perf_counter() - start_time) * 1000
    
    return RetencaoResult(
        deleted_ticks=total,
        cutoff_epoch=cutoff,
        symbols_affected=symbols,
        duration_ms=duration_ms,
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
