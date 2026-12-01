"""Strict, read-only import of portable collector OHLC captures."""
from __future__ import annotations

import csv
from contextlib import closing
import hashlib
import io
import json
import math
import re
import sqlite3
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from engine.models import Candle

MAX_BYTES = 32 * 1024 * 1024
MAX_ROWS = 100_000
MAX_EPOCH = 253402300799
SYMBOLS = {"R_100", "R_75", "R_50"}
GRANULARITIES = {60, 120, 180, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400}
COLUMNS = ("symbol", "granularity_s", "epoch", "open", "high", "low", "close")


class CandleImportError(ValueError):
    """Input is not a valid portable candle dataset."""


@dataclass(frozen=True)
class CandleDataset:
    candles: tuple[Candle, ...]
    symbol: str
    granularity_s: int
    mode: str
    source_kind: str
    excluded_open_count: int
    gaps: tuple[tuple[int, int], ...]
    source_sha256: str
    provenance: dict


def _path_bytes(path: Path) -> bytes:
    path = Path(path)
    try:
        if any(part.is_symlink() for part in (path, *path.parents)) or not stat.S_ISREG(path.stat().st_mode):
            raise CandleImportError("A entrada deve ser arquivo regular, sem symlink.")
        if path.stat().st_size > MAX_BYTES:
            raise CandleImportError("Arquivo excede o limite de 32 MiB.")
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except CandleImportError:
        raise
    except OSError as e:
        raise CandleImportError(f"Não foi possível ler o arquivo: {e}") from e
    if len(data) > MAX_BYTES:
        raise CandleImportError("Arquivo excede o limite de 32 MiB.")
    return data


def _epoch(value, sqlite=False):
    if sqlite:
        if isinstance(value, bool) or not isinstance(value, int):
            raise CandleImportError("epoch SQLite deve ser inteiro.")
        n = value
    else:
        if not isinstance(value, str) or len(value) > 12 or not re.fullmatch(r"[0-9]+", value):
            raise CandleImportError("epoch CSV deve conter apenas dígitos inteiros.")
        n = int(value)
    if not 0 <= n <= MAX_EPOCH or n % 60:
        raise CandleImportError("epoch fora do intervalo ou não alinhado a 60s.")
    return n


