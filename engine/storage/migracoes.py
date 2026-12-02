"""Runner de migracao do omni.db por PRAGMA user_version (issue #96).

Regras: so ADITIVO (nunca remove nem renomeia tabela/coluna); cada passo
sobe o user_version de N-1 para N dentro da MESMA transacao (BEGIN
IMMEDIATE ... COMMIT): falhou, ROLLBACK e o banco fica como estava.
Fail-closed: user_version MAIOR que o conhecido (banco de versao mais
nova) levanta MigracaoErro e nada e escrito. Banco ja existente recebe
copia de seguranca (API de backup do SQLite) ANTES do primeiro passo
pendente. Idempotente: na versao atual nao faz nada (sem backup).

Baseline v1 = o que o connect() ja garantia a cada abertura: coluna
conta em signals/votes/decisions (migra_conta_v22n) + tabela
medidor_acertos. Banco antigo (user_version 0) so sobe pelo v1, sem
perder dado. Passos novos (ex.: episodio_flags) entram ao final da lista.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple


class MigracaoErro(RuntimeError):
    pass


def _v1_baseline(conn: sqlite3.Connection) -> None:
    from engine.storage.db import adiciona_conta_v22n
    from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
    adiciona_conta_v22n(conn)
    conn.execute(MEDIDOR_ACERTOS_DDL)


# (versao_alvo, passo). Ordem estrita, versoes consecutivas a partir de 1.
MIGRACOES: List[Tuple[int, Callable[[sqlite3.Connection], None]]] = [
    (1, _v1_baseline),
]


def versao_atual() -> int:
    return MIGRACOES[-1][0] if MIGRACOES else 0


def _backup(conn: sqlite3.Connection, db_path: Path, de_versao: int) -> Path:
    destino = db_path.with_name(
        f'{db_path.name}.bak-pre-migracao-v{de_versao}-{int(time.time())}')
    dst = sqlite3.connect(str(destino))
    try:
        conn.backup(dst)
    finally:
        dst.close()
    return destino


def aplica_migracoes(conn: sqlite3.Connection, db_path: Optional[str] = None,
                     backup: bool = False) -> int:
    """Sobe o banco ate versao_atual(); devolve o user_version final."""
    alvo = versao_atual()
    atual = conn.execute('PRAGMA user_version').fetchone()[0]
    if atual > alvo:
        raise MigracaoErro(f'user_version {atual} maior que o conhecido {alvo}')
    if atual == alvo:
        return atual
    if conn.in_transaction:
        conn.commit()
    if backup and db_path:
        _backup(conn, Path(db_path), atual)
    conn.execute('BEGIN IMMEDIATE')
    try:
        # relê dentro do lock: outro processo pode ter migrado entre a leitura e o BEGIN
        atual = conn.execute('PRAGMA user_version').fetchone()[0]
        if atual > alvo:
            raise MigracaoErro(f'user_version {atual} maior que o conhecido {alvo}')
        for versao, passo in MIGRACOES:
            if versao > atual:
                passo(conn)
                conn.execute(f'PRAGMA user_version = {int(versao)}')
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return conn.execute('PRAGMA user_version').fetchone()[0]
