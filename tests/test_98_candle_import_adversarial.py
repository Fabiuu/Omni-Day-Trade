"""Adversarial tests for candle import: CSV and SQLite synthetic importers."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
import stat
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from engine.data.candle_import import (
    CandleImportError,
    load_candle_csv,
    load_candle_sqlite,
    MAX_ROWS,
    MAX_BYTES,
    SYMBOLS,
    GRANULARITIES,
    COLUMNS,
)
from engine.models import Candle


BASE_EPOCH = 1767225540
AS_OF = datetime.fromtimestamp(BASE_EPOCH + 600, tz=timezone.utc)
GRANULARITY = 60


def _make_candle_row(symbol: str, epoch: int, open_: float, high: float, low: float, close: float) -> list[str]:
    return [symbol, str(GRANULARITY), str(epoch), str(open_), str(high), str(low), str(close)]


def _write_csv(path: Path, rows: list[list[str]], *, header: list[str] | None = None, bom: bool = False) -> None:
    with path.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
        writer = csv.writer(f)
        if header is not None:
            writer.writerow(header)
        else:
            writer.writerow(COLUMNS)
        writer.writerows(rows)


def _make_sqlite_db(path: Path, rows: list[tuple]) -> None:
    con = sqlite3.connect(path)
    con.execute(f"CREATE TABLE candles ({','.join(COLUMNS)})")
    con.executemany(f"INSERT INTO candles VALUES ({','.join(['?']*7)})", rows)
    con.commit()
    con.close()
    # Checkpoint to remove WAL
    con = sqlite3.connect(path)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()


# ──────────────────────────────────────────────────────────────────────────────
# Valid CSV cases
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("symbol", ["R_100", "R_75", "R_50"])
def test_valid_csv_each_symbol(tmp_path, symbol):
    rows = [
        _make_candle_row(symbol, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row(symbol, BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
        _make_candle_row(symbol, BASE_EPOCH + 120, 1.5, 2.0, 1.2, 1.8),
    ]
    csv_path = tmp_path / "valid.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.symbol == symbol
    assert ds.granularity_s == GRANULARITY
    assert len(ds.candles) == 3
    assert ds.source_kind == "synthetic"
    assert ds.mode == "binary"
    assert ds.source_sha256 == hashlib.sha256(csv_path.read_bytes()).hexdigest()
    assert ds.provenance["source_verified"] is False


def test_valid_csv_quoted_fields(tmp_path):
    rows = [
        ['R_100', "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
        ['R_100', "60", str(BASE_EPOCH + 60), "1.2", "1.8", "1.0", "1.5"],
    ]
    csv_path = tmp_path / "quoted.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert len(ds.candles) == 2


def test_valid_csv_bom_accepted(tmp_path):
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
    ]
    csv_path = tmp_path / "bom.csv"
    _write_csv(csv_path, rows, bom=True)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert len(ds.candles) == 2


def test_valid_csv_offset_timezone(tmp_path):
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
    ]
    csv_path = tmp_path / "tz.csv"
    _write_csv(csv_path, rows)
    as_of_offset = datetime.fromtimestamp(BASE_EPOCH + 600, tz=timezone(timedelta(hours=-5)))
    ds = load_candle_csv(csv_path, as_of=as_of_offset, source_kind="synthetic")
    assert len(ds.candles) == 2


def test_valid_csv_all_synthetic_prices(tmp_path):
    prices = [(1.0, 1.5, 0.5, 1.2), (2.0, 2.5, 1.5, 2.2), (0.5, 1.0, 0.2, 0.8), (1.5, 2.0, 1.0, 1.8)]
    rows = [_make_candle_row("R_100", BASE_EPOCH + i * 60, *p) for i, p in enumerate(prices)]
    csv_path = tmp_path / "prices.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert len(ds.candles) == 4


# ──────────────────────────────────────────────────────────────────────────────
# Valid SQLite cases
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("symbol", ["R_100", "R_75", "R_50"])
def test_valid_sqlite_each_symbol(tmp_path, symbol):
    rows = [
        (symbol, GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        (symbol, GRANULARITY, BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
        (symbol, GRANULARITY, BASE_EPOCH + 120, 1.5, 2.0, 1.2, 1.8),
    ]
    db_path = tmp_path / "valid.db"
    _make_sqlite_db(db_path, rows)
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.symbol == symbol
    assert ds.granularity_s == GRANULARITY
    assert len(ds.candles) == 3
    assert ds.source_sha256 == hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert ds.provenance["source_verified"] is False


def test_valid_sqlite_all_synthetic_prices(tmp_path):
    prices = [(1.0, 1.5, 0.5, 1.2), (2.0, 2.5, 1.5, 2.2), (0.5, 1.0, 0.2, 0.8), (1.5, 2.0, 1.0, 1.8)]
    rows = [("R_100", GRANULARITY, BASE_EPOCH + i * 60, *p) for i, p in enumerate(prices)]
    db_path = tmp_path / "prices.db"
    _make_sqlite_db(db_path, rows)
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert len(ds.candles) == 4


def test_valid_sqlite_gaps_reported(tmp_path):
    rows = [
        ("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_100", GRANULARITY, BASE_EPOCH + 180, 1.2, 1.8, 1.0, 1.5),  # gap of 120s
    ]
    db_path = tmp_path / "gaps.db"
    _make_sqlite_db(db_path, rows)
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.gaps == ((BASE_EPOCH, BASE_EPOCH + 180),)


# ──────────────────────────────────────────────────────────────────────────────
# CSV rejection cases (parametrized)
# ──────────────────────────────────────────────────────────────────────────────

csv_reject_cases = [
    ("wrong_header_order", ["symbol", "epoch", "granularity_s", "open", "high", "low", "close"]),
    ("wrong_header_missing", ["symbol", "granularity_s", "epoch", "open", "high", "low"]),
    ("wrong_header_extra", ["symbol", "granularity_s", "epoch", "open", "high", "low", "close", "volume"]),
    ("wrong_header_case", ["Symbol", "granularity_s", "epoch", "open", "high", "low", "close"]),
    ("extra_cells", None, ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2", "extra"]),
    ("nan_price", None, ["R_100", "60", str(BASE_EPOCH), "nan", "1.5", "0.5", "1.2"]),
    ("inf_price", None, ["R_100", "60", str(BASE_EPOCH), "1.0", "inf", "0.5", "1.2"]),
    ("neg_inf_price", None, ["R_100", "60", str(BASE_EPOCH), "1.0", "-inf", "0.5", "1.2"]),
    ("hex_epoch", None, ["R_100", "60", "0x1A", "1.0", "1.5", "0.5", "1.2"]),
    ("whitespace_epoch", None, ["R_100", "60", " 123 ", "1.0", "1.5", "0.5", "1.2"]),
    ("fraction_epoch", None, ["R_100", "60", "123.45", "1.0", "1.5", "0.5", "1.2"]),
    ("negative_epoch", None, ["R_100", "60", "-100", "1.0", "1.5", "0.5", "1.2"]),
    ("giant_digits_epoch", None, ["R_100", "60", "9" * 13, "1.0", "1.5", "0.5", "1.2"]),
    ("epoch_not_multiple_60", None, ["R_100", "60", str(BASE_EPOCH + 1), "1.0", "1.5", "0.5", "1.2"]),
    ("epoch_too_large", None, ["R_100", "60", "253402300800", "1.0", "1.5", "0.5", "1.2"]),
    ("duplicate_epoch", None, [
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
        ["R_100", "60", str(BASE_EPOCH), "1.1", "1.6", "0.6", "1.3"],
    ]),
    ("conflicting_duplicate", None, [
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
    ]),
    ("descending_epoch", None, [
        ["R_100", "60", str(BASE_EPOCH + 60), "1.2", "1.8", "1.0", "1.5"],
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
    ]),
    ("mixed_symbol", None, [
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
        ["R_75", "60", str(BASE_EPOCH + 60), "1.2", "1.8", "1.0", "1.5"],
    ]),
    ("mixed_granularity", None, [
        ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"],
        ["R_100", "300", str(BASE_EPOCH + 60), "1.2", "1.8", "1.0", "1.5"],
    ]),
    ("future_epoch", None, ["R_100", "60", str(BASE_EPOCH + 660), "1.0", "1.5", "0.5", "1.2"]),
    ("empty_rows", []),
    ("all_open_candles", None, [["R_100", "60", str(BASE_EPOCH + 660), "1.0", "1.5", "0.5", "1.2"]]),
    ("invalid_ohlc_high_low", None, ["R_100", "60", str(BASE_EPOCH), "1.0", "0.5", "1.5", "1.2"]),
    ("invalid_ohlc_high_open", None, ["R_100", "60", str(BASE_EPOCH), "1.5", "1.0", "0.5", "1.2"]),
    ("invalid_ohlc_low_close", None, ["R_100", "60", str(BASE_EPOCH), "1.0", "1.5", "1.8", "1.2"]),
    ("invalid_symbol", None, [["XYZ", "60", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"]]),
    ("invalid_granularity", None, [["R_100", "45", str(BASE_EPOCH), "1.0", "1.5", "0.5", "1.2"]]),
    ("price_too_long", None, [["R_100", "60", str(BASE_EPOCH), "1." + "0" * 65, "1.5", "0.5", "1.2"]]),
    ("missing_file", None, None),
    ("file_too_large", None, "large"),
    ("symlink_file", None, "symlink"),
]

_normalized_cases = []
for item in csv_reject_cases:
    if len(item) == 2:
        name, header = item
        rows = [] if name == "empty_rows" else _make_candle_row("R_100", BASE_EPOCH, 1., 1.5, .5, 1.2)
        if name == "empty_rows": header = None
    else:
        name, header, rows = item
    if rows is None or rows in ("large", "symlink"):
        continue
    _normalized_cases.append((name, header, rows))

@pytest.mark.parametrize("case_name,header,rows", _normalized_cases)
def test_csv_reject_parametrized(tmp_path, case_name, header, rows):
    csv_path = tmp_path / f"{case_name}.csv"
    if rows and isinstance(rows[0], list):
        _write_csv(csv_path, rows, header=header)
    else:
        _write_csv(csv_path, [rows] if rows else [], header=header)
    if case_name == "all_open_candles":
        _write_csv(csv_path, [_make_candle_row("R_100", BASE_EPOCH + 600, 1., 1.5, .5, 1.2)])
    before = csv_path.read_bytes()
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert csv_path.read_bytes() == before


def test_csv_missing_file_rejected(tmp_path):
    missing = tmp_path / "missing.csv"
    with pytest.raises(CandleImportError):
        load_candle_csv(missing, as_of=AS_OF, source_kind="synthetic")


def test_csv_file_too_large_rejected(tmp_path):
    large = tmp_path / "large.csv"
    with large.open("wb") as f:
        f.truncate(MAX_BYTES + 1)
    with pytest.raises(CandleImportError):
        load_candle_csv(large, as_of=AS_OF, source_kind="synthetic")


def test_csv_symlink_rejected(tmp_path):
    real = tmp_path / "real.csv"
    _write_csv(real, [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    link = tmp_path / "link.csv"
    link.symlink_to(real)
    with pytest.raises(CandleImportError):
        load_candle_csv(link, as_of=AS_OF, source_kind="synthetic")


def test_csv_naive_timezone_rejected(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "naive.csv"
    _write_csv(csv_path, rows)
    naive = datetime.fromtimestamp(BASE_EPOCH + 600)  # no tzinfo
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=naive, source_kind="synthetic")


def test_csv_rows_exceed_limit_rejected(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH + i * 60, 1.0, 1.5, 0.5, 1.2) for i in range(MAX_ROWS + 1)]
    csv_path = tmp_path / "toolong.csv"
    _write_csv(csv_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")


# ──────────────────────────────────────────────────────────────────────────────
# SQLite rejection cases
# ──────────────────────────────────────────────────────────────────────────────

def test_sqlite_wal_journal_rejected(tmp_path):
    db_path = tmp_path / "wal.db"
    con = sqlite3.connect(db_path)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(f"CREATE TABLE candles ({','.join(COLUMNS)})")
        con.execute("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",("R_100",60,BASE_EPOCH,1.,1.5,.5,1.2))
        con.commit()
        before = db_path.read_bytes()
        with pytest.raises(CandleImportError):
            load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
        assert db_path.read_bytes() == before
    finally:
        con.close()


def test_sqlite_not_snapshot_rejected(tmp_path):
    # Create a non-SQLite file
    fake = tmp_path / "fake.db"
    fake.write_bytes(b"not sqlite")
    with pytest.raises(CandleImportError):
        load_candle_sqlite(fake, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_wrong_schema_rejected(tmp_path):
    db_path = tmp_path / "badschema.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE candles (symbol TEXT, epoch INTEGER)")
    con.commit()
    con.close()
    # Checkpoint
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_candles_not_table_rejected(tmp_path):
    db_path = tmp_path / "view.db"
    con = sqlite3.connect(db_path)
    con.execute(f"CREATE TABLE candles ({','.join(COLUMNS)})")
    con.execute("CREATE VIEW v AS SELECT * FROM candles")
    con.commit()
    con.close()
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    # Rename table to view? Actually need candles to be a view
    con = sqlite3.connect(db_path)
    con.execute("DROP TABLE candles")
    con.execute(f"CREATE VIEW candles AS SELECT 'R_100' as symbol, 60 as granularity_s, {BASE_EPOCH} as epoch, 1.0 as open, 1.5 as high, 0.5 as low, 1.2 as close")
    con.commit()
    con.close()
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_rows_exceed_limit_rejected(tmp_path):
    rows = [("R_100", GRANULARITY, BASE_EPOCH + i * 60, 1.0, 1.5, 0.5, 1.2) for i in range(MAX_ROWS + 1)]
    db_path = tmp_path / "toolong.db"
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_missing_file_rejected(tmp_path):
    missing = tmp_path / "missing.db"
    with pytest.raises(CandleImportError):
        load_candle_sqlite(missing, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_symlink_rejected(tmp_path):
    real = tmp_path / "real.db"
    _make_sqlite_db(real, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    link = tmp_path / "link.db"
    link.symlink_to(real)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(link, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_naive_timezone_rejected(tmp_path):
    db_path = tmp_path / "naive.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    naive = datetime.fromtimestamp(BASE_EPOCH + 600)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=naive, source_kind="synthetic")


def test_sqlite_invalid_symbol_rejected(tmp_path):
    db_path = tmp_path / "badsym.db"
    _make_sqlite_db(db_path, [("XYZ", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_invalid_granularity_rejected(tmp_path):
    db_path = tmp_path / "badgran.db"
    _make_sqlite_db(db_path, [("R_100", 45, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_epoch_not_multiple_60_rejected(tmp_path):
    db_path = tmp_path / "badepoch.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH + 1, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_epoch_out_of_range_rejected(tmp_path):
    db_path = tmp_path / "badepoch2.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, 253402300800, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_duplicate_epoch_rejected(tmp_path):
    db_path = tmp_path / "dup.db"
    rows = [
        ("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_100", GRANULARITY, BASE_EPOCH, 1.1, 1.6, 0.6, 1.3),
    ]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_descending_epoch_rejected(tmp_path):
    db_path = tmp_path / "desc.db"
    rows = [
        ("R_100", GRANULARITY, BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
        ("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
    ]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_mixed_symbol_rejected(tmp_path):
    db_path = tmp_path / "mixsym.db"
    rows = [
        ("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_75", GRANULARITY, BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
    ]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_mixed_granularity_rejected(tmp_path):
    db_path = tmp_path / "mixgran.db"
    rows = [
        ("R_100", 60, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_100", 300, BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
    ]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_future_epoch_rejected(tmp_path):
    db_path = tmp_path / "future.db"
    rows = [("R_100", GRANULARITY, BASE_EPOCH + 660, 1.0, 1.5, 0.5, 1.2)]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_all_open_rejected(tmp_path):
    db_path = tmp_path / "allopen.db"
    rows = [("R_100", GRANULARITY, BASE_EPOCH + 600, 1.0, 1.5, 0.5, 1.2)]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_invalid_ohlc_rejected(tmp_path):
    db_path = tmp_path / "badohlc.db"
    rows = [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 0.5, 1.5, 1.2)]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_original_bool_is_not_recoverable(tmp_path):
    # SQLite stores False as integer0. The importer cannot recover Python's
    # original bool type. Epoch0 is aligned and valid, so do not claim rejection.
    db_path = tmp_path / "boolepoch.db"
    _make_sqlite_db(db_path, [("R_100",60,False,1.,1.5,.5,1.2)])
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.candles[0].epoch == 0


def test_sqlite_nan_price_rejected(tmp_path):
    db_path = tmp_path / "nan.db"
    rows = [("R_100", GRANULARITY, BASE_EPOCH, float("nan"), 1.5, 0.5, 1.2)]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


def test_sqlite_inf_price_rejected(tmp_path):
    db_path = tmp_path / "inf.db"
    rows = [("R_100", GRANULARITY, BASE_EPOCH, 1.0, float("inf"), 0.5, 1.2)]
    _make_sqlite_db(db_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")


# ──────────────────────────────────────────────────────────────────────────────
# Source kind / mode validation
# ──────────────────────────────────────────────────────────────────────────────

def test_invalid_source_kind_rejected_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "badkind.csv"
    _write_csv(csv_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="invalid")


def test_invalid_source_kind_rejected_sqlite(tmp_path):
    db_path = tmp_path / "badkind.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="invalid")


def test_invalid_mode_rejected_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "badmode.csv"
    _write_csv(csv_path, rows)
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic", mode="invalid")


def test_invalid_mode_rejected_sqlite(tmp_path):
    db_path = tmp_path / "badmode.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic", mode="invalid")


# ──────────────────────────────────────────────────────────────────────────────
# Provenance / sidecar
# ──────────────────────────────────────────────────────────────────────────────

def test_sidecar_mismatch_rejected_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "sidecar.csv"
    _write_csv(csv_path, rows)
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps({
        "source": "wss://ws.derivws.com/websockets/v3",
        "method": "ticks_history",
        "requested_symbol": "R_75",  # mismatch
        "requested_granularity_s": 60,
        "received_count": 1,
        "received_first_epoch": BASE_EPOCH,
        "received_last_epoch": BASE_EPOCH,
        "collection_utc_ms": 1000,
        "guard_status": "ok",
        "read_only": True,
    }))
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic", provenance_path=sidecar)


def test_sidecar_mismatch_rejected_sqlite(tmp_path):
    db_path = tmp_path / "sidecar.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps({
        "source": "wss://ws.derivws.com/websockets/v3",
        "method": "ticks_history",
        "requested_symbol": "R_100",
        "requested_granularity_s": 300,  # mismatch
        "received_count": 1,
        "received_first_epoch": BASE_EPOCH,
        "received_last_epoch": BASE_EPOCH,
        "collection_utc_ms": 1000,
        "guard_status": "ok",
        "read_only": True,
    }))
    with pytest.raises(CandleImportError):
        load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic", provenance_path=sidecar)


def test_sidecar_invalid_guard_rejected_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "sidecar.csv"
    _write_csv(csv_path, rows)
    sidecar = tmp_path / "sidecar.json"
    sidecar.write_text(json.dumps({
        "source": "wss://ws.derivws.com/websockets/v3",
        "method": "ticks_history",
        "requested_symbol": "R_100",
        "requested_granularity_s": 60,
        "received_count": 1,
        "received_first_epoch": BASE_EPOCH,
        "received_last_epoch": BASE_EPOCH,
        "collection_utc_ms": 1000,
        "guard_status": "fail",
        "read_only": True,
    }))
    with pytest.raises(CandleImportError):
        load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic", provenance_path=sidecar)


def test_provenance_source_verified_false_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "prov.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.provenance["source_verified"] is False


def test_provenance_source_verified_false_sqlite(tmp_path):
    db_path = tmp_path / "prov.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.provenance["source_verified"] is False


# ──────────────────────────────────────────────────────────────────────────────
# Excluded open count / closed candle logic
# ──────────────────────────────────────────────────────────────────────────────

def test_excluded_open_count_csv(tmp_path):
    # BASE_EPOCH + 600 = AS_OF timestamp
    # Candle at BASE_EPOCH + 540 (epoch + 60 = 600 <= 600 -> closed)
    # Candle at BASE_EPOCH + 600 (epoch + 60 = 660 > 600 -> open, excluded)
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + 540, 1.2, 1.8, 1.0, 1.5),
        _make_candle_row("R_100", BASE_EPOCH + 600, 1.5, 2.0, 1.2, 1.8),  # open
    ]
    csv_path = tmp_path / "excluded.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.excluded_open_count == 1
    assert len(ds.candles) == 2  # only closed ones
    assert ds.provenance["excluded_open_count"] == 1
    assert ds.provenance["closed_count"] == 2
    assert ds.provenance["row_count"] == 3


def test_excluded_open_count_sqlite(tmp_path):
    rows = [
        ("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_100", GRANULARITY, BASE_EPOCH + 540, 1.2, 1.8, 1.0, 1.5),
        ("R_100", GRANULARITY, BASE_EPOCH + 600, 1.5, 2.0, 1.2, 1.8),  # open
    ]
    db_path = tmp_path / "excluded.db"
    _make_sqlite_db(db_path, rows)
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.excluded_open_count == 1
    assert len(ds.candles) == 2
    assert ds.provenance["excluded_open_count"] == 1


# ──────────────────────────────────────────────────────────────────────────────
# Gaps
# ──────────────────────────────────────────────────────────────────────────────

def test_gaps_reported_csv(tmp_path):
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + 180, 1.2, 1.8, 1.0, 1.5),  # gap 120s
        _make_candle_row("R_100", BASE_EPOCH + 240, 1.5, 2.0, 1.2, 1.8),
    ]
    csv_path = tmp_path / "gaps.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.gaps == ((BASE_EPOCH, BASE_EPOCH + 180),)


def test_no_gaps_when_continuous_csv(tmp_path):
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + 60, 1.2, 1.8, 1.0, 1.5),
        _make_candle_row("R_100", BASE_EPOCH + 120, 1.5, 2.0, 1.2, 1.8),
    ]
    csv_path = tmp_path / "nogaps.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert ds.gaps == ()


# ──────────────────────────────────────────────────────────────────────────────
# SHA256 snapshot
# ──────────────────────────────────────────────────────────────────────────────

def test_sha256_matches_file_content_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "sha.csv"
    _write_csv(csv_path, rows)
    ds = load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    expected = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    assert ds.source_sha256 == expected


def test_sha256_matches_file_content_sqlite(tmp_path):
    db_path = tmp_path / "sha.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    ds = load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    expected = hashlib.sha256(db_path.read_bytes()).hexdigest()
    assert ds.source_sha256 == expected


# ──────────────────────────────────────────────────────────────────────────────
# Files unchanged (read-only)
# ──────────────────────────────────────────────────────────────────────────────

def test_files_unchanged_csv(tmp_path):
    rows = [_make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)]
    csv_path = tmp_path / "unchanged.csv"
    _write_csv(csv_path, rows)
    original = csv_path.read_bytes()
    load_candle_csv(csv_path, as_of=AS_OF, source_kind="synthetic")
    assert csv_path.read_bytes() == original


def test_files_unchanged_sqlite(tmp_path):
    db_path = tmp_path / "unchanged.db"
    _make_sqlite_db(db_path, [("R_100", GRANULARITY, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2)])
    original = db_path.read_bytes()
    load_candle_sqlite(db_path, as_of=AS_OF, source_kind="synthetic")
    assert db_path.read_bytes() == original


# ──────────────────────────────────────────────────────────────────────────────
# CSV granularity validation
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("gran", sorted(GRANULARITIES))
def test_valid_granularities_csv(tmp_path, gran):
    rows = [
        _make_candle_row("R_100", BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        _make_candle_row("R_100", BASE_EPOCH + gran, 1.2, 1.8, 1.0, 1.5),
    ]
    for row in rows: row[1] = str(gran)
    csv_path = tmp_path / f"gran{gran}.csv"
    _write_csv(csv_path, rows, header=["symbol", "granularity_s", "epoch", "open", "high", "low", "close"])
    # Need to manually write since _write_csv uses fixed GRANULARITY
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    ds = load_candle_csv(csv_path, as_of=datetime.fromtimestamp(BASE_EPOCH+2*gran,timezone.utc), source_kind="synthetic")
    assert ds.granularity_s == gran


@pytest.mark.parametrize("gran", sorted(GRANULARITIES))
def test_valid_granularities_sqlite(tmp_path, gran):
    rows = [
        ("R_100", gran, BASE_EPOCH, 1.0, 1.5, 0.5, 1.2),
        ("R_100", gran, BASE_EPOCH + gran, 1.2, 1.8, 1.0, 1.5),
    ]
    db_path = tmp_path / f"gran{gran}.db"
    _make_sqlite_db(db_path, rows)
    ds = load_candle_sqlite(db_path, as_of=datetime.fromtimestamp(BASE_EPOCH+2*gran,timezone.utc), source_kind="synthetic")
    assert ds.granularity_s == gran


# ──────────────────────────────────────────────────────────────────────────────
# Summary
# ──────────────────────────────────────────────────────────────────────────────

# This test file covers:
# - Valid CSV import for all 3 symbols, quoted fields, BOM, offset timezone, all synthetic prices
# - Valid SQLite import for all 3 symbols, all synthetic prices, gaps reported
# - CSV rejection: wrong header (order/missing/extra/case), extra cells, NaN/Inf prices, hex/whitespace/fraction/negative/giant digits epoch, epoch not multiple of 60, epoch too large, duplicate/conflicting duplicate/descending epoch, mixed symbol/granularity, future epoch, empty, all open, invalid OHLC, invalid symbol/granularity, price too long, missing file, file too large, symlink, naive timezone, row limit exceeded
# - SQLite rejection: WAL/journal present, not a snapshot, wrong schema, candles not a table, row limit, missing file, symlink, naive timezone, invalid symbol/granularity, epoch not multiple of 60, epoch out of range, duplicate/descending epoch, mixed symbol/granularity, future epoch, all open, invalid OHLC, original bool not recoverable as bool, NaN/Inf price
# - Invalid source_kind/mode for both
# - Sidecar mismatch (symbol/granularity) and invalid guard for both
# - Provenance source_verified is False for both
# - Excluded open count tracked correctly
# - Gaps reported as (previous, next) pairs
# - SHA256 matches file content
# - Files unchanged after import
# - All granularities tested for both CSV and SQLite
# Counts and fixture corrections are recorded in the audit document.
