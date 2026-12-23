"""Runner de migracao do omni.db por PRAGMA user_version (issue #96).

Regras: so ADITIVO (nunca remove nem renomeia tabela/coluna); cada passo
sobe o user_version de N-1 para N dentro da MESMA transacao (BEGIN
IMMEDIATE ... COMMIT): falhou, ROLLBACK e o banco fica como estava.
Fail-closed: user_version MAIOR que o conhecido (banco de versao mais
nova) levanta MigracaoErro e nada e escrito. Lock: busy_timeout (30s) +
retry com backoff no BEGIN IMMEDIATE; se ainda travar, MigracaoErro claro
(nunca segue sem migrar). Quem perdeu a corrida relê user_version DEPOIS do
lock e vira no-op. Banco ja existente recebe copia de seguranca pela API
.backup() do SQLite (segura com WAL), na subpasta backups/ ao lado do banco,
nome com versao+timestamp, mantendo os 5 ultimos. Idempotente: na versao
atual nao faz nada (sem backup).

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


EPISODIO_FLAGS_DDL = (
    'CREATE TABLE IF NOT EXISTS episodio_flags ('
    'episodio_id TEXT NOT NULL, '
    'flag TEXT NOT NULL, '
    'ativa INTEGER NOT NULL CHECK (ativa IN (0, 1)), '
    'ts_ms INTEGER NOT NULL, '
    'PRIMARY KEY (episodio_id, flag))'
)


def _v2_episodio_flags(conn: sqlite3.Connection) -> None:
    """F1: flags ODT_FLAG ativas por episodio (so aditivo; sem CREATE em runtime)."""
    conn.execute(EPISODIO_FLAGS_DDL)


def _v3_abstain_votes(conn: sqlite3.Connection) -> None:
    """Issue #270 (decisão registrada 09/12): ABSTAIN no SQLite — colunas
    opcionais abstain (INTEGER) e abstain_reason (TEXT) em votes, default
    NULL (compat: bancos antigos e INSERTs antigos seguem valendo; NULL
    NUNCA significa voto contra — approve=0 continua sendo o "contra").
    Idempotente: PRAGMA table_info antes de cada ADD COLUMN."""
    cols = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    if not cols:
        return
    if 'abstain' not in cols:
        conn.execute('ALTER TABLE votes ADD COLUMN abstain INTEGER')
    if 'abstain_reason' not in cols:
        conn.execute('ALTER TABLE votes ADD COLUMN abstain_reason TEXT')


# (versao_alvo, passo). Ordem estrita, versoes consecutivas a partir de 1.
def _v4_medidor_origem(conn: sqlite3.Connection) -> None:
    """#96: medidor_acertos antigo sem origem sobe pela migracao
    versionada, nao por DDL/ALTER em runtime."""
    from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
    conn.execute(MEDIDOR_ACERTOS_DDL)
    cols = {r[1] for r in conn.execute('PRAGMA table_info(medidor_acertos)')}
    if 'origem' not in cols:
        conn.execute(
            "ALTER TABLE medidor_acertos ADD COLUMN origem TEXT"
            " NOT NULL DEFAULT 'real'")


def _v5_voto_late(conn: sqlite3.Connection) -> None:
    """Bug 35: voto que perdeu o prazo da borda fica gravado como
    late=1 (auditoria), sem contar para quorum/decisao. Coluna
    aditiva opcional; NULL = voto no prazo/legado."""
    cols = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    if cols and 'late' not in cols:
        conn.execute('ALTER TABLE votes ADD COLUMN late INTEGER')


MIGRACOES: List[Tuple[int, Callable[[sqlite3.Connection], None]]] = [
    (1, _v1_baseline),
    (2, _v2_episodio_flags),
    (3, _v3_abstain_votes),
    (4, _v4_medidor_origem),
    (5, _v5_voto_late),
]


def versao_atual() -> int:
    return MIGRACOES[-1][0] if MIGRACOES else 0


BUSY_TIMEOUT_MS = 30000
TENTATIVAS_LOCK = 4
BACKOFF_S = 0.5
BACKUPS_MANTIDOS = 5
PASTA_BACKUPS = 'backups'


def _backup(conn: sqlite3.Connection, db_path: Path, de_versao: int) -> Path:
    pasta = db_path.parent / PASTA_BACKUPS
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f'{db_path.name}.v{de_versao}-{time.time_ns()}.bak'
    # A conexao que migra ja segura o lock de escrita (backup a partir dela
    # trava); leitor separado ve o snapshot pre-migracao (consistente, WAL ok).
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)  # API de backup do SQLite: consistente com WAL
    except BaseException:
        dst.close()
        src.close()
        destino.unlink(missing_ok=True)  # parcial nao conta nem poda os bons
        raise
    dst.close()
    src.close()
    # poda SO depois da migracao confirmada (quem chama decide): podar
    # antes apagava backups bons mesmo se a migracao falhasse em seguida
    return destino


def backup_antes_da_migracao(db_path: str, de_versao: int) -> Path:
    return _backup(None, Path(db_path), de_versao)


def poda_backups(db_path: str) -> None:
    path = Path(db_path)
    _poda_backups(path.parent / PASTA_BACKUPS, path.name)


def _poda_backups(pasta: Path, nome_db: str) -> None:
    antigos = sorted(pasta.glob(f'{nome_db}.v*.bak'),
                     key=lambda q: (q.stat().st_mtime_ns, q.name))
    for q in antigos[:-BACKUPS_MANTIDOS]:
        q.unlink()


def _begin_com_retry(conn: sqlite3.Connection, tentativas: int,
                     backoff_s: float) -> None:
    ultimo = None
    for n in range(max(1, tentativas)):
        try:
            conn.execute('BEGIN IMMEDIATE')
            return
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if 'locked' not in msg and 'busy' not in msg:
                raise
            ultimo = exc
            if n + 1 < tentativas:
                time.sleep(backoff_s * (2 ** n))
    raise MigracaoErro(f'banco travado: nao foi possivel obter o lock de '
                       f'migracao ({ultimo}); migracao NAO aplicada')


def aplica_migracoes(conn: sqlite3.Connection, db_path: Optional[str] = None,
                     backup: bool = False, *,
                     busy_timeout_ms: int = BUSY_TIMEOUT_MS,
                     tentativas: int = TENTATIVAS_LOCK,
                     backoff_s: float = BACKOFF_S) -> int:
    """Sobe o banco ate versao_atual(); devolve o user_version final."""
    alvo = versao_atual()
    atual = conn.execute('PRAGMA user_version').fetchone()[0]
    if atual < 0 or atual > alvo:
        raise MigracaoErro(f'user_version {atual} fora do conhecido 0..{alvo}')
    if atual == alvo:
        return atual
    if conn.in_transaction:
        # nunca commitar trabalho do chamador para migrar: ele decide
        raise MigracaoErro('conexao com transacao aberta; migracao recusada')
    conn.execute(f'PRAGMA busy_timeout = {int(busy_timeout_ms)}')
    _begin_com_retry(conn, tentativas, backoff_s)
    try:
        # relê DEPOIS do lock: quem perdeu a corrida ve a versao nova e vira no-op
        atual = conn.execute('PRAGMA user_version').fetchone()[0]
        if atual < 0 or atual > alvo:
            raise MigracaoErro(f'user_version {atual} fora do conhecido 0..{alvo}')
        if atual == alvo:
            conn.rollback()
            return atual
        fez_backup = False
        if backup and db_path:
            # .backup() sob o lock de escrita: copia consistente do estado pre-migracao
            _backup(conn, Path(db_path), atual)
            fez_backup = True
        for versao, passo in MIGRACOES:
            if versao > atual:
                passo(conn)
                conn.execute(f'PRAGMA user_version = {int(versao)}')
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if fez_backup:
        poda_backups(db_path)  # so com a migracao confirmada
    return conn.execute('PRAGMA user_version').fetchone()[0]
