# -*- coding: utf-8 -*-
"""Catálogo de cobertura: snapshots as-of append-only (frente D, v3).

Resposta ao dev A (rodada do patch8 v2):
(1) deadline é GATE: verificado ANTES de varrer e ANTES de publicar, não só a
    cada N linhas/opcodes;
(2) progress_handler: rebuild EXIGE conexão exclusiva/dedicada declarada
    (exclusive_conn=True) - set_progress_handler apagaria o handler do caller
    em conexão compartilhada, então conexão compartilhada é REJEITADA;
(3) SEMÂNTICA as_of POR CANDLE EPOCH: as_of_epoch filtra barras por epoch de
    candle (epoch < as_of_epoch). NÃO é replay de ingestão: backfill/correção
    posterior com epoch antigo ENTRA num rebuild posterior de mesmo as_of.
    built_at_epoch é informativo e NUNCA filtra leitura;
(4) budget por round/conta: removido daqui - é do B (9b4ea8c);
(5) NUNCA commita: rebuild EXIGE transação aberta do chamador
    (caller_transaction_required se não houver) - RELEASE de savepoint externo
    commitaria uma transação implícita, então transação ausente é rejeitada.

Leitura: último as_of com as_of_epoch <= cutoff, 1 linha por PK. Append-only:
conflito de PK = erro, nunca sobrescrita; histórico preservado para replay
as_of por candle epoch. Arquivo NOVO e aditivo. Sem rede, sem dependências.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Optional

from engine.data.history_repository import BASE_GRANULARITY_S

CATALOG_SCHEMA = "omnidayt.coverage_catalog.v3"

DDL = """
CREATE TABLE IF NOT EXISTS coverage_catalog (
    symbol TEXT NOT NULL,
    base_granularity_s INTEGER NOT NULL,
    as_of_epoch INTEGER NOT NULL,
    first_epoch INTEGER,
    last_epoch INTEGER,
    bar_count INTEGER NOT NULL,
    gap_count INTEGER NOT NULL,
    catalog_version INTEGER NOT NULL,
    built_at_epoch INTEGER NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, base_granularity_s, as_of_epoch)
)
"""

OPCODE_TICKS_DEFAULT = 500      # ~500 mil opcodes por rebuild; declarado
SCAN_ROWS_DEFAULT = 1_000_000   # teto de linhas varridas; declarado, injetável
_DEADLINE_CHECK_EVERY = 4096    # linhas entre verificações de deadline no meio


class CatalogError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def ensure_table(conn: Any) -> None:
    conn.execute(DDL)


def _row_to_dict(symbol: str, gran: int, r: Any) -> dict:
    return {
        "schema": CATALOG_SCHEMA,
        "symbol": symbol,
        "base_granularity_s": gran,
        "as_of_epoch": int(r[0]),
        "first_epoch": r[1],
        "last_epoch": r[2],
        "bar_count": int(r[3]),
        "gap_count": int(r[4]),
        "catalog_version": int(r[5]),
        "built_at_epoch": int(r[6]),
        "source": r[7],
    }


_SELECT = ("SELECT as_of_epoch, first_epoch, last_epoch, bar_count,"
           " gap_count, catalog_version, built_at_epoch, source"
           " FROM coverage_catalog"
           " WHERE symbol=? AND base_granularity_s=?")


def latest_snapshot(conn: Any, symbol: str, cutoff_epoch: int,
                    base_granularity_s: int = BASE_GRANULARITY_S) -> Optional[dict]:
    """Último as_of com as_of_epoch <= cutoff (1 linha, índice PK).
    Levanta OperationalError se a tabela não existir - o chamador faz fallback
    (tabela ausente != cobertura zero)."""
    row = conn.execute(
        _SELECT + " AND as_of_epoch<=? ORDER BY as_of_epoch DESC LIMIT 1",
        (symbol, base_granularity_s, cutoff_epoch),
    ).fetchone()
    return _row_to_dict(symbol, base_granularity_s, row) if row else None


def snapshot_as_of(conn: Any, symbol: str, as_of_epoch: int,
                   base_granularity_s: int = BASE_GRANULARITY_S) -> Optional[dict]:
    """Replay exato de um as_of (por candle epoch)."""
    row = conn.execute(
        _SELECT + " AND as_of_epoch=?",
        (symbol, base_granularity_s, as_of_epoch),
    ).fetchone()
    return _row_to_dict(symbol, base_granularity_s, row) if row else None


def catalog_covers(row: dict, cutoff_epoch: int) -> bool:
    """O as_of só responde pelo cutoff se viu dados até o minuto do cutoff.
    Como todo dado do as_of tem epoch < as_of_epoch <= cutoff, nunca vaza
    futuro POR CANDLE EPOCH. as_of vazio (last_epoch None) NÃO prova ausência."""
    if row.get("as_of_epoch") is None or row["as_of_epoch"] > cutoff_epoch:
        return False
    last = row.get("last_epoch")
    return last is not None and cutoff_epoch <= int(last) + BASE_GRANULARITY_S


def rebuild_catalog(
    conn: Any,
    symbol: str,
    *,
    as_of_epoch: int,
    now_epoch: int,
    exclusive_conn: bool = False,
    max_opcode_ticks: int = OPCODE_TICKS_DEFAULT,
    max_rows: int = SCAN_ROWS_DEFAULT,
    monotonic: Any = None,
    deadline_mono: Optional[float] = None,
) -> dict:
    """Grava UM as_of append-only (só barras com candle epoch < as_of_epoch).
    FORA do ciclo de decisão.

    Pré-condições duras (rejeição, não default):
    - exclusive_conn=True obrigatório: o progress_handler é desta conexão e
      apagaria o do caller em conexão compartilhada;
    - transação do chamador ABERTA (conn.in_transaction): este módulo NUNCA
      commita; RELEASE de savepoint externo commitaria uma transação
      implícita, então a transação é exigida, não criada.

    Streaming (sem fetchall), deadline verificado antes de varrer, no meio
    (a cada 4096 linhas) e antes de publicar. Abort não escreve nada.
    """
    import time as _time

    mono = monotonic or _time.monotonic
    if not exclusive_conn:
        raise CatalogError("exclusive_connection_required")
    if isinstance(as_of_epoch, bool) or not isinstance(as_of_epoch, int) \
            or as_of_epoch % BASE_GRANULARITY_S != 0:
        raise CatalogError("invalid_as_of_epoch")
    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
        raise CatalogError("invalid_max_rows")
    if not conn.in_transaction:
        # RELEASE do savepoint externo COMMITARIA: exigir tx do chamador
        raise CatalogError("caller_transaction_required")
    ensure_table(conn)

    def _aborted(reason: str, ticks: int, rows: int) -> dict:
        return {
            "status": "aborted",
            "abort_reason": reason,
            "opcode_ticks": ticks,
            "rows_scanned": rows,
            "symbol": symbol,
            "as_of_epoch": as_of_epoch,
        }

    # deadline é GATE: antes de varrer
    if deadline_mono is not None and mono() > deadline_mono:
        return _aborted("deadline", 0, 0)

    state = {"ticks": 0}

    def _handler() -> int:
        state["ticks"] += 1
        if state["ticks"] > max_opcode_ticks:
            return 1
        if deadline_mono is not None and mono() > deadline_mono:
            return 1
        return 0

    conn.execute("SAVEPOINT coverage_rebuild")
    conn.set_progress_handler(_handler, 1000)
    aborted: Optional[str] = None
    count = 0
    gaps = 0
    first: Optional[int] = None
    last: Optional[int] = None
    try:
        cur = conn.execute(
            "SELECT epoch FROM candles WHERE symbol=? AND granularity_s=?"
            " AND epoch<? ORDER BY epoch",
            (symbol, BASE_GRANULARITY_S, as_of_epoch),
        )
        prev: Optional[int] = None
        for (ep,) in cur:  # lazy: nunca materializa a janela inteira
            count += 1
            if count > max_rows:
                aborted = "scan_row_limit"
                break
            if count % _DEADLINE_CHECK_EVERY == 0 and deadline_mono is not None \
                    and mono() > deadline_mono:
                aborted = "deadline"
                break
            ep = int(ep)
            if first is None:
                first = ep
            if prev is not None and ep - prev > BASE_GRANULARITY_S:
                gaps += 1
            prev = ep
            last = ep
    except sqlite3.OperationalError:
        aborted = "opcode_tick_or_deadline_limit"
    finally:
        conn.set_progress_handler(None, 0)

    # deadline é GATE: antes de publicar
    if aborted is None and deadline_mono is not None and mono() > deadline_mono:
        aborted = "deadline"

    if aborted is not None:
        conn.execute("ROLLBACK TO coverage_rebuild")
        conn.execute("RELEASE coverage_rebuild")
        return _aborted(aborted, state["ticks"], count)

    vrow = conn.execute(
        "SELECT MAX(catalog_version) FROM coverage_catalog"
        " WHERE symbol=? AND base_granularity_s=?",
        (symbol, BASE_GRANULARITY_S),
    ).fetchone()
    version = int(vrow[0]) + 1 if vrow and vrow[0] is not None else 1
    try:
        conn.execute(
            "INSERT INTO coverage_catalog (symbol, base_granularity_s,"
            " as_of_epoch, first_epoch, last_epoch, bar_count, gap_count,"
            " catalog_version, built_at_epoch, source)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (symbol, BASE_GRANULARITY_S, as_of_epoch, first, last,
             count, gaps, version, int(now_epoch), "local_sqlite:candles"),
        )
    except sqlite3.IntegrityError:
        # append-only: mesmo as_of_epoch = conflito, NUNCA sobrescreve
        conn.execute("ROLLBACK TO coverage_rebuild")
        conn.execute("RELEASE coverage_rebuild")
        return {
            "status": "conflict",
            "abort_reason": "as_of_already_exists",
            "symbol": symbol,
            "as_of_epoch": as_of_epoch,
        }
    conn.execute("RELEASE coverage_rebuild")
    return {
        "status": "ok",
        "opcode_ticks": state["ticks"],
        "rows_scanned": count,
        "symbol": symbol,
        "as_of_epoch": as_of_epoch,
        "catalog_version": version,
        "bar_count": count,
        "gap_count": gaps,
        "first_epoch": first,
        "last_epoch": last,
    }