def _price(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise CandleImportError("Preço deve ser decimal finito.")
    s = str(value)
    if len(s) > 64 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", s):
        raise CandleImportError("Preço decimal inválido.")
    n = float(s)
    if not math.isfinite(n):
        raise CandleImportError("Preço deve ser finito.")
    return n


def _validate(rows, as_of, source_kind, mode, digest, metadata, *, sqlite_input=False):
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
        raise CandleImportError("as_of deve ser datetime com fuso explícito.")
    if source_kind not in {"synthetic", "public_capture"} or mode != "binary":
        raise CandleImportError("source_kind ou mode não suportado.")
    if not rows:
        raise CandleImportError("Dataset vazio: nenhum candle importável.")
    candles = []
    for row in rows:
        symbol, gran, epoch, *prices = row
        if not isinstance(symbol, str) or symbol not in SYMBOLS:
            raise CandleImportError("Símbolo não permitido; símbolos desconhecidos são rejeitados.")
        if isinstance(gran, bool) or not isinstance(gran, int) or gran not in GRANULARITIES:
            raise CandleImportError("Granularidade não suportada.")
        e = _epoch(epoch, sqlite_input)
        o, h, l, c = map(_price, prices)
        if h < max(o, c) or l > min(o, c) or h < l:
            raise CandleImportError(f"OHLC inválido no epoch {e}.")
        candles.append(Candle(symbol, gran, e, o, h, l, c))
    symbol, gran = candles[0].symbol, candles[0].granularity_s
    if any(c.symbol != symbol or c.granularity_s != gran for c in candles):
        raise CandleImportError("Dataset deve conter um único símbolo e granularidade.")
    if any(a.epoch >= b.epoch for a, b in zip(candles, candles[1:])):
        raise CandleImportError("Epochs duplicados ou fora de ordem.")
    cutoff = int(as_of.astimezone(timezone.utc).timestamp())
    if any(c.epoch > cutoff for c in candles):
        raise CandleImportError("Há candle com epoch posterior a as_of.")
    closed = tuple(c for c in candles if c.epoch + gran <= cutoff)
    excluded = len(candles) - len(closed)
    if not closed:
        raise CandleImportError("Todos os candles estão abertos em as_of; dataset sem candles fechados.")
    gaps = tuple((a.epoch, b.epoch) for a, b in zip(closed, closed[1:]) if b.epoch - a.epoch != gran)
    if metadata and (metadata["requested_symbol"] != symbol or metadata["requested_granularity_s"] != gran):
        raise CandleImportError("Identidade do sidecar diverge do dataset.")
    prov = dict(metadata or {})
    prov.update({"source_verified": False, "outcome_kind": "ohlc_proxy_not_demo_contract",
                 "row_count": len(candles), "closed_count": len(closed),
                 "excluded_open_count": excluded, "gaps": [list(g) for g in gaps],
                 "first_epoch": closed[0].epoch, "last_epoch": closed[-1].epoch})
    return CandleDataset(closed, symbol, gran, mode, source_kind, excluded, gaps, digest, prov)


def _sidecar(path):
    if path is None:
        return {}
    data = _path_bytes(Path(path))
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as e:
        raise CandleImportError("Sidecar JSON inválido.") from e
    required = {"source", "method", "requested_symbol", "requested_granularity_s", "received_count", "received_first_epoch", "received_last_epoch", "collection_utc_ms", "guard_status", "read_only"}
    if not isinstance(obj, dict) or not required <= obj.keys() or obj.get("read_only") is not True or obj.get("guard_status") != "ok":
        raise CandleImportError("Sidecar sem formato/guard válido.")
    allowed_sources = {"wss://ws.derivws.com/websockets/v3", "wss://ws.derivws.com/websockets/v3?app_id=1089"}
    if not isinstance(obj["source"], str) or obj["source"] not in allowed_sources or obj["method"] != "ticks_history":
        raise CandleImportError("Origem/método do sidecar inválido.")
    if not isinstance(obj["requested_symbol"], str) or obj["requested_symbol"] not in SYMBOLS or type(obj["requested_granularity_s"]) is not int or obj["requested_granularity_s"] not in GRANULARITIES:
        raise CandleImportError("Identidade do sidecar inválida.")
    if type(obj["received_count"]) is not int or not 1 <= obj["received_count"] <= 5000:
        raise CandleImportError("Contagem do sidecar inválida.")
    first = _epoch(obj["received_first_epoch"], True)
    last = _epoch(obj["received_last_epoch"], True)
    if first > last or (obj["received_count"] == 1) != (first == last):
        raise CandleImportError("Intervalo do sidecar inválido.")
    if type(obj["collection_utc_ms"]) is not int or not 0 < obj["collection_utc_ms"] <= MAX_EPOCH * 1000:
        raise CandleImportError("Instante de coleta do sidecar inválido.")
    # Never propagate arbitrary fields or embedded instructions to reports.
    return {key: obj[key] for key in required}


def load_candle_csv(path, *, as_of: datetime, source_kind: str = "public_capture", mode: str = "binary", provenance_path=None) -> CandleDataset:
    data = _path_bytes(Path(path))
    try:
        text = data.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(reader)
        if tuple(header) != COLUMNS or len(set(header)) != len(header):
            raise CandleImportError("Cabeçalho CSV deve conter exatamente as colunas do coletor, na ordem esperada.")
        rows = []
        for row in reader:
            if len(row) != len(COLUMNS):
                raise CandleImportError("Linha CSV com células ausentes ou extras.")
            rows.append((row[0], _epoch(row[1]), row[2], *row[3:]))
            if len(rows) > MAX_ROWS:
                raise CandleImportError("Arquivo excede 100000 linhas.")
    except (UnicodeError, csv.Error, StopIteration) as e:
        raise CandleImportError("CSV UTF-8/estrito inválido ou sem cabeçalho.") from e
    return _validate(rows, as_of, source_kind, mode, hashlib.sha256(data).hexdigest(), _sidecar(provenance_path))


def _bad_epoch():
    raise CandleImportError("granularity_s CSV deve conter dígitos inteiros.")


def load_candle_sqlite(path, *, as_of: datetime, source_kind: str = "public_capture", mode: str = "binary", provenance_path=None) -> CandleDataset:
    data = _path_bytes(Path(path))
    # Do not ignore uncheckpointed WAL/journal state or let SQLite touch source files.
    for suffix in ("-wal", "-journal"):
        if Path(str(path) + suffix).exists():
            raise CandleImportError("Feche o coletor e forneça banco sem WAL/journal ativo.")
    if data[:16] != b"SQLite format 3\x00" or data[18:20] != b"\x01\x01":
        raise CandleImportError("SQLite deve ser snapshot fechado, sem modo WAL.")
    try:
        with closing(sqlite3.connect(":memory:")) as con:
            con.deserialize(data)
            con.execute("PRAGMA query_only=ON")
            kind = con.execute("SELECT type FROM sqlite_master WHERE name='candles'").fetchone()
            if kind != ("table",):
                raise CandleImportError("candles deve ser tabela, não view.")
            info = con.execute("PRAGMA table_info(candles)").fetchall()
            if tuple(r[1] for r in info) != COLUMNS:
                raise CandleImportError("Schema candles SQLite incompatível.")
            cur = con.execute("SELECT symbol,granularity_s,epoch,open,high,low,close FROM candles")
            rows = cur.fetchmany(MAX_ROWS + 1)
    except CandleImportError:
        raise
    except sqlite3.Error as e:
        raise CandleImportError("Banco SQLite inválido ou sem tabela candles.") from e
    if len(rows) > MAX_ROWS:
        raise CandleImportError("Banco excede 100000 linhas.")
    return _validate(rows, as_of, source_kind, mode, hashlib.sha256(data).hexdigest(), _sidecar(provenance_path), sqlite_input=True)
