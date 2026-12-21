"""Acesso ao SQLite. Completo: helpers prontos para todas as camadas."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from engine.models import Candle, EconEvent, Tick

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str) -> sqlite3.Connection:
    """Abre (e se preciso cria) o banco aplicando o schema. Retorna a conexão."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existia = path.is_file() and path.stat().st_size > 0
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    # Versao ANTES de qualquer escrita: banco mais novo que o conhecido e
    # recusado sem tocar no arquivo (schema/cut_epoch escreviam antes do
    # fail-closed), e o backup de banco antigo e do estado pre-schema.
    from engine.storage.migracoes import (MigracaoErro, aplica_migracoes,
                                          backup_antes_da_migracao,
                                          poda_backups, versao_atual)
    fez_backup = False
    if existia:
        atual = conn.execute('PRAGMA user_version').fetchone()[0]
        if atual < 0 or atual > versao_atual():
            conn.close()
            raise MigracaoErro(
                f'user_version {atual} fora do conhecido 0..{versao_atual()}')
        if atual < versao_atual():
            backup_antes_da_migracao(str(path), atual)
            fez_backup = True
    from engine.ops.cut_epoch import ensure_cut_epoch
    ensure_cut_epoch(conn)  # banco antigo: marca o legado ANTES do seed 0
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    # Migracoes por PRAGMA user_version (#96): transacao; fail-closed se o
    # banco for de versao mais nova. Backup ja feito acima (pre-schema).
    aplica_migracoes(conn, str(path), backup=False)
    if fez_backup:
        poda_backups(str(path))  # so com a migracao confirmada
    return conn


# v22n (decisão registrada, regra do dono: TODO registro tagueado
# conta=DEMO/REAL). Tabelas do painel que recebem a coluna.
TABELAS_CONTA = ('signals', 'votes', 'decisions')
_CONTA_DDL = ("conta TEXT NOT NULL DEFAULT 'DEMO'"
             " CHECK (conta IN ('DEMO','REAL'))")  # decisão registrada


def adiciona_conta_v22n(conn: sqlite3.Connection) -> None:
    """Passo da migracao v1 SEM commit (a transacao e do runner)."""
    for tabela in TABELAS_CONTA:
        colunas = [r[1] for r in conn.execute(
            'PRAGMA table_info(' + tabela + ')')]
        if colunas and 'conta' not in colunas:
            conn.execute('ALTER TABLE ' + tabela
                         + ' ADD COLUMN ' + _CONTA_DDL)


def migra_conta_v22n(conn: sqlite3.Connection) -> None:
    """Migração ADITIVA (idempotente): coluna conta NOT NULL em signals,
    votes e decisions, backfill 'DEMO' nas linhas antigas (todas DEMO).
    SQLite exige DEFAULT para ADD COLUMN NOT NULL: o default cobre o
    backfill e escritores legados; a gravacao NOVA e sempre explicita
    (verificada por teste). CHECK (conta IN ('DEMO','REAL')) autorizado
    por decisão registrada, com a emenda autorizada do teste antigo que lia
    o DEFAULT do PRAGMA como literal SQL (agora usa conta valida). Nunca remove nem
    renomeia coluna."""
    adiciona_conta_v22n(conn)
    conn.commit()


def insert_ticks(conn: sqlite3.Connection, ticks: list[Tick]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO ticks (symbol, epoch, quote, pip_size, received_ms)"
        " VALUES (?, ?, ?, ?, ?)",
        [(t.symbol, t.epoch, t.quote, t.pip_size, t.received_ms) for t in ticks],
    )
    conn.commit()


def insert_candles(conn: sqlite3.Connection, candles: list[Candle]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO candles (symbol, granularity_s, epoch, open, high, low, close)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(c.symbol, c.granularity_s, c.epoch, c.open, c.high, c.low, c.close) for c in candles],
    )
    conn.commit()


def insert_econ_events(conn: sqlite3.Connection, events: list[EconEvent]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO econ_events"
        " (release_date, currency, event_name, impact, forecast, previous, actual)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(e.release_date, e.currency, e.event_name, e.impact, e.forecast, e.previous, e.actual)
         for e in events],
    )
    conn.commit()


def log_journal(conn: sqlite3.Connection, kind: str, payload: dict) -> None:
    # issue 432: carimbo monotonico aditivo p/ ordenar recibo/STOP/
    # liquidacao sem depender do relogio de parede (ts segue igual).
    if isinstance(payload, dict) and '_mono_ns' not in payload:
        payload = {**payload, '_mono_ns': time.monotonic_ns()}
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (time.time_ns() // 1_000_000, kind, json.dumps(payload, ensure_ascii=False)),
    )
    conn.commit()


def get_engine_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM engine_state WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_engine_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES (?, ?)",
                 (key, value))
    conn.commit()


def count_rows(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
