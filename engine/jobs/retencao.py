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


MAX_DAYS_TO_KEEP = 3650


def cleanup_ticks(
    conn: sqlite3.Connection,
    days_to_keep: int = 14,
    dry_run: bool = False,
) -> RetencaoResult:
    """
    Apaga ticks com `epoch` mais velhos que `days_to_keep` dias (padrão 14).
    `days_to_keep` deve ser int entre 1 e MAX_DAYS_TO_KEEP (bool/float/str
    recusados: True valia 1 dia e apagava quase tudo).
    Se `dry_run=True`, só conta quantos seriam apagados sem executar o DELETE.
    Retorna `RetencaoResult` com contagem REAL apagada, corte e símbolos.
    Nunca commita transacao aberta do chamador: dentro dela usa SAVEPOINT.
    """
    if type(days_to_keep) is not int or not 1 <= days_to_keep <= MAX_DAYS_TO_KEEP:
        raise ValueError("days_to_keep deve ser int entre 1 e 3650")
    if type(dry_run) is not bool:
        raise ValueError("dry_run deve ser bool")

    start_time = time.perf_counter()
    cutoff = int(time.time()) - days_to_keep * 86400

    if dry_run:
        rows = conn.execute(
            "SELECT symbol, COUNT(*) FROM ticks WHERE epoch < ? GROUP BY symbol",
            (cutoff,),
        ).fetchall()
        symbols = sorted(r[0] for r in rows)
        total = sum(r[1] for r in rows)
    else:
        # DELETE unico com RETURNING: contagem/simbolos sao os realmente
        # apagados (contar antes e apagar depois divergia sob escrita
        # concorrente e reportava numero que nao era o do DELETE).
        dentro_tx = conn.in_transaction
        try:
            if dentro_tx:
                conn.execute("SAVEPOINT retencao_ticks")
            else:
                conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "DELETE FROM ticks WHERE epoch < ? RETURNING symbol",
                (cutoff,),
            ).fetchall()
            if dentro_tx:
                conn.execute("RELEASE retencao_ticks")
            else:
                conn.commit()
        except BaseException:
            if dentro_tx:
                conn.execute("ROLLBACK TO retencao_ticks")
                conn.execute("RELEASE retencao_ticks")
            elif conn.in_transaction:
                conn.rollback()
            raise
        total = len(rows)
        symbols = sorted({r[0] for r in rows})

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
