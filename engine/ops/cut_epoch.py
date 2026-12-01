"""Epoch de corte do banco principal (TimesFM/MiroFish cortados, 08/11/2026).

Sinais com id <= cut_signal_id sao LEGADO em quarentena: nao entram em
placar, pesos nem confianca. Banco novo/vazio nasce com 0. Ausente ou
malformado FALHA FECHADO: se existe qualquer sinal, todo o existente e legado.
"""
from __future__ import annotations
import sqlite3

KEY = "cut_epoch_signal_id"


def _max_signal_id(conn) -> int:
    try:
        return int(conn.execute("SELECT MAX(id) FROM signals").fetchone()[0] or 0)
    except sqlite3.Error:
        return 0


def read_cut_signal_id(conn) -> int:
    try:
        row = conn.execute("SELECT value FROM engine_state WHERE key=?", (KEY,)).fetchone()
    except sqlite3.Error:
        row = None
    if row is not None:
        try:
            v = int(row[0] if not hasattr(row, "keys") else row["value"])
            if v >= 0:
                return v
        except (TypeError, ValueError):
            pass
    return _max_signal_id(conn)  # falha fechado: tudo que existe e legado


def ensure_cut_epoch(conn) -> int:
    """Grava o epoch uma unica vez (idempotente). Sem permissao de escrita: so le."""
    try:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='signals'").fetchone()
        has_state = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='engine_state'").fetchone()
        if not has or not has_state:
            return read_cut_signal_id(conn)  # banco novo: o seed do schema grava 0
        row = conn.execute("SELECT value FROM engine_state WHERE key=?", (KEY,)).fetchone()
        if row is None:
            conn.execute("INSERT OR IGNORE INTO engine_state(key,value) VALUES(?,?)",
                         (KEY, str(_max_signal_id(conn))))
            conn.commit()
    except sqlite3.Error:
        pass
    return read_cut_signal_id(conn)
